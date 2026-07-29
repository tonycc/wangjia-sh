import ipaddress
import json
import logging
from typing import Any
from urllib.parse import urlparse

from botocore.exceptions import ClientError

from app.core.storage import (
    StorageBackendError,
    StorageDownload,
    StorageObject,
    StorageObjectNotFoundError,
    normalize_storage_path,
)
from app.core.storage_signing import sign_storage_url

logger = logging.getLogger(__name__)

# RFC 1918 / RFC 6598 / loopback / link-local blocks
_LOOPBACK_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
)
_PRIVATE_IPV4_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),  # CGNAT
)
_LINK_LOCAL_NETS = (
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("fe80::/10"),
)


def _hostname_is_internal(hostname: str) -> bool:
    """Return True if *hostname* is a loopback, link-local, or private-network address."""
    try:
        addr = ipaddress.ip_address(hostname)
    except ValueError:
        return False  # not an IP literal — assume it's a public DNS name
    for net in _LOOPBACK_NETS + _LINK_LOCAL_NETS + _PRIVATE_IPV4_NETS:
        if addr in net:
            return True
    return False


class S3Storage:
    def __init__(
        self,
        bucket: str,
        region: str,
        endpoint_url: str | None,
        public_base_url: str | None,
        access_key_id: str | None,
        secret_access_key: str | None,
        client: Any | None = None,
        api_public_base_url: str | None = None,
        environment: str = "local",
        signing_secret: str | None = None,
        url_expire_seconds: int = 86400,
        addressing_style: str | None = None,
    ) -> None:
        self.bucket = bucket
        self.environment = environment
        self.api_public_base_url = api_public_base_url.rstrip("/") if api_public_base_url else None
        self.public_base_url = public_base_url.rstrip("/") if public_base_url else None
        self.signing_secret = signing_secret
        self.url_expire_seconds = url_expire_seconds
        self.client = client or self._create_client(
            access_key_id=access_key_id,
            endpoint_url=endpoint_url,
            region=region,
            secret_access_key=secret_access_key,
            addressing_style=addressing_style,
        )

    def put_json(self, path: str, data: Any) -> StorageObject:
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return self.put_bytes(path, "application/json", encoded)

    def open_object(self, path: str) -> StorageDownload:
        normalized_path = normalize_storage_path(path)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=normalized_path)
        except ClientError as error:
            error_code = str(error.response.get("Error", {}).get("Code", ""))
            status_code = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if error_code in {"NoSuchKey", "NoSuchBucket", "404"} or status_code == 404:
                raise StorageObjectNotFoundError(normalized_path) from error
            raise StorageBackendError(normalized_path) from error
        return StorageDownload(
            body=response["Body"],
            content_type=response.get("ContentType") or "application/octet-stream",
            content_length=response.get("ContentLength"),
        )

    def put_bytes(
        self, path: str, content_type: str, data: bytes, *, public_read: bool = False
    ) -> StorageObject:
        normalized_path = normalize_storage_path(path)
        # public_read=True 用于小程序直接展示的对象(渲染结果图):
        # COS 桶默认私有,对象级 public-read ACL 才能匿名 URL 访问(同家具素材上传口径)
        kwargs: dict[str, Any] = {"ACL": "public-read"} if public_read else {}
        self.client.put_object(
            Body=data,
            Bucket=self.bucket,
            ContentType=content_type,
            Key=normalized_path,
            **kwargs,
        )
        return StorageObject(
            path=normalized_path,
            url=self._object_url(normalized_path),
            content_type=content_type,
            size_bytes=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        normalized_path = normalize_storage_path(path)
        # 生产 MinIO 使用容器内 endpoint（如 http://minio:9000）完成读写，
        # boto3 基于该 endpoint 生成的预签名 URL 无法被外部 AI 供应商访问。
        # 已配置公网 API 与签名密钥时，复用 /storage 代理生成公网限时 URL；
        # 未配置代理的 S3/COS 环境继续使用供应商原生预签名地址。
        if self.api_public_base_url and self.signing_secret:
            raw = f"{self.api_public_base_url}/storage/{normalized_path}"
            return sign_storage_url(raw, self.signing_secret, expires_seconds)
        return self.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": normalized_path,
            },
            ExpiresIn=expires_seconds,
        )

    def _create_client(
        self,
        endpoint_url: str | None,
        region: str,
        access_key_id: str | None,
        secret_access_key: str | None,
        addressing_style: str | None = None,
    ) -> Any:
        try:
            import boto3
            from botocore.config import Config
        except ImportError as error:
            raise RuntimeError("boto3 is required when object_storage_backend=s3") from error

        # 腾讯云 COS 禁 path-style,须 virtual-hosted(<bucket>.cos.<region>.myqcloud.com);
        # MinIO/本地默认 path-style。故寻址风格可配,None 时用 boto3 默认(不改变原行为)。
        config = Config(s3={"addressing_style": addressing_style}) if addressing_style else None
        return boto3.client(
            "s3",
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            endpoint_url=endpoint_url,
            region_name=region,
            config=config,
        )

    def _object_url(self, path: str) -> str:
        # Tier 1: dedicated public base URL (e.g. CDN / nginx → MinIO direct)
        if self.public_base_url:
            parsed = urlparse(self.public_base_url)
            if self.environment == "production" and _hostname_is_internal(parsed.hostname or ""):
                logger.warning(
                    "object_storage_public_base_url %r resolves to an internal IP; "
                    "falling back to api_public_base_url",
                    self.public_base_url,
                )
            else:
                return f"{self.public_base_url}/{path}"

        # Tier 2: API storage proxy — /storage/{path} on the API server
        if self.api_public_base_url:
            raw = f"{self.api_public_base_url}/storage/{path}"
            if self.signing_secret:
                return sign_storage_url(raw, self.signing_secret, self.url_expire_seconds)
            return raw

        # Tier 3: last resort — s3:// URI (not HTTP-accessible; frontend filters these out)
        logger.warning(
            "No public_base_url or api_public_base_url configured; "
            "returning s3:// URI which is not HTTP-accessible"
        )
        return f"s3://{self.bucket}/{path}"
