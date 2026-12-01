class MaterialNotFoundError(Exception):
    def __init__(self, sku_id: str) -> None:
        self.sku_id = sku_id
        super().__init__(f"Material not found: {sku_id}")


class CategoryNotFoundError(Exception):
    def __init__(self, category_id: str) -> None:
        self.category_id = category_id
        super().__init__(f"Category not found: {category_id}")


class BrandRequiredError(Exception):
    def __init__(self) -> None:
        super().__init__("创建或导入产品时必须指定本供应商的品牌")


class PriceRequiredError(Exception):
    def __init__(self) -> None:
        super().__init__("供应商创建或导入产品时必须填写价格")


class ValidityRequiredError(Exception):
    def __init__(self) -> None:
        super().__init__("供应商创建或导入产品时必须填写有效期")


class InvalidValidityError(Exception):
    def __init__(self, message: str = "产品有效期不能早于今天") -> None:
        super().__init__(message)


class ProductExpiredError(Exception):
    def __init__(self, product_id: str, product_name: str | None = None) -> None:
        self.product_id = product_id
        label = f"「{product_name}」" if product_name else product_id
        super().__init__(f"产品 {label} 已过有效期，不能再使用")


class BrandNotFoundError(Exception):
    def __init__(self, brand_id: str) -> None:
        self.brand_id = brand_id
        super().__init__(f"Brand not found: {brand_id}")


class ProductNotFoundError(Exception):
    def __init__(self, product_id: str) -> None:
        self.product_id = product_id
        super().__init__(f"Product not found: {product_id}")


class SkuNotFoundError(Exception):
    def __init__(self, sku_id: str) -> None:
        self.sku_id = sku_id
        super().__init__(f"SKU not found: {sku_id}")


class CodeExistsError(Exception):
    def __init__(self, entity: str, code: str) -> None:
        self.entity = entity
        self.code = code
        super().__init__(f"{entity} code already exists: {code}")


class MaterialInUseError(Exception):
    def __init__(self, entity: str, entity_id: str, reason: str) -> None:
        self.entity = entity
        self.entity_id = entity_id
        self.reason = reason
        super().__init__(f"Cannot delete {entity} {entity_id}: {reason}")


class CategoryHierarchyError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)


class TagGroupNotFoundError(Exception):
    def __init__(self, group_id: str) -> None:
        self.group_id = group_id
        super().__init__(f"Tag group not found: {group_id}")


class TagNotFoundError(Exception):
    def __init__(self, tag_id: str) -> None:
        self.tag_id = tag_id
        super().__init__(f"Tag not found: {tag_id}")


class ProductImportRowError(Exception):
    """Row-level validation failure during product import."""
