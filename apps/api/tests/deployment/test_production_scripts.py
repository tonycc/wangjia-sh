import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
PRODUCTION = ROOT / "infra/production"
CHECK_ENV = PRODUCTION / "scripts/check-env.sh"
TEMPLATE = PRODUCTION / ".env.production.example"
SCRIPTS = PRODUCTION / "scripts"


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


def test_check_env_rejects_quoted_placeholder_values(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.production"
    env_file.write_text(
        _valid_env().replace(
            "POSTGRES_PASSWORD=postgres-secret-value",
            'POSTGRES_PASSWORD="CHANGE_ME_POSTGRES_PASSWORD"',
        ),
        encoding="utf-8",
    )

    result = _run_check(env_file)

    assert result.returncode != 0
    assert "POSTGRES_PASSWORD" in result.stderr


def test_check_env_warns_about_unknown_legacy_variables(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.production"
    env_file.write_text(_valid_env() + "LEGACY_OPTION=retired\n", encoding="utf-8")

    result = _run_check(env_file)

    assert result.returncode == 0, result.stderr
    assert "LEGACY_OPTION" in result.stderr
    assert "warning" in result.stderr.lower()


def test_release_scripts_define_atomic_switch_and_safe_deployment_user() -> None:
    deploy_source = (SCRIPTS / "deploy.sh").read_text(encoding="utf-8")
    prepare_source = (SCRIPTS / "prepare-host.sh").read_text(encoding="utf-8")

    assert ".release.env.tmp" in deploy_source
    assert ".env.production" in deploy_source
    assert ".release.env" in deploy_source
    assert "run --rm migration" in deploy_source
    assert 'mv "$CANDIDATE" "$CURRENT"' in deploy_source
    assert "application_switch_started=0" in deploy_source
    assert 'if [ "$application_switch_started" -eq 1 ]' in deploy_source
    assert "useradd --create-home --shell /bin/bash wangjia-deploy" in prepare_source
    assert "passwd --lock wangjia-deploy" in prepare_source
    assert "usermod --append --groups docker wangjia-deploy" in prepare_source
    assert "/opt/wangjia-sh" in prepare_source
    assert "/var/lib/wangjia-backups" in prepare_source
    assert "nologin" not in prepare_source


def test_deploy_keeps_current_release_when_smoke_fails(tmp_path: Path) -> None:
    deploy_dir = tmp_path / "deployment"
    deploy_dir.mkdir()
    (deploy_dir / ".env.production").write_text(_valid_env(), encoding="utf-8")
    (deploy_dir / ".env.production.example").write_text(
        TEMPLATE.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (deploy_dir / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    current = deploy_dir / ".release.env"
    original_release = (
        "API_IMAGE=ghcr.io/acme/wangjia-sh-api:1111111\n"
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:1111111\n"
    )
    current.write_text(original_release, encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_docker = fake_bin / "docker"
    fake_docker.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_docker.chmod(0o755)
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        '#!/bin/sh\ncase "$*" in *"/readyz"*) exit 22 ;; *) exit 0 ;; esac\n',
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    result = subprocess.run(
        ["bash", str(SCRIPTS / "deploy.sh"), "acme", "2222222"],
        text=True,
        capture_output=True,
        check=False,
        env={
            "DEPLOY_DIR": str(deploy_dir),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "SMOKE_USERNAME": "smoke-user",
            "SMOKE_PASSWORD": "smoke-password",
            "SMOKE_CLIENT_ID": "platform-admin-web",
        },
    )

    assert result.returncode != 0
    assert "Deployment failed; rolling back" in result.stderr
    assert current.read_text(encoding="utf-8") == original_release
    assert (deploy_dir / ".release.previous.env").read_text(encoding="utf-8") == original_release
    assert not (deploy_dir / ".release.env.tmp").exists()


def test_deploy_commits_candidate_only_after_successful_smoke(tmp_path: Path) -> None:
    deploy_dir = tmp_path / "deployment"
    deploy_dir.mkdir()
    (deploy_dir / ".env.production").write_text(_valid_env(), encoding="utf-8")
    (deploy_dir / ".env.production.example").write_text(
        TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (deploy_dir / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    current = deploy_dir / ".release.env"
    current.write_text(
        "API_IMAGE=ghcr.io/acme/wangjia-sh-api:1111111\n"
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:1111111\n",
        encoding="utf-8",
    )

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for command in ("docker", "curl"):
        executable = fake_bin / command
        executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        executable.chmod(0o755)
    fake_jq = fake_bin / "jq"
    fake_jq.write_text(
        "#!/bin/sh\n"
        "if [ \"$1\" = \"-n\" ]; then echo '{}'; else echo 'smoke-token'; fi\n",
        encoding="utf-8",
    )
    fake_jq.chmod(0o755)

    result = subprocess.run(
        ["bash", str(SCRIPTS / "deploy.sh"), "acme", "2222222"],
        text=True,
        capture_output=True,
        check=False,
        env={
            "DEPLOY_DIR": str(deploy_dir),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "SMOKE_USERNAME": "smoke-user",
            "SMOKE_PASSWORD": "smoke-password",
            "SMOKE_CLIENT_ID": "platform-admin-web",
        },
    )

    assert result.returncode == 0, result.stderr
    assert current.read_text(encoding="utf-8") == (
        "API_IMAGE=ghcr.io/acme/wangjia-sh-api:2222222\n"
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:2222222\n"
    )
    assert not (deploy_dir / ".release.env.tmp").exists()


def test_migration_failure_does_not_trigger_application_rollback(tmp_path: Path) -> None:
    deploy_dir = tmp_path / "deployment"
    deploy_dir.mkdir()
    (deploy_dir / ".env.production").write_text(_valid_env(), encoding="utf-8")
    (deploy_dir / ".env.production.example").write_text(
        TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (deploy_dir / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    current = deploy_dir / ".release.env"
    original_release = (
        "API_IMAGE=ghcr.io/acme/wangjia-sh-api:1111111\n"
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:1111111\n"
    )
    current.write_text(original_release, encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        '#!/bin/sh\ncase "$*" in *"run --rm migration"*) exit 23 ;; *) exit 0 ;; esac\n',
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)

    result = subprocess.run(
        ["bash", str(SCRIPTS / "deploy.sh"), "acme", "2222222"],
        text=True,
        capture_output=True,
        check=False,
        env={"DEPLOY_DIR": str(deploy_dir), "PATH": f"{fake_bin}:/usr/bin:/bin"},
    )

    assert result.returncode != 0
    assert "rolling back" not in result.stderr.lower()
    assert current.read_text(encoding="utf-8") == original_release
    assert not (deploy_dir / ".release.env.tmp").exists()


def test_backup_restore_and_timer_preserve_offsite_recovery_contract() -> None:
    backup_source = (SCRIPTS / "backup.sh").read_text(encoding="utf-8")
    restore_source = (SCRIPTS / "restore.sh").read_text(encoding="utf-8")
    prepare_source = (SCRIPTS / "prepare-host.sh").read_text(encoding="utf-8")
    service_source = (
        PRODUCTION / "systemd/wangjia-backup.service"
    ).read_text(encoding="utf-8")
    timer_source = (
        PRODUCTION / "systemd/wangjia-backup.timer"
    ).read_text(encoding="utf-8")

    assert "set -euo pipefail" in backup_source
    assert "pg_dump" in backup_source
    assert "--format=custom" in backup_source
    assert "BACKUP_SOURCE_ID" in backup_source
    assert "mc mirror" in backup_source
    assert "set -x" not in backup_source
    assert "set -euo pipefail" in restore_source
    assert "pg_restore" in restore_source
    assert "--confirm-empty" in restore_source
    assert '"wangjia-prod"' in restore_source
    assert "User=wangjia-deploy" in service_source
    assert "OnCalendar=*-*-* 00/6:15:00" in timer_source
    assert "systemctl enable --now wangjia-backup.timer" in prepare_source
    assert "/etc/nginx/sites-enabled/default" in prepare_source
