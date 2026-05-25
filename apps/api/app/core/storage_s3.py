import json
from typing import Any

from app.core.storage import StorageObject, normalize_storage_path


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
    ) -> None:
        self.bucket = bucket
        self.public_base_url = public_base_url.rstrip("/") if public_base_url else None
        self.client = client or self._create_client(
            access_key_id=access_key_id,
            endpoint_url=endpoint_url,
            region=region,
            secret_access_key=secret_access_key,
        )

    def put_json(self, path: str, data: Any) -> StorageObject:
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return self.put_bytes(path, "application/json", encoded)

    def put_bytes(self, path: str, content_type: str, data: bytes) -> StorageObject:
        normalized_path = normalize_storage_path(path)
        self.client.put_object(
            Body=data,
            Bucket=self.bucket,
            ContentType=content_type,
            Key=normalized_path,
        )
        return StorageObject(
            path=normalized_path,
            url=self._object_url(normalized_path),
            content_type=content_type,
            size_bytes=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        normalized_path = normalize_storage_path(path)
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
    ) -> Any:
        try:
            import boto3
        except ImportError as error:
            raise RuntimeError("boto3 is required when object_storage_backend=s3") from error

        return boto3.client(
            "s3",
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            endpoint_url=endpoint_url,
            region_name=region,
        )

    def _object_url(self, path: str) -> str:
        if self.public_base_url:
            return f"{self.public_base_url}/{path}"
        return f"s3://{self.bucket}/{path}"
