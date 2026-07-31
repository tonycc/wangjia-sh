"""OpenAI-compatible, multi-image Quality VLM adapter (Stage B2 / Task B2.4)."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from typing import Any

import httpx

from app.core.logging import log_event
from app.core.outbound_url import validate_public_https_url
from app.domains.rendering import error_codes
from app.domains.rendering.semantic_expectation import canonical_semantic_expectation_document
from app.domains.rendering.semantic_quality import (
    SemanticQualityReportValidationError,
    parse_semantic_quality_report,
    parse_semantic_quality_report_lenient,
)
from app.integrations.ai_render.safe_http import MAX_PROVIDER_JSON_BYTES, read_limited_response
from app.integrations.quality_vlm.base import (
    Q3_PROMPT_TEMPLATE_V2,
    Q3_PROMPT_TEMPLATE_V3,
    QualityVlmAdapter,
    QualityVlmError,
    QualityVlmRequest,
    QualityVlmResponseInvalidError,
    QualityVlmResult,
    QualityVlmTransientError,
)


class OpenAICompatibleQualityVlmAdapter(QualityVlmAdapter):
    """A dedicated evaluator; it intentionally does not implement AiRenderAdapter."""

    def __init__(
        self,
        *,
        api_key: str,
        endpoint_url: str,
        model: str,
        max_images: int,
        max_pixels_per_image: int,
        timeout_seconds: float,
        client: httpx.Client,
    ) -> None:
        self.api_key = api_key.strip()
        self.endpoint_url = endpoint_url
        self.model = model
        self.max_images = max_images
        self.max_pixels_per_image = max_pixels_per_image
        self.timeout_seconds = timeout_seconds
        self.client = client

    def evaluate(self, request: QualityVlmRequest) -> QualityVlmResult:
        self._validate_request_limits(request)
        started = time.perf_counter()
        try:
            with self.client.stream(
                "POST",
                validate_public_https_url(self.endpoint_url),
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=self._request_payload(request),
            ) as response:
                if response.status_code == 429:
                    raise QualityVlmTransientError(
                        error_codes.QUALITY_VLM_RATE_LIMITED, "quality VLM rate limited"
                    )
                if response.status_code >= 500:
                    raise QualityVlmTransientError(
                        error_codes.QUALITY_VLM_PROVIDER_ERROR,
                        f"quality VLM transient status {response.status_code}",
                    )
                if not response.is_success:
                    raise QualityVlmError(
                        error_codes.QUALITY_VLM_PROVIDER_ERROR,
                        f"quality VLM status {response.status_code}",
                    )
                try:
                    response_bytes = read_limited_response(
                        response,
                        max_bytes=MAX_PROVIDER_JSON_BYTES,
                        label="quality VLM response",
                    )
                except Exception as error:
                    raise QualityVlmError(
                        error_codes.QUALITY_VLM_RESPONSE_TOO_LARGE,
                        "quality VLM response exceeds size limit",
                    ) from error
        except httpx.TimeoutException as error:
            self._log_failure(request, error_codes.QUALITY_VLM_TIMEOUT, started)
            raise QualityVlmTransientError(
                error_codes.QUALITY_VLM_TIMEOUT, "quality VLM request timed out"
            ) from error
        except httpx.HTTPError as error:
            self._log_failure(request, error_codes.QUALITY_VLM_PROVIDER_ERROR, started)
            raise QualityVlmTransientError(
                error_codes.QUALITY_VLM_PROVIDER_ERROR, "quality VLM HTTP request failed"
            ) from error
        except QualityVlmError as error:
            self._log_failure(request, error.error_code, started)
            raise

        response_hash = hashlib.sha256(response_bytes).hexdigest()
        try:
            result = self._parse_result(response_bytes, response_hash)
        except QualityVlmError as error:
            self._log_failure(request, error.error_code, started, error=error)
            raise
        self._log_success(request, result, started)
        return result

    def _validate_request_limits(self, request: QualityVlmRequest) -> None:
        if len(request.images) > self.max_images:
            raise QualityVlmError(
                error_codes.QUALITY_VLM_PROVIDER_ERROR,
                "quality VLM image count exceeds capability",
            )
        for image in request.images:
            if image.width * image.height > self.max_pixels_per_image:
                raise QualityVlmError(
                    error_codes.QUALITY_VLM_PROVIDER_ERROR,
                    f"{image.role} image exceeds max_pixels_per_image",
                )

    def _request_payload(self, request: QualityVlmRequest) -> dict[str, Any]:
        content = [
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{image.mime_type};base64,"
                    f"{base64.b64encode(image.content).decode('ascii')}"
                },
            }
            for image in request.images
        ]
        content.append({"type": "text", "text": self._summary_text(request)})
        return {
            "model": self.model,
            "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_object"},
            "temperature": 0,
        }

    def _summary_text(self, request: QualityVlmRequest) -> str:
        expectation = canonical_semantic_expectation_document(request.expectation)
        furniture_direction_instruction = ""
        if request.prompt_template_version == Q3_PROMPT_TEMPLATE_V2:
            furniture_direction_instruction = (
                "Treat furniture orientation and wall attachment as part of "
                "furniture_position_match. In filled_v3 controls, a bed's tall thin panel marks "
                "the headboard side and a sofa's tall rear panel marks the backrest side. If the "
                "effect reverses that direction, attaches the headboard/backrest to another wall, "
                "or changes the expected furniture-to-wall relationship, set "
                "furniture_position_match=false and add "
                "quality_structure_furniture_position_drift. "
            )
        elif request.prompt_template_version == Q3_PROMPT_TEMPLATE_V3:
            furniture_direction_instruction = (
                "In semantic_footprint_v1 controls, colored floor outlines are placement and "
                "category markers only; they are not finished furniture geometry or material. "
                "Judge furniture identity, footprint position, size, and rotation against those "
                "outlines and the instance image. If the effect contains colored solid boxes, "
                "plain cuboids, proxy blocks, or visible placement marks instead of recognizable "
                "finished furniture, set wireframe_or_placeholder_detected=true and add "
                "quality_structure_wireframe_or_placeholder. "
            )
        return (
            "Evaluate the rendered room against the four images in this exact order: "
            "effect, whitebox, semantic, instance. Return only one JSON object, with no "
            "markdown, no explanation, and no per-image keys such as "
            "effect/whitebox/semantic/instance. "
            "The exact top-level keys are schema_version, room_type_match, "
            "visible_opening_recall, unexpected_opening_count, opening_position_match, "
            "core_furniture_recall, furniture_position_match, camera_composition_match, "
            "wireframe_or_placeholder_detected, severe_structure_drift, aesthetic_score, "
            "confidence, issues, decision, unknown_reason. schema_version must be "
            "semantic-quality-report-v1. The six *_match/detected/drift fields are booleans; "
            "the three recall/score fields and confidence are numbers from 0 to 1; "
            "unexpected_opening_count is a non-negative integer. issues is an array of objects "
            "with code, severity(info|warning|error), confidence(0..1), and optional expected_id, "
            "observed_bbox([x1,y1,x2,y2] normalized 0..1), evidence_refs. code must be one of "
            "quality_structure_room_type_mismatch, quality_structure_opening_missing, "
            "quality_structure_opening_unexpected, quality_structure_opening_position_drift, "
            "quality_structure_furniture_missing, quality_structure_furniture_position_drift, "
            "quality_structure_camera_composition_drift, "
            "quality_structure_wireframe_or_placeholder, "
            "quality_structure_severe_drift. decision must be PASS, FAIL, or UNKNOWN. "
            + furniture_direction_instruction
            + "unknown_reason must be null for PASS/FAIL; for UNKNOWN it must be one of "
            "insufficient_evidence, low_confidence, provider_unavailable, response_invalid. "
            "Frozen expectation summary: "
            + json.dumps(expectation, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        )

    def _parse_result(self, response_bytes: bytes, response_hash: str) -> QualityVlmResult:
        payload: Any = None
        try:
            payload = json.loads(response_bytes)
            if not isinstance(payload, dict):
                raise ValueError("provider envelope is not an object")
            content = payload["choices"][0]["message"]["content"]
            if not isinstance(content, str) or content.lstrip().startswith(chr(96) * 3):
                raise ValueError("provider content is not strict JSON text")
            report_payload = json.loads(content)
            if not isinstance(report_payload, dict):
                raise ValueError("semantic report is not an object")
            # Qwen may preserve a schema title as one outer object. Accept only this
            # exact single-key envelope; any additional provider-shaped fields remain invalid.
            if set(report_payload) == {"semantic_quality_report"}:
                report_payload = report_payload["semantic_quality_report"]
            if not isinstance(report_payload, dict):
                raise ValueError("semantic report wrapper is not an object")
            try:
                report = parse_semantic_quality_report(report_payload)
                normalization = None
            except SemanticQualityReportValidationError:
                # 严格判定失败 → 宽松接收 + 严格归一（Q3 response_invalid 稳定化）：
                # 把"格式漂移但语义可读"的响应救回为合法报告；不可读仍 invalid。
                report, normalization = parse_semantic_quality_report_lenient(report_payload)
                if report is None:
                    raise ValueError(
                        f"semantic report unrecoverable: {normalization.get('error')}"
                    ) from None
        except (
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            json.JSONDecodeError,
            SemanticQualityReportValidationError,
        ) as error:
            usage = payload.get("usage") if isinstance(payload, dict) else None
            request_id = (
                payload.get("id") or payload.get("request_id")
                if isinstance(payload, dict)
                else None
            )
            raise QualityVlmResponseInvalidError(
                "quality VLM response does not satisfy semantic-quality-report-v1",
                response_hash=response_hash,
                provider_request_id=(
                    request_id if isinstance(request_id, str) and request_id else None
                ),
                usage_json=usage if isinstance(usage, dict) else None,
            ) from error
        usage = payload.get("usage")
        request_id = payload.get("id") or payload.get("request_id")
        return QualityVlmResult(
            report=report,
            provider_request_id=request_id if isinstance(request_id, str) and request_id else None,
            usage_json=usage if isinstance(usage, dict) else None,
            response_hash=response_hash,
            normalization=normalization,
        )

    def _log_success(
        self, request: QualityVlmRequest, result: QualityVlmResult, started: float
    ) -> None:
        log_event(
            "quality_vlm.evaluate.succeeded",
            duration_ms=round((time.perf_counter() - started) * 1000),
            quality_vlm_model=self.model,
            image_hashes={image.role: image.content_hash for image in request.images},
            response_hash=result.response_hash,
            usage=result.usage_json,
        )

    def _log_failure(
        self,
        request: QualityVlmRequest,
        error_code: str,
        started: float,
        *,
        error: QualityVlmError | None = None,
    ) -> None:
        invalid_receipt = error if isinstance(error, QualityVlmResponseInvalidError) else None
        log_event(
            "quality_vlm.evaluate.failed",
            duration_ms=round((time.perf_counter() - started) * 1000),
            error_code=error_code,
            quality_vlm_model=self.model,
            image_hashes={image.role: image.content_hash for image in request.images},
            response_hash=invalid_receipt.response_hash if invalid_receipt else None,
            provider_request_id=(
                invalid_receipt.provider_request_id if invalid_receipt else None
            ),
            usage=invalid_receipt.usage_json if invalid_receipt else None,
        )
