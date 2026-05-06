from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Protocol


@dataclass(frozen=True)
class StorageObject:
    path: str
    url: str
    content_type: str
    size_bytes: int


class StoragePathError(ValueError):
    pass


class Storage(Protocol):
    def put_json(self, path: str, data: Any) -> StorageObject:
        pass

    def put_bytes(self, path: str, content_type: str, data: bytes) -> StorageObject:
        pass

    def signed_url(self, path: str, expires_seconds: int) -> str:
        pass


def normalize_storage_path(path: str) -> str:
    candidate = PurePosixPath(path)
    if not path or candidate.is_absolute() or ".." in candidate.parts:
        raise StoragePathError(f"unsafe storage path: {path}")
    return str(candidate)


def build_storage(settings: Any, s3_client: Any | None = None) -> Storage:
    backend = settings.object_storage_backend
    if backend == "local":
        from app.core.storage_local import LocalStorage

        return LocalStorage(
            root=settings.object_storage_local_root,
            public_base_url=settings.object_storage_public_base_url,
        )
    if backend == "s3":
        from app.core.storage_s3 import S3Storage

        return S3Storage(
            access_key_id=settings.object_storage_access_key_id,
            bucket=settings.object_storage_bucket,
            client=s3_client,
            endpoint_url=settings.object_storage_endpoint_url,
            region=settings.object_storage_region,
            secret_access_key=settings.object_storage_secret_access_key,
        )
    raise ValueError(f"unsupported object storage backend: {backend}")
