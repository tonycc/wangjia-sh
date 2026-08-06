class ProjectNotFoundError(LookupError):
    def __init__(self, project_id: str) -> None:
        super().__init__(f"项目不存在: {project_id}")


class ProjectCodeExistsError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(f"项目编号已存在: {code}")


class ProjectProductNotFoundError(LookupError):
    def __init__(self, project_product_id: str) -> None:
        super().__init__(f"项目产品不存在: {project_product_id}")


class ProjectProductExistsError(ValueError):
    def __init__(self, product_id: str) -> None:
        super().__init__(f"该产品已在项目产品库中: {product_id}")


class ProjectProductCodeExistsError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(f"项目产品编号已存在: {code}")


class MaterialProductNotFoundError(LookupError):
    def __init__(self, product_id: str) -> None:
        super().__init__(f"产品不存在: {product_id}")
