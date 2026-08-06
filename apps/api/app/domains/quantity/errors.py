class InvalidProjectProductError(ValueError):
    def __init__(self, project_product_ids: list[str]) -> None:
        self.project_product_ids = project_product_ids
        super().__init__("项目产品不存在、已删除、已停用或不属于当前项目")
