"""Safe converter boundary for design-model derivation jobs (ASSET-MODEL-003).

The API/worker process owns storage credentials and database state.  The model
converter is an untrusted child process: it receives only local paths plus a
frozen profile, runs without a shell or cloud credentials, and must return a
strict versioned manifest whose paths stay inside the per-job output directory.
"""

from __future__ import annotations

import hashlib
import os
import signal
import subprocess
from math import isfinite
from pathlib import Path, PurePosixPath
from tempfile import TemporaryFile
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.domains.design_assets.artifact_profiles import (
    ARTIFACT_PROFILE_BY_PURPOSE,
    DERIVATION_PROFILE_VERSION,
    derivation_profile_document,
    derivation_profile_hash,
)

DERIVATION_REQUEST_SCHEMA_VERSION = "derivation-request-v1"
DERIVATION_MANIFEST_SCHEMA_VERSION = "derivation-manifest-v1"
DERIVATION_MANIFEST_FILE_NAME = f"{DERIVATION_MANIFEST_SCHEMA_VERSION}.json"
MAX_CONVERTER_MANIFEST_BYTES = 1024 * 1024
MAX_CONVERTER_LOG_TAIL_BYTES = 64 * 1024

_EXPECTED_PURPOSES = frozenset(ARTIFACT_PROFILE_BY_PURPOSE)
_VARIANT_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"


class DerivationError(RuntimeError):
    """Stable worker-facing error with a non-secret diagnostic message."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


class CanonicalFrameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    frame_version: Literal[1] = 1
    unit: Literal["meter"] = "meter"
    up_axis: Literal["+Y"] = "+Y"
    forward_axis: Literal["+Z"] = "+Z"
    origin: Literal["floor_center"] = "floor_center"


class DerivationRequestV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["derivation-request-v1"] = DERIVATION_REQUEST_SCHEMA_VERSION
    job_id: str = Field(min_length=1, max_length=36)
    tenant_id: str = Field(min_length=1, max_length=36)
    design_asset_id: str = Field(min_length=1, max_length=36)
    design_asset_version_id: str = Field(min_length=1, max_length=36)
    source_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    conversion_input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_file: str
    output_directory: str
    profile_version: str
    profile_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    profile: dict[str, Any]
    canonical_frame: CanonicalFrameRequest = Field(default_factory=CanonicalFrameRequest)
    generate_plan_top: bool = False


class CanonicalBounds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_m: tuple[float, float, float]
    max_m: tuple[float, float, float]

    @model_validator(mode="after")
    def validate_order(self) -> CanonicalBounds:
        if not all(isfinite(value) for value in (*self.min_m, *self.max_m)):
            raise ValueError("canonical bounds must contain finite values")
        if any(low > high for low, high in zip(self.min_m, self.max_m, strict=True)):
            raise ValueError("canonical bounds minimum exceeds maximum")
        return self


class ConverterArtifactV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    purpose: str
    variant: str = Field(default="default", pattern=_VARIANT_PATTERN)
    relative_path: str
    format: str
    mime_type: str
    triangle_count: int | None = Field(default=None, ge=0)
    vertex_count: int | None = Field(default=None, ge=0)
    material_count: int | None = Field(default=None, ge=0)
    draw_call_count: int | None = Field(default=None, ge=0)
    max_texture_edge_px: int | None = Field(default=None, ge=0)
    pixel_width: int | None = Field(default=None, ge=1)
    pixel_height: int | None = Field(default=None, ge=1)

    @field_validator("relative_path")
    @classmethod
    def validate_relative_path(cls, value: str) -> str:
        candidate = PurePosixPath(value)
        if (
            not value
            or "\\" in value
            or candidate.is_absolute()
            or ".." in candidate.parts
            or candidate == PurePosixPath(".")
        ):
            raise ValueError("artifact path must be a safe POSIX relative path")
        return str(candidate)

    @model_validator(mode="after")
    def validate_profile_contract(self) -> ConverterArtifactV1:
        profile = ARTIFACT_PROFILE_BY_PURPOSE.get(self.purpose)
        if profile is None:
            raise ValueError(f"unsupported artifact purpose: {self.purpose}")
        if self.format not in profile.allowed_formats:
            raise ValueError(f"unsupported format for {self.purpose}: {self.format}")
        if self.mime_type not in profile.mime_types:
            raise ValueError(f"unsupported MIME for {self.purpose}: {self.mime_type}")
        if self.format == "glb" and (
            self.triangle_count is None
            or self.vertex_count is None
            or self.material_count is None
            or self.draw_call_count is None
            or self.max_texture_edge_px is None
        ):
            raise ValueError(f"GLB metrics are required for {self.purpose}")
        if self.format in {"png", "webp"} and (
            self.pixel_width is None or self.pixel_height is None
        ):
            raise ValueError(f"image dimensions are required for {self.purpose}")
        return self


class ConverterToolchainV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    runtime: str = Field(min_length=1, max_length=64)
    runtime_version: str = Field(min_length=1, max_length=128)
    converter_version: str = Field(min_length=1, max_length=128)
    optimizer_version: str = Field(min_length=1, max_length=128)


class DerivationManifestV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["derivation-manifest-v1"] = DERIVATION_MANIFEST_SCHEMA_VERSION
    profile_version: str
    profile_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    canonical_frame_version: Literal[1]
    canonical_forward_axis: Literal["+Z"]
    source_to_canonical_matrix: tuple[float, ...] = Field(min_length=16, max_length=16)
    canonical_bounds: CanonicalBounds
    toolchain: ConverterToolchainV1
    artifacts: tuple[ConverterArtifactV1, ...]

    @model_validator(mode="after")
    def validate_artifact_set(self) -> DerivationManifestV1:
        grouped: dict[str, list[ConverterArtifactV1]] = {}
        paths: set[str] = set()
        variants: set[tuple[str, str]] = set()
        for artifact in self.artifacts:
            grouped.setdefault(artifact.purpose, []).append(artifact)
            identity = (artifact.purpose, artifact.variant)
            if identity in variants:
                raise ValueError(f"duplicate artifact variant: {identity}")
            variants.add(identity)
            if artifact.relative_path in paths:
                raise ValueError(f"artifact path is reused: {artifact.relative_path}")
            paths.add(artifact.relative_path)

        if set(grouped) != _EXPECTED_PURPOSES:
            missing = sorted(_EXPECTED_PURPOSES.difference(grouped))
            extra = sorted(set(grouped).difference(_EXPECTED_PURPOSES))
            raise ValueError(f"artifact purpose set mismatch; missing={missing}, extra={extra}")

        for purpose, artifacts in grouped.items():
            profile = ARTIFACT_PROFILE_BY_PURPOSE[purpose]
            if not 1 <= len(artifacts) <= profile.max_variant_count:
                raise ValueError(f"artifact variant count is invalid for {purpose}")
            if purpose != "appearance_ref" and artifacts[0].variant != "default":
                raise ValueError(f"{purpose} must use the default variant")
        return self


class ResolvedConverterArtifact(BaseModel):
    """A validated declaration paired with its local regular-file path."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    declaration: ConverterArtifactV1
    path: Path


def build_derivation_request(
    *,
    job_id: str,
    tenant_id: str,
    design_asset_id: str,
    design_asset_version_id: str,
    source_content_hash: str,
    source_file: Path,
    output_directory: Path,
    generate_plan_top: bool = False,
) -> DerivationRequestV1:
    source = _require_regular_file(source_file, code="DERIVATION_SOURCE_UNSAFE")
    if output_directory.is_symlink():
        raise DerivationError("DERIVATION_OUTPUT_UNSAFE", "转换输出目录不能是符号链接")
    output = output_directory.resolve(strict=True)
    if not output.is_dir():
        raise DerivationError("DERIVATION_OUTPUT_UNSAFE", "转换输出目录无效")
    return DerivationRequestV1(
        job_id=job_id,
        tenant_id=tenant_id,
        design_asset_id=design_asset_id,
        design_asset_version_id=design_asset_version_id,
        source_content_hash=source_content_hash,
        conversion_input_hash=_sha256_file(source),
        source_file=str(source),
        output_directory=str(output),
        profile_version=DERIVATION_PROFILE_VERSION,
        profile_hash=derivation_profile_hash(),
        profile=derivation_profile_document(),
        generate_plan_top=generate_plan_top,
    )


def write_derivation_request(path: Path, request: DerivationRequestV1) -> Path:
    parent = path.parent.resolve(strict=True)
    candidate = path.resolve(strict=False)
    if candidate.parent != parent or path.is_symlink():
        raise DerivationError("DERIVATION_REQUEST_UNSAFE", "转换请求路径无效")
    encoded = request.model_dump_json(indent=None).encode("utf-8")
    with candidate.open("xb") as request_file:
        request_file.write(encoded)
    return candidate


def load_derivation_manifest(
    output_directory: Path,
    *,
    expected_profile_hash: str,
    expected_source_hash: str,
) -> tuple[DerivationManifestV1, tuple[ResolvedConverterArtifact, ...]]:
    if output_directory.is_symlink():
        raise DerivationError("DERIVATION_OUTPUT_UNSAFE", "转换输出目录不能是符号链接")
    output = output_directory.resolve(strict=True)
    manifest_path = _path_inside(output, DERIVATION_MANIFEST_FILE_NAME)
    manifest_file = _require_regular_file(
        manifest_path,
        code="DERIVATION_MANIFEST_UNSAFE",
    )
    if manifest_file.stat().st_size > MAX_CONVERTER_MANIFEST_BYTES:
        raise DerivationError("DERIVATION_MANIFEST_TOO_LARGE", "转换 manifest 超过大小上限")
    try:
        manifest = DerivationManifestV1.model_validate_json(manifest_file.read_bytes())
    except (OSError, ValidationError, ValueError) as error:
        raise DerivationError("DERIVATION_MANIFEST_INVALID", "转换 manifest 无效") from error
    if (
        manifest.profile_version != DERIVATION_PROFILE_VERSION
        or manifest.profile_hash != expected_profile_hash
    ):
        raise DerivationError("DERIVATION_PROFILE_MISMATCH", "转换器返回的配置版本不匹配")
    if manifest.source_content_hash != expected_source_hash:
        raise DerivationError("DERIVATION_SOURCE_HASH_MISMATCH", "转换器返回的源哈希不匹配")

    resolved: list[ResolvedConverterArtifact] = []
    for artifact in manifest.artifacts:
        local_path = _path_inside(output, artifact.relative_path)
        resolved.append(
            ResolvedConverterArtifact(
                declaration=artifact,
                path=_require_regular_file(
                    local_path,
                    code="DERIVATION_OUTPUT_UNSAFE",
                ),
            )
        )
    return manifest, tuple(resolved)


class SubprocessDerivationConverter:
    """Run a converter command without a shell and return its validated manifest."""

    def __init__(self, command: tuple[str, ...], *, timeout_seconds: int) -> None:
        if not command or any(not part or "\x00" in part for part in command):
            raise ValueError("converter command must contain non-empty arguments")
        if timeout_seconds <= 0:
            raise ValueError("converter timeout must be positive")
        self.command = command
        self.timeout_seconds = timeout_seconds

    def convert(
        self,
        *,
        request_path: Path,
        request: DerivationRequestV1,
        workspace: Path,
    ) -> tuple[DerivationManifestV1, tuple[ResolvedConverterArtifact, ...]]:
        if workspace.is_symlink():
            raise DerivationError("DERIVATION_WORKSPACE_UNSAFE", "转换工作目录不能是符号链接")
        root = workspace.resolve(strict=True)
        try:
            request_relative_path = request_path.relative_to(root).as_posix()
        except ValueError as error:
            raise DerivationError("DERIVATION_REQUEST_UNSAFE", "转换请求路径越界") from error
        safe_request = _require_regular_file(
            _path_inside(root, request_relative_path),
            code="DERIVATION_REQUEST_UNSAFE",
        )
        requested_output_directory = Path(request.output_directory)
        if requested_output_directory.is_symlink():
            raise DerivationError("DERIVATION_OUTPUT_UNSAFE", "转换输出目录不能是符号链接")
        output_directory = requested_output_directory.resolve(strict=True)
        if not output_directory.is_relative_to(root):
            raise DerivationError("DERIVATION_OUTPUT_UNSAFE", "转换输出目录越界")

        environment = _converter_environment(root)
        command = (*self.command, "--request", str(safe_request))
        with TemporaryFile(dir=root) as process_log:
            try:
                process = subprocess.Popen(  # noqa: S603 - fixed argv, shell is explicitly disabled
                    command,
                    cwd=root,
                    env=environment,
                    shell=False,
                    start_new_session=True,
                    stdin=subprocess.DEVNULL,
                    stdout=process_log,
                    stderr=subprocess.STDOUT,
                )
            except OSError as error:
                raise DerivationError(
                    "DERIVATION_CONVERTER_UNAVAILABLE", "模型转换器无法启动"
                ) from error
            try:
                return_code = process.wait(timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired as error:
                _kill_process_group(process)
                diagnostic = _read_log_tail(process_log)
                raise DerivationError(
                    "DERIVATION_TIMEOUT",
                    _diagnostic_message("模型转换超时", diagnostic),
                ) from error
            diagnostic = _read_log_tail(process_log)

        if return_code != 0:
            if return_code in {-signal.SIGKILL, 137}:
                raise DerivationError(
                    "DERIVATION_RESOURCE_LIMIT",
                    _diagnostic_message("模型转换进程被资源限制终止", diagnostic),
                )
            converter_error = _parse_converter_error(diagnostic)
            if converter_error is not None:
                raise converter_error
            raise DerivationError(
                "DERIVATION_CONVERTER_FAILED",
                _diagnostic_message(f"模型转换失败（退出码 {return_code}）", diagnostic),
            )
        return load_derivation_manifest(
            output_directory,
            expected_profile_hash=request.profile_hash,
            expected_source_hash=request.source_content_hash,
        )


def _converter_environment(workspace: Path) -> dict[str, str]:
    home = workspace / "converter-home"
    temp = workspace / "converter-tmp"
    config = home / "config"
    scripts = home / "scripts"
    datafiles = home / "datafiles"
    for path in (home, temp, config, scripts, datafiles):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TMPDIR": str(temp),
        "BLENDER_USER_CONFIG": str(config),
        "BLENDER_USER_SCRIPTS": str(scripts),
        "BLENDER_USER_DATAFILES": str(datafiles),
    }


def _path_inside(root: Path, relative_path: str) -> Path:
    relative = PurePosixPath(relative_path)
    if (
        not relative_path
        or "\\" in relative_path
        or relative.is_absolute()
        or ".." in relative.parts
        or relative == PurePosixPath(".")
    ):
        raise DerivationError("DERIVATION_OUTPUT_UNSAFE", "转换产物路径无效")
    candidate = root.joinpath(*relative.parts)
    resolved = candidate.resolve(strict=False)
    if not resolved.is_relative_to(root):
        raise DerivationError("DERIVATION_OUTPUT_UNSAFE", "转换产物路径越界")
    return candidate


def _require_regular_file(path: Path, *, code: str) -> Path:
    try:
        if path.is_symlink():
            raise DerivationError(code, "转换文件不能是符号链接")
        resolved = path.resolve(strict=True)
        if not resolved.is_file():
            raise DerivationError(code, "转换文件不是普通文件")
    except OSError as error:
        raise DerivationError(code, "转换文件不存在或不可读取") from error
    return resolved


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as source_file:
            while chunk := source_file.read(1024 * 1024):
                digest.update(chunk)
    except OSError as error:
        raise DerivationError("DERIVATION_SOURCE_UNSAFE", "转换输入无法读取") from error
    return digest.hexdigest()


def _kill_process_group(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def _read_log_tail(process_log: Any) -> str:
    process_log.flush()
    size = process_log.tell()
    process_log.seek(max(0, size - MAX_CONVERTER_LOG_TAIL_BYTES))
    raw = process_log.read(MAX_CONVERTER_LOG_TAIL_BYTES)
    return raw.decode("utf-8", errors="replace").strip()


def _diagnostic_message(prefix: str, diagnostic: str) -> str:
    if not diagnostic:
        return prefix
    # The child receives no secrets, but keep diagnostics bounded before they
    # reach a database error field or structured log.
    return f"{prefix}: {diagnostic[-1000:]}"


def _parse_converter_error(diagnostic: str) -> DerivationError | None:
    marker = "DERIVATION_ERROR["
    start = diagnostic.rfind(marker)
    if start < 0:
        return None
    code_start = start + len(marker)
    code_end = diagnostic.find("]", code_start)
    if code_end < 0:
        return None
    code = diagnostic[code_start:code_end]
    if not code.startswith("DERIVATION_") or not code.replace("_", "").isalnum():
        return None
    message = diagnostic[code_end + 1 :].splitlines()[0].lstrip(": ")
    return DerivationError(code[:80], message[:1000] or "模型转换失败")
