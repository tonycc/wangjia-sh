class QuoteNotFoundError(Exception):
    def __init__(self, quote_id: str) -> None:
        self.quote_id = quote_id
        super().__init__(f"Quote project not found: {quote_id}")


class QuoteImportNotFoundError(Exception):
    def __init__(self, import_id: str) -> None:
        self.import_id = import_id
        super().__init__(f"Quote import not found: {import_id}")


class QuoteSceneNotFoundError(Exception):
    def __init__(self, scene_id: str) -> None:
        self.scene_id = scene_id
        super().__init__(f"Quote scene not found: {scene_id}")


class BomItemNotFoundError(Exception):
    def __init__(self, item_id: str) -> None:
        self.item_id = item_id
        super().__init__(f"BOM item not found: {item_id}")


class QuoteCodeExistsError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"Quote project code already exists: {code}")
