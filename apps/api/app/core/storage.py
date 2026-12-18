from dataclasses import dataclass
from datetime import datetime
from pathlib import PurePosixPath
from typing import Any, Protocol


@dataclass(frozen=True)
class StorageObject:
    path: str
    url: str
    content_type: str
    size_bytes: int


@dataclass(frozen=True)
class StorageObjectStat:
    path: str
    content_type: str
    size_bytes: int
    metadata: dict[str, str]


class StoragePathError(ValueError):
    pass


class StorageObjectNotFoundError(RuntimeError):
    pass


class StorageBackendError(RuntimeError):
    pass


@dataclass(frozen=True)
class StorageDownload:
    body: Any
    content_type: str
    content_length: int | None


class Storage(Protocol):
    def open_object(self, path: str) -> StorageDownload: ...

    def put_json(self, path: str, data: Any) -> StorageObject:
        pass

    def put_bytes(
        self,
        path: str,
        content_type: str,
        data: bytes,
        *,
        public_read: bool = False,
        metadata: dict[str, str] | None = None,
    ) -> StorageObject:
        pass

    def signed_url(self, path: str, expires_seconds: int) -> str:
        pass

    def presigned_put_url(
        self,
        path: str,
        content_type: str,
        expires_seconds: int,
        *,
        metadata: dict[str, str] | None = None,
    ) -> str:
        pass

    def stat_object(self, path: str) -> StorageObjectStat:
        pass

    def copy_object(
        self,
        source_path: str,
        destination_path: str,
        content_type: str,
        *,
        metadata: dict[str, str] | None = None,
    ) -> StorageObject:
        pass

    def delete_object(self, path: str) -> None:
        pass

    def list_objects(self, prefix: str) -> list[str]:
        """列出指定前缀下的对象路径，供 GC 对账孤儿对象。默认空实现。"""
        return []

    def list_object_stats(self, prefix: str) -> list[tuple[str, datetime]]:
        """列出指定前缀下对象路径与最后修改时间（UTC），供 GC 宽限期对账。"""
        return []


def normalize_storage_path(path: str) -> str:
    candidate = PurePosixPath(path)
    if not path or candidate.is_absolute() or ".." in candidate.parts:
        raise StoragePathError(f"unsafe storage path: {path}")
    return str(candidate)


def build_storage(settings: Any, s3_client: Any | None = None) -> Storage:
    backend = settings.object_storage_backend
    if backend == "s3":
        from app.core.storage_s3 import S3Storage

        return S3Storage(
            access_key_id=settings.object_storage_access_key_id,
            bucket=settings.object_storage_bucket,
            client=s3_client,
            endpoint_url=settings.object_storage_endpoint_url,
            public_base_url=settings.object_storage_public_base_url,
            region=settings.object_storage_region,
            secret_access_key=settings.object_storage_secret_access_key,
            api_public_base_url=getattr(settings, "public_api_base_url", None),
            environment=getattr(settings, "environment", "local"),
            signing_secret=getattr(settings, "jwt_secret_key", None),
            url_expire_seconds=getattr(settings, "storage_url_expire_seconds", 86400),
            addressing_style=getattr(settings, "object_storage_addressing_style", None),
        )
    raise ValueError(f"unsupported object storage backend: {backend}")


def build_design_model_storage(settings: Any, s3_client: Any | None = None) -> Storage:
    """Build private storage for design-model source and derived artifacts.

    Local development and existing installations keep using the general S3-compatible
    backend until ``design_model_storage_bucket`` is explicitly configured. Production
    can therefore move only the model ETL objects to COS without migrating unrelated
    render and business objects.
    """

    bucket = getattr(settings, "design_model_storage_bucket", None)
    if not bucket:
        return build_storage(settings, s3_client=s3_client)

    from app.core.storage_s3 import S3Storage

    return S3Storage(
        access_key_id=getattr(settings, "design_model_storage_access_key_id", None),
        bucket=bucket,
        client=s3_client,
        endpoint_url=getattr(settings, "design_model_storage_endpoint_url", None),
        public_base_url=None,
        region=getattr(settings, "design_model_storage_region", None) or "us-east-1",
        secret_access_key=getattr(settings, "design_model_storage_secret_access_key", None),
        api_public_base_url=None,
        environment=getattr(settings, "environment", "local"),
        signing_secret=getattr(settings, "jwt_secret_key", None),
        url_expire_seconds=getattr(settings, "storage_url_expire_seconds", 86400),
        addressing_style=getattr(settings, "design_model_storage_addressing_style", None),
        require_presigned_urls=True,
    )
