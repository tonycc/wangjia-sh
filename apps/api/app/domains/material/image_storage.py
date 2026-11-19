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

    @staticmethod
    def temp_prefix(tenant_id: str, batch_id: str) -> str:
        return f"tenants/{tenant_id}/materials/temp_imports/{batch_id}/"

    def save_temp_image(self, tenant_id: str, batch_id: str, png: bytes) -> tuple[str, str]:
        """批量导入预览时暂存图片，返回临时 key 与预览签名 URL。"""
        key = normalize_storage_path(f"{self.temp_prefix(tenant_id, batch_id)}{uuid4()}.png")
        try:
            self.storage.put_bytes(key, "image/png", png, public_read=False)
            url = self.storage.signed_url(key, 3600)
        except Exception as error:
            raise ProductImageStorageError("临时产品图片保存失败，请稍后重试") from error
        return key, url

    def commit_temp_image(self, tenant_id: str, product_id: str, temp_key: str) -> str:
        """确认导入时，将临时图片提升为产品正式主图并返回正式 key。"""
        expected_prefix = f"tenants/{tenant_id}/materials/temp_imports/"
        if not temp_key.startswith(expected_prefix) or normalize_storage_path(temp_key) != temp_key:
            raise ValueError("非法或越权的临时图片路径")
        final_key = normalize_storage_path(f"{self.prefix(tenant_id, product_id)}{uuid4()}.png")
        try:
            copied = False
            if hasattr(self.storage, "copy_object"):
                try:
                    self.storage.copy_object(temp_key, final_key, "image/png")
                    copied = True
                except Exception:
                    copied = False
            if not copied:
                download = self.storage.open_object(temp_key)
                png = download.body.read() if hasattr(download.body, "read") else download.body
                self.storage.put_bytes(final_key, "image/png", png, public_read=False)
        except Exception as error:
            raise ProductImageStorageError("产品图片保存失败，请稍后重试") from error
        return final_key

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
