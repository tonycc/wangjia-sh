class AiModelNotFoundError(Exception):
    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        super().__init__(f"AI model not found: {model_id}")


class AiModelNameConflictError(Exception):
    def __init__(self, name: str) -> None:
        self.name = name
        super().__init__(f"AI model name already exists: {name}")


class AiModelDefaultConflictError(Exception):
    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        super().__init__(f"AI model default state conflicts: {model_id}")


class AiModelNotVerifiedError(Exception):
    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        super().__init__(f"AI model is not verified: {model_id}")


class AiModelSecretMissingError(Exception):
    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        super().__init__(f"AI model API key is missing: {model_id}")


class AiModelCapabilityError(Exception):
    """模型配置与协议能力矩阵不符(OPT1-11):如 edit 配到不支持编辑的协议。"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
