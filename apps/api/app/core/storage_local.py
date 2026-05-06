import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.core.storage import StorageObject, normalize_storage_path


class LocalStorage:
    def __init__(self, root: str | Path, public_base_url: str) -> None:
        self.root = Path(root)
        self.public_base_url = public_base_url.rstrip("/")

    def put_json(self, path: str, data: Any) -> StorageObject:
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return self.put_bytes(path, "application/json", encoded)

    def put_bytes(self, path: str, content_type: str, data: bytes) -> StorageObject:
        normalized_path = normalize_storage_path(path)
        target = self.root / normalized_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return StorageObject(
            path=normalized_path,
            url=self._public_url(normalized_path),
            content_type=content_type,
            size_bytes=len(data),
        )

    def signed_url(self, path: str, expires_seconds: int) -> str:
        normalized_path = normalize_storage_path(path)
        return f"{self._public_url(normalized_path)}?expires={expires_seconds}"

    def _public_url(self, path: str) -> str:
        return f"{self.public_base_url}/{quote(path, safe='/')}"
