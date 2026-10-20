"""产品主图的私有对象存储；只保存 key，读取时生成临时 URL。"""

import logging
from uuid import uuid4

from app.core.config import get_settings
from app.core.storage import Storage, build_storage, normalize_storage_path

logger = logging.getLogger(__name__)


class ProductImageStorageError(RuntimeError):
    pass


class ProductImageStorage:
    def __init__(self, storage: Storage | None = None) -> None:
        self._storage = storage

    @property
    def storage(self) -> Storage:
        # 没有主图的产品不依赖对象存储配置，也不创建 S3 客户端。
        if self._storage is None:
            self._storage = build_storage(get_settings())
        return self._storage

    @staticmethod
    def prefix(tenant_id: str, product_id: str) -> str:
        return f"tenants/{tenant_id}/materials/products/{product_id}/images/"

    def save(self, tenant_id: str, product_id: str, png: bytes) -> tuple[str, str]:
        key = normalize_storage_path(f"{self.prefix(tenant_id, product_id)}{uuid4()}.png")
        try:
            self.storage.put_bytes(key, "image/png", png, public_read=False)
            url = self.storage.signed_url(key, 3600)
        except Exception as error:
            # 失败时不改产品引用；对象若已写入则保留，不删除任何既有对象。
            raise ProductImageStorageError("产品图片保存失败，请稍后重试") from error
        return key, url

    def url(self, tenant_id: str, product_id: str, key: str | None) -> str | None:
        if not key or not key.startswith(self.prefix(tenant_id, product_id)):
            return None
        try:
            if normalize_storage_path(key) != key:
                return None
            return self.storage.signed_url(key, 3600)
        except Exception:
            # 单张图片签名失败不应让整个产品库无法使用。
            logger.warning("Product image URL unavailable for product %s", product_id)
            return None
