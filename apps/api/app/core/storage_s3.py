import ipaddress
import json
import logging
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from botocore.exceptions import BotoCoreError, ClientError

from app.core.storage import (
    StorageBackendError,
    StorageDownload,
    StorageObject,
    StorageObjectNotFoundError,
    StorageObjectStat,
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
        require_presigned_urls: bool = False,
    ) -> None:
        self.bucket = bucket
        self.environment = environment
        self.endpoint_url = endpoint_url.rstrip("/") if endpoint_url else None
        self.api_public_base_url = api_public_base_url.rstrip("/") if api_public_base_url else None
        self.public_base_url = public_base_url.rstrip("/") if public_base_url else None
        self.signing_secret = signing_secret
        self.url_expire_seconds = url_expire_seconds
        self.require_presigned_urls = require_presigned_urls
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
        except BotoCoreError as error:
            raise StorageBackendError(normalized_path) from error
        return StorageDownload(
            body=response["Body"],
            content_type=response.get("ContentType") or "application/octet-stream",
            content_length=response.get("ContentLength"),
        )

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
        metadata: dict[str, str] | None = None,
    ) -> StorageObject:
        normalized_path = normalize_storage_path(path)
        # 对象默认私有,展示统一走 /storage 签名代理;public_read 会绕过签名,仅供确需匿名访问的对象
        kwargs: dict[str, Any] = {"ACL": "public-read"} if public_read else {}
        if metadata:
            kwargs["Metadata"] = metadata
        try:
            self.client.put_object(
                Body=data,
                Bucket=self.bucket,
                ContentType=content_type,
                Key=normalized_path,
                **kwargs,
            )
        except (BotoCoreError, ClientError) as error:
            raise StorageBackendError(normalized_path) from error
        return StorageObject(
            path=normalized_path,
            url=self._object_url(normalized_path),
            content_type=content_type,
            size_bytes=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        normalized_path = normalize_storage_path(path)
        # P2 修复：公网代理优先于本地明文。本地若通过 HTTPS 隧道让真实 AI 供应商
        # 访问对象，必须先走已配置的公网代理（HTTPS、外部可达）；否则本地分支会
        # 返回 http://127.0.0.1，随后 _control_signed_url 因非 HTTPS 拒绝全部控制图。
        # 已配置公网 API 与签名密钥时，复用 /storage 代理生成公网限时 URL。
        if self.api_public_base_url and self.signing_secret:
            raw = f"{self.api_public_base_url}/storage/{normalized_path}"
            return sign_storage_url(raw, self.signing_secret, expires_seconds)
        # 微信小程序本地联调(M4-5 实测)：微信 downloadFile/GLTF loader 会对 query
        # 二次编码，把预签名里的 %2B(+) 解码成字面 +，导致 MinIO 签名校验失败 403。
        # 本地 MinIO(environment=local 且 endpoint 为内部地址)对象本就 public-read，
        # 直接下发明文 path-style URL——无 query 签名参数，微信无从破坏；生产 COS
        # (environment!=local 或公网 endpoint)不受影响，仍走预签名。
        # 仅作「未配置公网代理」时的兜底（展示用途；供应商投递须走上面的代理）。
        if not self.require_presigned_urls and self.environment == "local" and self.endpoint_url:
            parsed = urlparse(self.endpoint_url)
            if _hostname_is_internal(parsed.hostname or ""):
                return f"{self.endpoint_url}/{self.bucket}/{normalized_path}"
        return self.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": normalized_path,
            },
            ExpiresIn=expires_seconds,
        )

    def presigned_put_url(
        self,
        path: str,
        content_type: str,
        expires_seconds: int,
        *,
        metadata: dict[str, str] | None = None,
    ) -> str:
        normalized_path = normalize_storage_path(path)
        params: dict[str, Any] = {
            "Bucket": self.bucket,
            "ContentType": content_type,
            "Key": normalized_path,
        }
        if metadata:
            params["Metadata"] = metadata
        try:
            return self.client.generate_presigned_url(
                "put_object",
                Params=params,
                ExpiresIn=expires_seconds,
            )
        except (BotoCoreError, ClientError) as error:
            raise StorageBackendError(normalized_path) from error

    def stat_object(self, path: str) -> StorageObjectStat:
        normalized_path = normalize_storage_path(path)
        try:
            response = self.client.head_object(Bucket=self.bucket, Key=normalized_path)
        except ClientError as error:
            error_code = str(error.response.get("Error", {}).get("Code", ""))
            status_code = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            if error_code in {"NoSuchKey", "NoSuchBucket", "404"} or status_code == 404:
                raise StorageObjectNotFoundError(normalized_path) from error
            raise StorageBackendError(normalized_path) from error
        except BotoCoreError as error:
            raise StorageBackendError(normalized_path) from error
        return StorageObjectStat(
            path=normalized_path,
            content_type=response.get("ContentType") or "application/octet-stream",
            size_bytes=int(response.get("ContentLength") or 0),
            metadata={str(key): str(value) for key, value in response.get("Metadata", {}).items()},
        )

    def copy_object(
        self,
        source_path: str,
        destination_path: str,
        content_type: str,
        *,
        metadata: dict[str, str] | None = None,
    ) -> StorageObject:
        normalized_source = normalize_storage_path(source_path)
        normalized_destination = normalize_storage_path(destination_path)
        kwargs: dict[str, Any] = {}
        if metadata is not None:
            kwargs = {
                "ContentType": content_type,
                "Metadata": metadata,
                "MetadataDirective": "REPLACE",
            }
        try:
            self.client.copy_object(
                Bucket=self.bucket,
                CopySource={"Bucket": self.bucket, "Key": normalized_source},
                Key=normalized_destination,
                **kwargs,
            )
        except (BotoCoreError, ClientError) as error:
            raise StorageBackendError(normalized_destination) from error
        stat = self.stat_object(normalized_destination)
        return StorageObject(
            path=normalized_destination,
            url=self._object_url(normalized_destination),
            content_type=stat.content_type,
            size_bytes=stat.size_bytes,
        )

    def delete_object(self, path: str) -> None:
        normalized_path = normalize_storage_path(path)
        try:
            self.client.delete_object(Bucket=self.bucket, Key=normalized_path)
        except (BotoCoreError, ClientError) as error:
            raise StorageBackendError(normalized_path) from error

    def list_objects(self, prefix: str) -> list[str]:
        """分页列出指定前缀下的对象 key（供 GC 对账孤儿对象）。"""
        normalized_prefix = prefix.rstrip("/") + "/"
        keys: list[str] = []
        try:
            paginator = self.client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=normalized_prefix):
                for obj in page.get("Contents", []) or []:
                    key = obj.get("Key")
                    if key:
                        keys.append(key)
        except (BotoCoreError, ClientError) as error:
            raise StorageBackendError(normalized_prefix) from error
        return keys

    def list_object_stats(self, prefix: str) -> list[tuple[str, datetime]]:
        """分页列出指定前缀下对象 key 与 LastModified（UTC），供 GC 宽限期对账。"""
        normalized_prefix = prefix.rstrip("/") + "/"
        stats: list[tuple[str, datetime]] = []
        try:
            paginator = self.client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=normalized_prefix):
                for obj in page.get("Contents", []) or []:
                    key = obj.get("Key")
                    last_modified = obj.get("LastModified")
                    if key and last_modified is not None:
                        lm = last_modified
                        if lm.tzinfo is None:
                            lm = lm.replace(tzinfo=UTC)
                        stats.append((key, lm))
        except (BotoCoreError, ClientError) as error:
            raise StorageBackendError(normalized_prefix) from error
        return stats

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
        # 新版 boto3 默认附加 CRC 校验(HTTPS 下为 aws-chunked 尾部),S3 兼容服务未必支持。
        config = Config(
            s3={"addressing_style": addressing_style} if addressing_style else None,
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        )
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
