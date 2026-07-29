import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
PRODUCTION = ROOT / "infra/production"
CHECK_ENV = PRODUCTION / "scripts/check-env.sh"
TEMPLATE = PRODUCTION / ".env.production.example"
SCRIPTS = PRODUCTION / "scripts"
SMOKE_TEST = SCRIPTS / "smoke-test.sh"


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
    assert '"${compose[@]}" pull --quiet api admin-web' in deploy_source
    assert 'mv "$CANDIDATE" "$CURRENT"' in deploy_source
    assert "application_switch_started=0" in deploy_source
    assert 'if [ "$application_switch_started" -eq 1 ]' in deploy_source
    assert "useradd --create-home --shell /bin/bash wangjia-deploy" in prepare_source
    assert "usermod --password 'NP' wangjia-deploy" in prepare_source
    assert "passwd --lock wangjia-deploy" not in prepare_source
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
            "SMOKE_RETRY_ATTEMPTS": "1",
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
    docker_log = tmp_path / "docker.log"
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$DOCKER_LOG"\nexit 0\n',
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)
    curl_log = tmp_path / "curl.log"
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$CURL_LOG"\nexit 0\n',
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)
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
            "DOCKER_LOG": str(docker_log),
            "CURL_LOG": str(curl_log),
            "COMPOSE_PROJECT_NAME": "wangjia-isolated",
            "IMAGE_REGISTRY": "127.0.0.1:15000",
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "SMOKE_USERNAME": "smoke-user",
            "SMOKE_PASSWORD": "smoke-password",
            "SMOKE_CLIENT_ID": "platform-admin-web",
        },
    )

    assert result.returncode == 0, result.stderr
    assert current.read_text(encoding="utf-8") == (
        "API_IMAGE=127.0.0.1:15000/acme/wangjia-sh-api:2222222\n"
        "ADMIN_WEB_IMAGE=127.0.0.1:15000/acme/wangjia-sh-admin-web:2222222\n"
    )
    docker_commands = docker_log.read_text(encoding="utf-8")
    assert "--project-name wangjia-isolated" in docker_commands
    assert "pull --quiet api admin-web" in docker_commands
    smoke_requests = curl_log.read_text(encoding="utf-8")
    assert "http://127.0.0.1:8000/healthz" in smoke_requests
    assert "http://127.0.0.1:8000/readyz" in smoke_requests
    assert "http://127.0.0.1:8080/admin/" in smoke_requests
    assert not (deploy_dir / ".release.env.tmp").exists()


def test_smoke_test_retries_transient_startup_failures(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    curl_count = tmp_path / "curl-count"
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/bin/sh\n"
        "count=0\n"
        "if [ -f \"$CURL_COUNT\" ]; then count=$(cat \"$CURL_COUNT\"); fi\n"
        "count=$((count + 1))\n"
        "printf '%s\\n' \"$count\" > \"$CURL_COUNT\"\n"
        "if [ \"$count\" -le 2 ]; then exit 52; fi\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)
    fake_jq = fake_bin / "jq"
    fake_jq.write_text(
        "#!/bin/sh\n"
        "if [ \"$1\" = \"-n\" ]; then echo '{}'; else echo 'smoke-token'; fi\n",
        encoding="utf-8",
    )
    fake_jq.chmod(0o755)
    fake_sleep = fake_bin / "sleep"
    fake_sleep.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_sleep.chmod(0o755)

    result = subprocess.run(
        ["bash", str(SMOKE_TEST)],
        text=True,
        capture_output=True,
        check=False,
        env={
            "CURL_COUNT": str(curl_count),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "SMOKE_USERNAME": "smoke-user",
            "SMOKE_PASSWORD": "smoke-password",
            "SMOKE_CLIENT_ID": "platform-admin-web",
            "SMOKE_RETRY_ATTEMPTS": "3",
            "SMOKE_RETRY_DELAY_SECONDS": "0",
        },
    )

    assert result.returncode == 0, result.stderr
    assert int(curl_count.read_text(encoding="utf-8")) >= 8


def test_smoke_test_uses_platform_authorized_endpoint_for_initial_admin(
    tmp_path: Path,
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    curl_log = tmp_path / "curl.log"
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' \"$*\" >> \"$CURL_LOG\"\n"
        "case \"$*\" in\n"
        "  *'/api/v1/admin/dashboard/summary'*) exit 22 ;;\n"
        "  *) exit 0 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)
    fake_jq = fake_bin / "jq"
    fake_jq.write_text(
        "#!/bin/sh\n"
        "if [ \"$1\" = \"-n\" ]; then echo '{}'; else echo 'smoke-token'; fi\n",
        encoding="utf-8",
    )
    fake_jq.chmod(0o755)

    result = subprocess.run(
        ["bash", str(SMOKE_TEST)],
        text=True,
        capture_output=True,
        check=False,
        env={
            "CURL_LOG": str(curl_log),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "SMOKE_USERNAME": "admin",
            "SMOKE_PASSWORD": "admin-password",
            "SMOKE_CLIENT_ID": "platform-admin-web",
        },
    )

    assert result.returncode == 0, result.stderr
    requests = curl_log.read_text(encoding="utf-8")
    assert "/api/v1/identity/me/sessions" in requests
    assert "/api/v1/admin/dashboard/summary" not in requests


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
    previous = deploy_dir / ".release.previous.env"
    previous_release = (
        "API_IMAGE=ghcr.io/acme/wangjia-sh-api:0000000\n"
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:0000000\n"
    )
    previous.write_text(previous_release, encoding="utf-8")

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
    assert previous.read_text(encoding="utf-8") == previous_release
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
    assert 'mc mb --ignore-existing "local/$OBJECT_STORAGE_BUCKET"' in backup_source
    assert 'mc ls "cos/$COS_BACKUP_BUCKET/$BACKUP_SOURCE_ID"' in backup_source
    assert "mc mirror" in backup_source
    assert "--path off" in backup_source
    assert '--user "$(id -u):$(id -g)"' in backup_source
    assert "MC_CONFIG_DIR=/tmp/.mc" in backup_source
    assert "/root/.mc" not in backup_source
    assert "set -x" not in backup_source
    assert "set -euo pipefail" in restore_source
    assert "pg_restore" in restore_source
    assert "--confirm-empty" in restore_source
    assert '"wangjia-prod"' in restore_source
    assert "--path off" in restore_source
    assert '--user "$(id -u):$(id -g)"' in restore_source
    assert "MC_CONFIG_DIR=/tmp/.mc" in restore_source
    assert "/root/.mc" not in restore_source
    assert (
        'mc ls "cos/$COS_BACKUP_BUCKET/$RESTORE_SOURCE_ID/minio"' in restore_source
    )
    assert "User=wangjia-deploy" in service_source
    assert "OnCalendar=*-*-* 00/6:15:00" in timer_source
    assert "systemctl enable --now wangjia-backup.timer" in prepare_source
    assert "/etc/nginx/sites-enabled/default" in prepare_source
