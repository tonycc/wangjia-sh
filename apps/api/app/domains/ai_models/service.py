import logging
from datetime import UTC, datetime
from typing import Never
from uuid import uuid4

import httpx
from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import secret_crypto
from app.core.config import get_settings
from app.core.outbound_url import UnsafeOutboundUrlError, validate_public_https_url
from app.domains.ai_models.errors import (
    AiModelCapabilityError,
    AiModelDefaultConflictError,
    AiModelNameConflictError,
    AiModelNotFoundError,
    AiModelNotVerifiedError,
    AiModelSecretMissingError,
)
from app.domains.ai_models.models import AiModelConfig
from app.domains.ai_models.schemas import (
    AiModelCreate,
    AiModelDiscoverRequest,
    AiModelDiscoverResponse,
    AiModelResponse,
    AiModelTestResult,
    AiModelUpdate,
)
from app.integrations.ai_render.base import AiRenderError, AiRenderRequest
from app.integrations.ai_render.capabilities import get_capabilities
from app.integrations.ai_render.factory import (
    ALI_GENERATION_PATH,
    GEMINI_API_PREFIX,
    OPENAI_EDITS_PATH,
    OPENAI_GENERATIONS_PATH,
    RendererConfigError,
    build_ai_renderer_from_model,
)

CONNECTION_FIELDS = {
    "protocol",
    "endpoint_mode",
    "endpoint",
    "model_id",
    "api_key",
    "clear_api_key",
}
NAME_UNIQUE_CONSTRAINT = "uq_ai_model_configs_tenant_name"
DEFAULT_UNIQUE_CONSTRAINT = "uq_ai_model_configs_tenant_default"


logger = logging.getLogger(__name__)


def _validate_endpoint_url(url: str) -> str:
    # SSRF 校验统一出口:是否放行内网/保留 IP 由 env-only 配置决定(默认拦)
    return validate_public_https_url(
        url, allow_private_ips=get_settings().ai_model_allow_private_ips
    )


def _reset_verification(entity: AiModelConfig) -> None:
    entity.verification_status = "unverified"
    entity.last_tested_at = None
    entity.last_test_message = None


def _mask_secret(secret: str) -> str:
    if not secret:
        return ""
    return f"****{secret[-4:]}" if len(secret) > 4 else "****"


def resolve_models_url(protocol: str, endpoint_mode: str, endpoint: str) -> str:
    base = endpoint.rstrip("/")
    if protocol == "ali_multimodal":
        generation_path = ALI_GENERATION_PATH
        if endpoint_mode == "full_url":
            if not base.endswith(generation_path):
                raise UnsafeOutboundUrlError("完整请求地址与所选协议不匹配")
            base = base.removesuffix(generation_path)
        return _validate_endpoint_url(f"{base}/compatible-mode/v1/models")

    if protocol == "openai_images":
        if endpoint_mode == "full_url":
            matched = False
            for suffix in (
                OPENAI_GENERATIONS_PATH,
                OPENAI_EDITS_PATH,
                "/images/generations",
                "/images/edits",
            ):
                if base.endswith(suffix):
                    base = base.removesuffix(suffix)
                    matched = True
                    break
            if not matched:
                raise UnsafeOutboundUrlError("完整请求地址与所选协议不匹配")
        models_suffix = "/models" if base.endswith("/v1") else "/v1/models"
        return _validate_endpoint_url(f"{base}{models_suffix}")

    if protocol == "gemini_image":
        if endpoint_mode == "full_url":
            if "/models/" not in base or not base.endswith(":generateContent"):
                raise UnsafeOutboundUrlError("完整请求地址与所选协议不匹配")
            prefix = base.split("/models/", maxsplit=1)[0]
            return _validate_endpoint_url(f"{prefix}/models")
        models_suffix = (
            "/models" if base.endswith(GEMINI_API_PREFIX) else f"{GEMINI_API_PREFIX}/models"
        )
        return _validate_endpoint_url(f"{base}{models_suffix}")

    raise UnsafeOutboundUrlError(f"不支持的 AI 渲染协议: {protocol}")


def _validate_capabilities(protocol: str, parameters: dict | None) -> None:
    """配置时拦截当前编辑链与协议能力错配。

    未知协议返回 None(由 factory/URL 校验兜底),不在此重复拦截。
    """
    caps = get_capabilities(protocol)
    if caps is None:
        return
    params = parameters or {}
    render_mode = params.get("render_mode")
    if render_mode not in (None, "edit"):
        raise AiModelCapabilityError("当前 AI 渲染链仅支持 render_mode=edit")
    if params.get("render_mode") == "edit" and not caps.supports_edit:
        raise AiModelCapabilityError(f"协议 {protocol} 不支持编辑模式(render_mode=edit)")
    role = params.get("control_map_role")
    if role is not None and role not in caps.roles:
        raise AiModelCapabilityError(f"协议 {protocol} 不支持控制图角色: {role}")


def _to_response(entity: AiModelConfig) -> AiModelResponse:
    masked = ""
    if entity.api_key_ciphertext:
        try:
            masked = _mask_secret(secret_crypto.decrypt(entity.api_key_ciphertext))
        except InvalidToken:
            logger.warning(
                "AI model API key ciphertext is invalid: model_id=%s",
                entity.id,
            )
            masked = "****"
    return AiModelResponse(
        id=entity.id,
        name=entity.name,
        provider_preset=entity.provider_preset,
        protocol=entity.protocol,
        endpoint_mode=entity.endpoint_mode,
        endpoint=entity.endpoint,
        model_id=entity.model_id,
        parameters=entity.parameters_json,
        api_key_configured=bool(entity.api_key_ciphertext),
        api_key_masked=masked,
        is_default=entity.is_default,
        verification_status=entity.verification_status,
        last_tested_at=entity.last_tested_at,
        last_test_message=entity.last_test_message,
    )


def _integrity_constraint_name(error: IntegrityError) -> str | None:
    diag = getattr(error.orig, "diag", None)
    constraint_name = getattr(diag, "constraint_name", None)
    if constraint_name:
        return str(constraint_name)

    message = str(error.orig)
    if NAME_UNIQUE_CONSTRAINT in message or (
        "UNIQUE constraint failed: "
        "ai_model_configs.tenant_id, ai_model_configs.name" in message
    ):
        return NAME_UNIQUE_CONSTRAINT
    if DEFAULT_UNIQUE_CONSTRAINT in message or (
        "UNIQUE constraint failed: ai_model_configs.tenant_id" in message
    ):
        return DEFAULT_UNIQUE_CONSTRAINT
    return None


def _raise_integrity_error(
    error: IntegrityError,
    *,
    model_id: str,
    name: str,
) -> Never:
    constraint_name = _integrity_constraint_name(error)
    if constraint_name == NAME_UNIQUE_CONSTRAINT:
        raise AiModelNameConflictError(name) from error
    if constraint_name == DEFAULT_UNIQUE_CONSTRAINT:
        raise AiModelDefaultConflictError(model_id) from error
    raise error


def _now() -> datetime:
    return datetime.now(UTC)


class AiModelService:
    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def list_models(self, *, tenant_id: str) -> list[AiModelResponse]:
        entities = self.db_session.scalars(
            select(AiModelConfig)
            .where(AiModelConfig.tenant_id == tenant_id)
            .order_by(AiModelConfig.created_at, AiModelConfig.id)
        ).all()
        return [_to_response(entity) for entity in entities]

    def get_model(self, *, tenant_id: str, model_id: str) -> AiModelResponse:
        return _to_response(self._get_entity(tenant_id=tenant_id, model_id=model_id))

    def create_model(
        self, *, tenant_id: str, data: AiModelCreate
    ) -> AiModelResponse:
        endpoint = _validate_endpoint_url(data.endpoint)
        _validate_capabilities(data.protocol, data.parameters)
        entity = AiModelConfig(
            id=str(uuid4()),
            tenant_id=tenant_id,
            name=data.name,
            provider_preset=data.provider_preset,
            protocol=data.protocol,
            endpoint_mode=data.endpoint_mode,
            endpoint=endpoint,
            model_id=data.model_id,
            api_key_ciphertext=secret_crypto.encrypt(data.api_key),
            parameters_json=data.parameters,
            is_default=False,
            verification_status="unverified",
        )
        self.db_session.add(entity)
        try:
            self.db_session.commit()
        except IntegrityError as error:
            self.db_session.rollback()
            _raise_integrity_error(error, model_id=entity.id, name=data.name)
        except Exception:
            self.db_session.rollback()
            raise
        self.db_session.refresh(entity)
        return _to_response(entity)

    def update_model(
        self,
        *,
        tenant_id: str,
        model_id: str,
        data: AiModelUpdate,
    ) -> AiModelResponse:
        entity = self._get_entity(tenant_id=tenant_id, model_id=model_id)
        changes = data.model_dump(exclude_unset=True, exclude_none=True)
        conflict_name = changes.get("name", entity.name)
        # 能力校验用生效后的协议/参数,置于变更前——错配时不留半改状态
        _validate_capabilities(
            changes.get("protocol", entity.protocol),
            changes.get("parameters", entity.parameters_json),
        )

        try:
            connection_changed = False
            if "endpoint" in changes:
                changes["endpoint"] = _validate_endpoint_url(changes["endpoint"])

            for field in (
                "name",
                "provider_preset",
                "protocol",
                "endpoint_mode",
                "endpoint",
                "model_id",
            ):
                if field not in changes:
                    continue
                value = changes[field]
                if field in CONNECTION_FIELDS and getattr(entity, field) != value:
                    connection_changed = True
                setattr(entity, field, value)

            if "parameters" in changes:
                entity.parameters_json = changes["parameters"]

            if changes.get("clear_api_key"):
                if entity.api_key_ciphertext:
                    connection_changed = True
                entity.api_key_ciphertext = ""
            elif changes.get("api_key"):
                new_api_key = changes["api_key"]
                current_api_key = self._decrypt_secret(entity.api_key_ciphertext)
                if current_api_key != new_api_key:
                    connection_changed = True
                    entity.api_key_ciphertext = secret_crypto.encrypt(new_api_key)

            if connection_changed:
                _reset_verification(entity)
            self.db_session.commit()
        except IntegrityError as error:
            self.db_session.rollback()
            _raise_integrity_error(error, model_id=model_id, name=conflict_name)
        except Exception:
            self.db_session.rollback()
            raise
        self.db_session.refresh(entity)
        return _to_response(entity)

    def delete_model(self, *, tenant_id: str, model_id: str) -> None:
        entity = self._get_entity(tenant_id=tenant_id, model_id=model_id)
        if entity.is_default:
            self.db_session.rollback()
            raise AiModelDefaultConflictError(model_id)
        self.db_session.delete(entity)
        try:
            self.db_session.commit()
        except Exception:
            self.db_session.rollback()
            raise

    def set_default(self, *, tenant_id: str, model_id: str) -> AiModelResponse:
        entity = self._get_entity(tenant_id=tenant_id, model_id=model_id)
        if entity.verification_status != "passed":
            self.db_session.rollback()
            raise AiModelNotVerifiedError(model_id)

        try:
            current_defaults = self.db_session.scalars(
                select(AiModelConfig).where(
                    AiModelConfig.tenant_id == tenant_id,
                    AiModelConfig.is_default.is_(True),
                    AiModelConfig.id != model_id,
                )
            ).all()
            for current in current_defaults:
                current.is_default = False
            if current_defaults:
                self.db_session.flush()
            entity.is_default = True
            self.db_session.commit()
        except IntegrityError as error:
            self.db_session.rollback()
            _raise_integrity_error(error, model_id=model_id, name=entity.name)
        except Exception:
            self.db_session.rollback()
            raise
        self.db_session.refresh(entity)
        return _to_response(entity)

    def get_entity_by_id_or_none(
        self, *, tenant_id: str, model_id: str
    ) -> AiModelConfig | None:
        """按主键取模型实体(A9 冻结快照定位用);缺失/跨租户 → None(不抛)。

        worker 按 job 冻结快照的 config_id 回取实体拿密钥重建 renderer——实体被删
        或快照被污染时取不到,由调用方决定降级(精修)或显式失败(主模型)。
        """
        return self.db_session.scalar(
            select(AiModelConfig).where(
                AiModelConfig.tenant_id == tenant_id,
                AiModelConfig.id == model_id,
            )
        )

    def get_default_entity(self, *, tenant_id: str) -> AiModelConfig:
        entity = self.db_session.scalar(
            select(AiModelConfig).where(
                AiModelConfig.tenant_id == tenant_id,
                AiModelConfig.is_default.is_(True),
            )
        )
        if entity is None:
            raise AiModelNotFoundError("default")
        return entity

    def get_edit_capable_entity(self, *, tenant_id: str) -> AiModelConfig:
        """取一个支持编辑式调用的模型——彩色布局图预览用。

        默认模型若支持 edit 就用它;否则回退到任一 edit-capable 模型。
        都没有则抛 AiModelNotFoundError。
        """
        try:
            default = self.get_default_entity(tenant_id=tenant_id)
        except AiModelNotFoundError:
            default = None
        if default is not None:
            caps = get_capabilities(default.protocol)
            if caps is not None and caps.supports_edit:
                return default
        for entity in self.db_session.scalars(
            select(AiModelConfig)
            .where(AiModelConfig.tenant_id == tenant_id)
            .order_by(AiModelConfig.created_at, AiModelConfig.id)
        ).all():
            caps = get_capabilities(entity.protocol)
            if caps is not None and caps.supports_edit:
                return entity
        raise AiModelNotFoundError("edit-capable")

    def get_entity_by_name(self, *, tenant_id: str, name: str) -> AiModelConfig:
        """按 name 取模型实体(OPT4-5 精修模型选型用)。缺失抛 AiModelNotFoundError。"""
        entity = self.db_session.scalar(
            select(AiModelConfig).where(
                AiModelConfig.tenant_id == tenant_id,
                AiModelConfig.name == name,
            )
        )
        if entity is None:
            raise AiModelNotFoundError(name)
        return entity

    def discover_models(
        self,
        *,
        tenant_id: str,
        data: AiModelDiscoverRequest,
    ) -> AiModelDiscoverResponse:
        api_key = (data.api_key or "").strip()
        if not api_key:
            if not data.saved_model_id:
                raise AiModelSecretMissingError("未配置 API Key")
            entity = self._get_entity(tenant_id=tenant_id, model_id=data.saved_model_id)
            api_key = self._decrypt_required_secret(entity)

        url = resolve_models_url(data.protocol, data.endpoint_mode, data.endpoint)
        headers = (
            {"x-goog-api-key": api_key}
            if data.protocol == "gemini_image"
            else {"Authorization": f"Bearer {api_key}"}
        )
        try:
            with httpx.Client(follow_redirects=False) as client:
                response = client.get(url, headers=headers, timeout=10.0)
        except httpx.HTTPError as error:
            raise ValueError("无法连接上游模型服务") from error

        if response.status_code in (401, 403):
            raise ValueError("密钥被拒绝")
        if not response.is_success:
            raise ValueError(f"获取模型列表失败(HTTP {response.status_code})")

        try:
            payload = response.json()
        except ValueError as error:
            raise ValueError("模型列表响应无法解析") from error

        models = sorted(self._extract_display_model_ids(payload))
        return AiModelDiscoverResponse(models=models)

    def test_connection(self, *, tenant_id: str, model_id: str) -> AiModelTestResult:
        entity = self._get_entity(tenant_id=tenant_id, model_id=model_id)
        tested_at = _now()
        try:
            api_key = self._decrypt_required_secret(entity)
            url = resolve_models_url(entity.protocol, entity.endpoint_mode, entity.endpoint)
            headers = (
                {"x-goog-api-key": api_key}
                if entity.protocol == "gemini_image"
                else {"Authorization": f"Bearer {api_key}"}
            )
            with httpx.Client(follow_redirects=False) as client:
                response = client.get(
                    url,
                    headers=headers,
                    timeout=10.0,
                )
        except AiModelSecretMissingError:
            return self._record_test_result(
                entity,
                success=False,
                message="未配置 API Key",
                tested_at=tested_at,
            )
        except UnsafeOutboundUrlError as error:
            return self._record_test_result(
                entity,
                success=False,
                message=str(error),
                tested_at=tested_at,
            )
        except httpx.HTTPError:
            return self._record_test_result(
                entity,
                success=False,
                message="无法连接上游模型服务",
                tested_at=tested_at,
            )

        if response.status_code in (401, 403):
            return self._record_test_result(
                entity,
                success=False,
                message="密钥被拒绝",
                tested_at=tested_at,
            )
        if not response.is_success:
            return self._record_test_result(
                entity,
                success=False,
                message=f"连接异常(HTTP {response.status_code})",
                tested_at=tested_at,
            )

        try:
            payload = response.json()
        except ValueError:
            return self._record_test_result(
                entity,
                success=False,
                message="模型列表响应无法解析",
                tested_at=tested_at,
            )

        model_ids = self._extract_model_ids(payload)
        if entity.model_id not in model_ids:
            return self._record_test_result(
                entity,
                success=False,
                message=f"基础连接成功，但未发现模型 {entity.model_id}",
                tested_at=tested_at,
            )
        return self._record_test_result(
            entity,
            success=True,
            message=f"基础连接成功，已识别模型 {entity.model_id}",
            tested_at=tested_at,
        )

    def test_generation(self, *, tenant_id: str, model_id: str) -> AiModelTestResult:
        entity = self._get_entity(tenant_id=tenant_id, model_id=model_id)
        tested_at = _now()
        renderer = None
        try:
            renderer = build_ai_renderer_from_model(self._build_probe_entity(entity))
            renderer.render_scene(
                AiRenderRequest(
                    job_id="admin-ai-model-generation-test",
                    scene_id=str(uuid4()),
                    room_type="living_room",
                    style_code="modern_minimal",
                    prompt="生成一张简洁的室内空间测试图",
                )
            )
        except (
            AiRenderError,
            UnsafeOutboundUrlError,
            RendererConfigError,
        ) as error:
            return self._record_test_result(
                entity,
                success=False,
                message=f"实际生成失败：{error}",
                tested_at=tested_at,
            )
        finally:
            close_renderer = getattr(renderer, "close", None)
            if callable(close_renderer):
                close_renderer()

        return self._record_test_result(
            entity,
            success=True,
            message=f"实际生成成功，{entity.model_id} 图片生成权限可用",
            tested_at=tested_at,
        )

    def _get_entity(self, *, tenant_id: str, model_id: str) -> AiModelConfig:
        entity = self.db_session.scalar(
            select(AiModelConfig).where(
                AiModelConfig.tenant_id == tenant_id,
                AiModelConfig.id == model_id,
            )
        )
        if entity is None:
            raise AiModelNotFoundError(model_id)
        return entity

    @staticmethod
    def _decrypt_secret(ciphertext: str) -> str:
        if not ciphertext:
            return ""
        return secret_crypto.decrypt(ciphertext)

    @staticmethod
    def _extract_display_model_ids(payload: object) -> set[str]:
        if not isinstance(payload, dict):
            return set()
        model_ids: set[str] = set()
        items = payload.get("data")
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and item.get("id"):
                    model_ids.add(str(item["id"]))
        gemini_models = payload.get("models")
        if isinstance(gemini_models, list):
            for item in gemini_models:
                if isinstance(item, dict) and item.get("name"):
                    raw_name = str(item["name"])
                    model_ids.add(raw_name.removeprefix("models/"))
        return model_ids

    @staticmethod
    def _extract_model_ids(payload: object) -> set[str]:
        if not isinstance(payload, dict):
            return set()
        model_ids: set[str] = set()
        items = payload.get("data")
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and item.get("id"):
                    model_ids.add(str(item["id"]))
        gemini_models = payload.get("models")
        if isinstance(gemini_models, list):
            for item in gemini_models:
                if isinstance(item, dict) and item.get("name"):
                    raw_name = str(item["name"])
                    model_ids.add(raw_name)
                    if raw_name.startswith("models/"):
                        model_ids.add(raw_name.removeprefix("models/"))
        return model_ids

    def _decrypt_required_secret(self, entity: AiModelConfig) -> str:
        secret = self._decrypt_secret(entity.api_key_ciphertext).strip()
        if not secret:
            raise AiModelSecretMissingError(entity.id)
        return secret

    def _record_test_result(
        self,
        entity: AiModelConfig,
        *,
        success: bool,
        message: str,
        tested_at: datetime,
    ) -> AiModelTestResult:
        entity.verification_status = "passed" if success else "failed"
        entity.last_tested_at = tested_at
        entity.last_test_message = message
        self.db_session.commit()
        self.db_session.refresh(entity)
        return AiModelTestResult(success=success, message=message, tested_at=tested_at)

    @staticmethod
    def _build_probe_entity(entity: AiModelConfig) -> AiModelConfig:
        parameters = dict(entity.parameters_json or {})
        # timeout_seconds 是自由字典,可能落库非法值(如 "invalid")——这里必须转成
        # RendererConfigError(而非裸 ValueError),否则 test-generation 不捕获、被路由
        # 转成 422,破坏该接口"200 + success=false + 记录 failed"的约定(第八轮审核 P2)。
        def _probe_timeout(default: float) -> float:
            raw = parameters.get("timeout_seconds", default)
            try:
                return float(raw)
            except (TypeError, ValueError) as error:
                raise RendererConfigError(
                    f"AI 模型参数 timeout_seconds 非法: {raw!r} (model={entity.model_id})"
                ) from error

        if entity.protocol == "ali_multimodal":
            parameters["image_size"] = "1024*1024"
            parameters["timeout_seconds"] = _probe_timeout(300)
        elif entity.protocol == "gemini_image":
            parameters["image_size"] = "1K"
            parameters["timeout_seconds"] = _probe_timeout(120)
        else:
            parameters["image_size"] = "1024x1024"
            parameters["quality"] = "low"
            parameters["output_format"] = "jpeg"
            parameters["timeout_seconds"] = _probe_timeout(120)
        return AiModelConfig(
            id=entity.id,
            tenant_id=entity.tenant_id,
            name=entity.name,
            provider_preset=entity.provider_preset,
            protocol=entity.protocol,
            endpoint_mode=entity.endpoint_mode,
            endpoint=entity.endpoint,
            model_id=entity.model_id,
            api_key_ciphertext=entity.api_key_ciphertext,
            parameters_json=parameters,
            is_default=entity.is_default,
            verification_status=entity.verification_status,
            last_tested_at=entity.last_tested_at,
            last_test_message=entity.last_test_message,
        )
