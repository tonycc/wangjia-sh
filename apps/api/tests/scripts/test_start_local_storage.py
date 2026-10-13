"""隔离执行端点映射及桶初始化，不读取真实 .env、不连接存储或启动服务。"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "endpoint,minio,expected",
    [("", "false", ""), ("", "true", "http://minio:9000"),
     ("http://127.0.0.1:9000", "true", "http://minio:9000"),
     ("http://localhost:9000", "false", "http://minio:9000"),
     ("https://storage.example", "true", "https://storage.example")],
)
def test_worker_storage_endpoint_respects_minio_configuration(endpoint, minio, expected):
    script = (Path(__file__).resolve().parents[4] / "scripts/start-local.sh").read_text()
    definitions = script[
        script.index("replace_local_service_address() {"):script.index("run_checks() {")
    ]
    result = subprocess.run(
        ["bash", "-s", "--", endpoint, minio],
        input=definitions + '\nAI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL="$1"\n'
        'with_minio="$2"\nAI_INTERIOR_DATABASE_URL=postgresql://example\n'
        'AI_INTERIOR_REDIS_URL=redis://example\nlocal_redis_port=16379\n'
        'configure_model_derivation_environment\n'
        'printf "%s" "$AI_INTERIOR_MODEL_WORKER_OBJECT_STORAGE_ENDPOINT_URL"\n',
        check=True, text=True, capture_output=True, env={"PATH": os.defpath},
    )
    assert result.stdout == expected


@pytest.mark.parametrize(
    "backend,business,design,expected",
    [
        ("s3", "", "", "true"),
        ("s3", "http://127.0.0.1:9000", "", "true"),
        # 业务存储在 COS、设计模型在本机 MinIO：仍要启动 MinIO，否则模型无法下载。
        ("s3", "https://cos.example", "http://127.0.0.1:9000", "true"),
        ("s3", "https://cos.example", "http://localhost:9000", "true"),
        ("s3", "https://cos.example", "", "false"),
        ("s3", "https://cos.example", "https://models.example", "false"),
        ("local", "", "", "false"),
    ],
)
def test_auto_minio_mode_covers_design_model_storage(backend, business, design, expected):
    script = (Path(__file__).resolve().parents[4] / "scripts/start-local.sh").read_text()
    definitions = script[
        script.index("replace_local_service_address() {"):script.index("run_checks() {")
    ]
    result = subprocess.run(
        ["bash", "-s", "--", backend, business, design],
        input=definitions + '\nauto_minio_mode "$1" "$2" "$3"\n',
        check=True, text=True, capture_output=True, env={"PATH": os.defpath},
    )
    assert result.stdout == expected


@pytest.mark.parametrize(
    "endpoint,style,expected_endpoint,expected_style",
    [
        ("", "", "", ""),
        ("http://127.0.0.1:9000", "", "http://minio:9000", "path"),
        ("https://models.example", "virtual", "https://models.example", "virtual"),
    ],
)
def test_worker_design_storage_mapping(endpoint, style, expected_endpoint, expected_style):
    script = (Path(__file__).resolve().parents[4] / "scripts/start-local.sh").read_text()
    definitions = script[
        script.index("replace_local_service_address() {"):script.index("run_checks() {")
    ]
    result = subprocess.run(
        ["bash", "-s", "--", endpoint, style],
        input=definitions + '\nAI_INTERIOR_DESIGN_MODEL_STORAGE_ENDPOINT_URL="$1"\n'
        'AI_INTERIOR_DESIGN_MODEL_STORAGE_ADDRESSING_STYLE="$2"\n'
        'AI_INTERIOR_DATABASE_URL=postgresql://example\n'
        'AI_INTERIOR_REDIS_URL=redis://example\nlocal_redis_port=16379\n'
        'with_minio=true\nconfigure_model_derivation_environment\n'
        'printf "%s\\n%s" "$AI_INTERIOR_MODEL_WORKER_DESIGN_MODEL_STORAGE_ENDPOINT_URL" '
        '"$AI_INTERIOR_MODEL_WORKER_DESIGN_MODEL_STORAGE_ADDRESSING_STYLE"\n',
        check=True, text=True, capture_output=True, env={"PATH": os.defpath},
    )
    assert result.stdout == f"{expected_endpoint}\n{expected_style}"


def _run_bucket_initialization(tmp_path, business, model, model_bucket="models", error=""):
    script = (Path(__file__).resolve().parents[4] / "scripts/start-local.sh").read_text()
    definitions = script[
        script.index("minio_endpoint_is_local() {"):
        script.index("configure_model_derivation_environment() {")
    ] + script[script.index("ensure_minio_bucket() {"):script.index("start_worker_if_needed() {")]
    runner = tmp_path / "sdk_runner.py"
    runner.write_text('''import json
import os
import sys
from types import SimpleNamespace

def record(method, **kwargs):
    with open(os.environ["TEST_RESULT"], "a") as output:
        output.write(json.dumps({"method": method, **kwargs}) + "\\n")

class ClientError(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}

class Client:
    def head_bucket(self, **kwargs):
        record("head", **kwargs)
        if os.environ["TEST_HEAD_ERROR"]:
            raise ClientError(os.environ["TEST_HEAD_ERROR"])
    def create_bucket(self, **kwargs):
        record("create", **kwargs)
    def put_bucket_policy(self, **kwargs):
        record("policy", **kwargs)

def client(service, **kwargs):
    record("client", service=service, **kwargs)
    return Client()

sys.modules["boto3"] = SimpleNamespace(client=client)
sys.modules["botocore"] = SimpleNamespace(exceptions=SimpleNamespace(ClientError=ClientError))
exec(compile(sys.stdin.read(), "bucket-initialization", "exec"))
''')
    output = tmp_path / "calls.jsonl"
    result = subprocess.run(
        ["bash", "-s"],
        input='set -euo pipefail\n' + definitions + '''
setting_value() { printf "%s" "${!1:-}"; }
log() { :; }
uv() { shift 2; "$TEST_PYTHON" "$TEST_RUNNER" "$@"; }
with_minio=true
ensure_minio_bucket
''',
        env={
            "PATH": os.defpath, "API_DIR": str(tmp_path), "TEST_PYTHON": sys.executable,
            "TEST_RUNNER": str(runner), "TEST_RESULT": str(output), "TEST_HEAD_ERROR": error,
            "AI_INTERIOR_OBJECT_STORAGE_ENDPOINT_URL": business,
            "AI_INTERIOR_OBJECT_STORAGE_BUCKET": "business",
            "AI_INTERIOR_OBJECT_STORAGE_ACCESS_KEY_ID": "external-access",
            "AI_INTERIOR_OBJECT_STORAGE_SECRET_ACCESS_KEY": "external-secret",
            "AI_INTERIOR_DESIGN_MODEL_STORAGE_ENDPOINT_URL": model,
            "AI_INTERIOR_DESIGN_MODEL_STORAGE_BUCKET": model_bucket,
        },
        text=True, capture_output=True,
    )
    calls = (
        [json.loads(line) for line in output.read_text().splitlines()] if output.exists() else []
    )
    return result, calls


@pytest.mark.parametrize(
    "business,model,model_bucket,buckets,public",
    [
        ("https://business.example", "http://127.0.0.1:9000", "models", ["models"], []),
        ("http://localhost:9000", "https://models.example", "models", ["business"], ["business"]),
        ("http://localhost:9000", "http://localhost:9000", "models",
         ["business", "models"], ["business"]),
        ("https://business.example", "https://models.example", "models", [], []),
        ("http://localhost:9000", "", "models", ["business"], ["business"]),
        ("http://localhost:9000", "http://localhost:9000", "business", ["business"], []),
    ],
)
def test_only_local_buckets_are_initialized_without_exposing_models(
    tmp_path, business, model, model_bucket, buckets, public,
):
    result, calls = _run_bucket_initialization(tmp_path, business, model, model_bucket)
    assert result.returncode == 0, result.stderr
    assert [c["Bucket"] for c in calls if c["method"] == "head"] == buckets
    assert [c["Bucket"] for c in calls if c["method"] == "policy"] == public
    if buckets:
        assert calls[0]["endpoint_url"] == "http://127.0.0.1:9000"
        assert calls[0]["aws_access_key_id"] == "minioadmin"
        assert calls[0]["aws_secret_access_key"] == "minioadmin"
    else:
        assert calls == []


@pytest.mark.parametrize("error,should_create", [("404", True), ("AccessDenied", False)])
def test_bucket_creation_only_follows_not_found(tmp_path, error, should_create):
    result, calls = _run_bucket_initialization(
        tmp_path, "https://business.example", "http://localhost:9000", error=error,
    )
    assert (result.returncode == 0) == should_create
    assert [c["Bucket"] for c in calls if c["method"] == "create"] == (
        ["models"] if should_create else []
    )
    assert not any(c["method"] == "policy" for c in calls)
