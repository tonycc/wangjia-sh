import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
PRODUCTION = ROOT / "infra/production"
CHECK_ENV = PRODUCTION / "scripts/check-env.sh"
TEMPLATE = PRODUCTION / ".env.production.example"


def _valid_env() -> str:
    return """\
ENV_SCHEMA_VERSION=1
POSTGRES_USER=ai_interior
POSTGRES_PASSWORD=postgres-secret-value
POSTGRES_DB=ai_interior
MINIO_ROOT_USER=wangjia-minio
MINIO_ROOT_PASSWORD=minio-secret-value
OBJECT_STORAGE_BUCKET=ai-interior-prod
OBJECT_STORAGE_REGION=us-east-1
PUBLIC_API_BASE_URL=https://api.wangjia.test
CORS_ALLOWED_ORIGINS=https://admin.wangjia.test
JWT_SECRET_KEY=jwt-secret-value
PHONE_HASH_SECRET=phone-secret-value
CONFIG_ENCRYPTION_KEY=config-secret-value
ADMIN_LOCAL_USERNAME=admin
ADMIN_LOCAL_PASSWORD=admin-secret-value
COS_BACKUP_ENDPOINT=https://cos.ap-guangzhou.myqcloud.com
COS_BACKUP_BUCKET=wangjia-backups
COS_BACKUP_SECRET_ID=cos-secret-id-value
COS_BACKUP_SECRET_KEY=cos-secret-key-value
BACKUP_SOURCE_ID=lighthouse-guangzhou-01
API_HOST_PORT=8000
ADMIN_HOST_PORT=8080
MINIO_API_HOST_PORT=9000
MINIO_CONSOLE_HOST_PORT=9001
"""


def _run_check(env_file: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(CHECK_ENV), str(env_file), str(TEMPLATE)],
        text=True,
        capture_output=True,
        check=False,
    )


def test_check_env_accepts_complete_production_configuration(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.production"
    env_file.write_text(_valid_env(), encoding="utf-8")

    result = _run_check(env_file)

    assert result.returncode == 0, result.stderr


def test_check_env_rejects_missing_required_secret(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.production"
    env_file.write_text(
        _valid_env().replace("CONFIG_ENCRYPTION_KEY=config-secret-value\n", ""),
        encoding="utf-8",
    )

    result = _run_check(env_file)

    assert result.returncode != 0
    assert "CONFIG_ENCRYPTION_KEY" in result.stderr


def test_check_env_rejects_schema_version_mismatch(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.production"
    env_file.write_text(
        _valid_env().replace("ENV_SCHEMA_VERSION=1", "ENV_SCHEMA_VERSION=2"),
        encoding="utf-8",
    )

    result = _run_check(env_file)

    assert result.returncode != 0
    assert "ENV_SCHEMA_VERSION" in result.stderr


def test_check_env_warns_about_unknown_legacy_variables(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.production"
    env_file.write_text(_valid_env() + "LEGACY_OPTION=retired\n", encoding="utf-8")

    result = _run_check(env_file)

    assert result.returncode == 0, result.stderr
    assert "LEGACY_OPTION" in result.stderr
    assert "warning" in result.stderr.lower()
