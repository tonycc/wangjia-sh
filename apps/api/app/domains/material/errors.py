class MaterialNotFoundError(Exception):
    def __init__(self, sku_id: str) -> None:
        self.sku_id = sku_id
        super().__init__(f"Material not found: {sku_id}")


class CategoryNotFoundError(Exception):
    def __init__(self, category_id: str) -> None:
        self.category_id = category_id
        super().__init__(f"Category not found: {category_id}")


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


class PriceListNotFoundError(Exception):
    def __init__(self, price_list_id: str) -> None:
        self.price_list_id = price_list_id
        super().__init__(f"Price list not found: {price_list_id}")


class CodeExistsError(Exception):
    def __init__(self, entity: str, code: str) -> None:
        self.entity = entity
        self.code = code
        super().__init__(f"{entity} code already exists: {code}")


class MaterialInUseError(Exception):
    def __init__(self, product_id: str) -> None:
        self.product_id = product_id
        super().__init__(f"Cannot delete product {product_id}: active SKUs exist")


class PriceListNotDraftError(Exception):
    def __init__(self, price_list_id: str, current_status: str) -> None:
        self.price_list_id = price_list_id
        self.current_status = current_status
        super().__init__(
            f"Price list {price_list_id} is {current_status}, must be draft"
        )
