import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
PRODUCTION = ROOT / "infra/production"
CHECK_ENV = PRODUCTION / "scripts/check-env.sh"
TEMPLATE = PRODUCTION / ".env.production.example"
SCRIPTS = PRODUCTION / "scripts"
SMOKE_TEST = SCRIPTS / "smoke-test.sh"


def _valid_env() -> str:
    return """\
ENV_SCHEMA_VERSION=3
POSTGRES_USER=ai_interior
POSTGRES_PASSWORD=postgres-secret-value
POSTGRES_DB=ai_interior
OBJECT_STORAGE_COS_ENDPOINT=https://cos.ap-guangzhou.myqcloud.com
OBJECT_STORAGE_COS_REGION=ap-guangzhou
OBJECT_STORAGE_COS_BUCKET=wangjia-primary-1234567890
OBJECT_STORAGE_COS_SECRET_ID=primary-cos-secret-id-value
OBJECT_STORAGE_COS_SECRET_KEY=primary-cos-secret-key-value
OBJECT_STORAGE_COS_ADDRESSING_STYLE=virtual
DESIGN_MODEL_COS_ENDPOINT=https://cos.ap-guangzhou.myqcloud.com
DESIGN_MODEL_COS_REGION=ap-guangzhou
DESIGN_MODEL_COS_BUCKET=wangjia-models-1234567890
DESIGN_MODEL_COS_SECRET_ID=model-cos-secret-id-value
DESIGN_MODEL_COS_SECRET_KEY=model-cos-secret-key-value
DESIGN_MODEL_COS_ADDRESSING_STYLE=virtual
PUBLIC_API_BASE_URL=https://api.wangjia.test
CORS_ALLOWED_ORIGINS=https://admin.wangjia.test
JWT_SECRET_KEY=jwt-secret-value
PHONE_HASH_SECRET=phone-secret-value
CONFIG_ENCRYPTION_KEY=config-secret-value
ADMIN_LOCAL_USERNAME=admin
ADMIN_LOCAL_PASSWORD=admin-secret-value
MODEL_DERIVATION_MIN_HOST_CPU_CORES=4
MODEL_DERIVATION_MIN_HOST_MEMORY_BYTES=8589934592
MODEL_DERIVATION_MIN_FREE_BYTES=3221225472
MODEL_DERIVATION_CPU_LIMIT=2.0
MODEL_DERIVATION_MEMORY_LIMIT=4g
MODEL_DERIVATION_PIDS_LIMIT=256
MODEL_DERIVATION_TIMEOUT_SECONDS=1200
MODEL_DERIVATION_STALE_AFTER_SECONDS=1800
MODEL_DERIVATION_MAX_ATTEMPTS=3
COS_BACKUP_ENDPOINT=https://cos.ap-guangzhou.myqcloud.com
COS_BACKUP_BUCKET=wangjia-backups
COS_BACKUP_SECRET_ID=cos-secret-id-value
COS_BACKUP_SECRET_KEY=cos-secret-key-value
BACKUP_SOURCE_ID=lighthouse-guangzhou-01
API_HOST_PORT=8000
ADMIN_HOST_PORT=8080
"""


def _write_model_host_tools(fake_bin: Path) -> None:
    commands = {
        "uname": "#!/bin/sh\necho x86_64\n",
        "nproc": "#!/bin/sh\necho 8\n",
        "free": (
            "#!/bin/sh\n"
            "echo '              total        used        free'\n"
            "echo 'Mem:    17179869184  1073741824 16106127360'\n"
        ),
        "df": (
            "#!/bin/sh\n"
            "echo 'Filesystem 1-blocks Used Available Capacity Mounted on'\n"
            "echo '/dev/test 21474836480 1073741824 20401094656 5% /tmp'\n"
        ),
    }
    for name, source in commands.items():
        path = fake_bin / name
        path.write_text(source, encoding="utf-8")
        path.chmod(0o755)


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
        _valid_env().replace("ENV_SCHEMA_VERSION=3", "ENV_SCHEMA_VERSION=2"),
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


@pytest.mark.parametrize("key", ["DESIGN_MODEL_COS_BUCKET", "COS_BACKUP_BUCKET"])
def test_check_env_rejects_shared_primary_bucket(tmp_path: Path, key: str) -> None:
    env_file = tmp_path / ".env.production"
    lines = [
        f"{key}=wangjia-primary-1234567890" if line.startswith(f"{key}=") else line
        for line in _valid_env().splitlines()
    ]
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = _run_check(env_file)

    assert result.returncode != 0
    assert f"must differ from {key}" in result.stderr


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
    assert 'pull_services=(api admin-web model-derivation-worker)' in deploy_source
    assert '"${compose[@]}" pull --policy missing "$service"' in deploy_source
    assert "--quiet" not in deploy_source
    assert "--entrypoint /opt/blender/blender" in deploy_source
    assert "model-derivation-worker --version" in deploy_source
    assert '"MODEL_DERIVATION_ENABLED=true"' in deploy_source
    assert "check-model-derivation-host.sh" in deploy_source
    assert "resolve_model_derivation_image" in deploy_source
    assert "MODEL_DERIVATION_REUSE" in deploy_source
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
        "MODEL_DERIVATION_IMAGE=ghcr.io/acme/wangjia-sh-model-derivation:1111111\n"
        "MODEL_DERIVATION_ENABLED=true\n"
    )
    current.write_text(original_release, encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_model_host_tools(fake_bin)
    docker_log = tmp_path / "docker.log"
    candidate_present_at_logs = tmp_path / "candidate-at-logs.txt"
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$*" >> "{docker_log}"\n'
        'case "$*" in\n'
        '  *" logs --tail=120 --no-color "*) '
        f'[ -f "{deploy_dir}/.release.env.tmp" ] '
        f'&& echo present > "{candidate_present_at_logs}" ;;\n'
        "esac\n"
        "exit 0\n",
        encoding="utf-8",
    )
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
            "MODEL_DERIVATION_DOCKER_ROOT": "/tmp",
            "SMOKE_USERNAME": "smoke-user",
            "SMOKE_PASSWORD": "smoke-password",
            "SMOKE_CLIENT_ID": "platform-admin-web",
            "SMOKE_RETRY_ATTEMPTS": "1",
        },
    )

    assert result.returncode != 0
    assert "Deployment failed; dumping recent application logs" in result.stderr
    assert "Deployment failed; rolling back" in result.stderr
    docker_commands = docker_log.read_text(encoding="utf-8")
    assert "logs --tail=120 --no-color api celery-worker celery-beat admin-web" in docker_commands
    assert candidate_present_at_logs.read_text(encoding="utf-8").strip() == "present"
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
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:1111111\n"
        "MODEL_DERIVATION_IMAGE=ghcr.io/acme/wangjia-sh-model-derivation:1111111\n"
        "MODEL_DERIVATION_ENABLED=true\n",
        encoding="utf-8",
    )

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_model_host_tools(fake_bin)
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
            "MODEL_DERIVATION_DOCKER_ROOT": "/tmp",
            "SMOKE_USERNAME": "smoke-user",
            "SMOKE_PASSWORD": "smoke-password",
            "SMOKE_CLIENT_ID": "platform-admin-web",
        },
    )

    assert result.returncode == 0, result.stderr
    assert current.read_text(encoding="utf-8") == (
        "API_IMAGE=127.0.0.1:15000/acme/wangjia-sh-api:2222222\n"
        "ADMIN_WEB_IMAGE=127.0.0.1:15000/acme/wangjia-sh-admin-web:2222222\n"
        "PLAN_WEB_IMAGE=127.0.0.1:15000/acme/wangjia-sh-plan-web:2222222\n"
        "MODEL_DERIVATION_IMAGE=127.0.0.1:15000/acme/wangjia-sh-model-derivation:2222222\n"
        "MODEL_DERIVATION_ENABLED=true\n"
    )
    docker_commands = docker_log.read_text(encoding="utf-8")
    assert "--project-name wangjia-isolated" in docker_commands
    assert docker_commands.index("pull --policy missing api") < docker_commands.index(
        "pull --policy missing admin-web"
    )
    assert docker_commands.index("pull --policy missing admin-web") < docker_commands.index(
        "pull --policy missing model-derivation-worker"
    )
    assert "--quiet" not in docker_commands
    smoke_requests = curl_log.read_text(encoding="utf-8")
    assert "http://127.0.0.1:8000/healthz" in smoke_requests
    assert "http://127.0.0.1:8000/readyz" in smoke_requests
    assert "http://127.0.0.1:8080/admin/" in smoke_requests
    assert not (deploy_dir / ".release.env.tmp").exists()
    # 主存储必须在迁移与应用切换之前，用候选镜像完成连通性检查
    storage_check = docker_commands.index("object_storage.py check OBJECT_STORAGE_COS")
    assert storage_check < docker_commands.index("run --rm migration-expand")
    assert "127.0.0.1:15000/acme/wangjia-sh-api:2222222 /opt/object_storage.py" in docker_commands
    assert "primary-cos-secret-key-value" not in docker_commands
    assert "minio" not in docker_commands
    # 网站默认关闭：不拉镜像、不启动，之前启动过的会停掉。
    assert "pull --policy missing plan-web" not in docker_commands
    assert "rm --stop --force plan-web-api plan-web" in docker_commands


def test_deploy_reuses_previous_model_image_when_requested(tmp_path: Path) -> None:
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
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:1111111\n"
        "MODEL_DERIVATION_IMAGE=ghcr.io/acme/wangjia-sh-model-derivation:aaaaaaa\n"
        "MODEL_DERIVATION_ENABLED=true\n",
        encoding="utf-8",
    )

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_model_host_tools(fake_bin)
    fake_docker = fake_bin / "docker"
    fake_docker.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_docker.chmod(0o755)
    fake_curl = fake_bin / "curl"
    fake_curl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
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
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "MODEL_DERIVATION_DOCKER_ROOT": "/tmp",
            "MODEL_DERIVATION_REUSE": "1",
            "SMOKE_USERNAME": "smoke-user",
            "SMOKE_PASSWORD": "smoke-password",
            "SMOKE_CLIENT_ID": "platform-admin-web",
        },
    )

    assert result.returncode == 0, result.stderr
    assert current.read_text(encoding="utf-8") == (
        "API_IMAGE=ghcr.io/acme/wangjia-sh-api:2222222\n"
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:2222222\n"
        "PLAN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-plan-web:2222222\n"
        "MODEL_DERIVATION_IMAGE=ghcr.io/acme/wangjia-sh-model-derivation:aaaaaaa\n"
        "MODEL_DERIVATION_ENABLED=true\n"
    )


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


def test_rollback_disables_model_worker_for_legacy_two_image_release(tmp_path: Path) -> None:
    deploy_dir = tmp_path / "deployment"
    deploy_dir.mkdir()
    (deploy_dir / ".env.production").write_text(_valid_env(), encoding="utf-8")
    (deploy_dir / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    legacy_release = (
        "API_IMAGE=ghcr.io/acme/wangjia-sh-api:1111111\n"
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:1111111\n"
    )
    (deploy_dir / ".release.env").write_text(legacy_release, encoding="utf-8")
    (deploy_dir / ".release.previous.env").write_text(legacy_release, encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$DOCKER_LOG"\nexit 0\n',
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)

    result = subprocess.run(
        ["bash", str(SCRIPTS / "rollback.sh")],
        text=True,
        capture_output=True,
        check=False,
        env={
            "DEPLOY_DIR": str(deploy_dir),
            "DOCKER_LOG": str(docker_log),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
        },
    )

    assert result.returncode == 0, result.stderr
    normalized = (deploy_dir / ".release.env").read_text(encoding="utf-8")
    assert legacy_release in normalized
    assert (
        "MODEL_DERIVATION_IMAGE="
        "disabled.local/wangjia-sh-model-derivation:legacy-disabled\n"
    ) in normalized
    assert "MODEL_DERIVATION_ENABLED=false\n" in normalized
    docker_commands = docker_log.read_text(encoding="utf-8")
    assert "stop model-derivation-worker" in docker_commands
    assert "rm --stop --force model-derivation-worker" in docker_commands
    assert (
        "up -d --no-deps --wait --wait-timeout 600 "
        "api admin-web celery-worker celery-beat"
    ) in docker_commands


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
        "MODEL_DERIVATION_IMAGE=ghcr.io/acme/wangjia-sh-model-derivation:1111111\n"
        "MODEL_DERIVATION_ENABLED=true\n"
    )
    current.write_text(original_release, encoding="utf-8")
    previous = deploy_dir / ".release.previous.env"
    previous_release = (
        "API_IMAGE=ghcr.io/acme/wangjia-sh-api:0000000\n"
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:0000000\n"
        "MODEL_DERIVATION_IMAGE=ghcr.io/acme/wangjia-sh-model-derivation:0000000\n"
        "MODEL_DERIVATION_ENABLED=true\n"
    )
    previous.write_text(previous_release, encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_model_host_tools(fake_bin)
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
        env={
            "DEPLOY_DIR": str(deploy_dir),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "MODEL_DERIVATION_DOCKER_ROOT": "/tmp",
        },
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
    assert "upload COS_BACKUP" in backup_source
    assert "mirror OBJECT_STORAGE_COS COS_BACKUP" in backup_source
    assert "minio/mc" not in backup_source
    assert "if ! find \"$BACKUP_ROOT\"" in backup_source
    assert "backup uploaded, but one or more expired local backup directories" in backup_source
    assert "set -x" not in backup_source
    assert "set -euo pipefail" in restore_source
    assert "pg_restore" in restore_source
    assert "--confirm-empty" in restore_source
    assert '"wangjia-prod"' in restore_source
    assert "mirror COS_BACKUP OBJECT_STORAGE_COS" in restore_source
    assert "--require-source --require-empty --verify" in restore_source
    assert "minio/mc" not in restore_source
    assert "User=wangjia-deploy" in service_source
    assert "OnCalendar=*-*-* 00/6:15:00" in timer_source
    assert "systemctl enable --now wangjia-backup.timer" in prepare_source
    assert "/etc/nginx/sites-enabled/default" in prepare_source


def test_deploy_records_miniapp_tenant_id_override_and_clears_process_env(tmp_path: Path) -> None:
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
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:1111111\n"
        "MODEL_DERIVATION_IMAGE=ghcr.io/acme/wangjia-sh-model-derivation:aaaaaaa\n"
        "MODEL_DERIVATION_ENABLED=true\n",
        encoding="utf-8",
    )

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_model_host_tools(fake_bin)
    env_leak_log = tmp_path / "env-leak.log"
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        "#!/bin/sh\n"
        f'printf "MINIAPP_TENANT_ID=%s\\n" "${{MINIAPP_TENANT_ID:-<unset>}}" >> "{env_leak_log}"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)
    fake_curl = fake_bin / "curl"
    fake_curl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_curl.chmod(0o755)
    fake_jq = fake_bin / "jq"
    fake_jq.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-n" ]; then echo \'{}\'; else echo \'smoke-token\'; fi\n',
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
            "MODEL_DERIVATION_DOCKER_ROOT": "/tmp",
            "MODEL_DERIVATION_REUSE": "1",
            "MINIAPP_TENANT_ID": "gz-zhengyu",
            "SMOKE_USERNAME": "smoke-user",
            "SMOKE_PASSWORD": "smoke-password",
            "SMOKE_CLIENT_ID": "platform-admin-web",
        },
    )

    assert result.returncode == 0, result.stderr
    assert "MINIAPP_TENANT_ID=gz-zhengyu\n" in current.read_text(encoding="utf-8")
    assert all(
        line == "MINIAPP_TENANT_ID=<unset>"
        for line in env_leak_log.read_text(encoding="utf-8").splitlines()
    )


def test_deploy_rejects_invalid_miniapp_tenant_id(tmp_path: Path) -> None:
    deploy_dir = tmp_path / "deployment"
    deploy_dir.mkdir()

    result = subprocess.run(
        ["bash", str(SCRIPTS / "deploy.sh"), "acme", "2222222"],
        text=True,
        capture_output=True,
        check=False,
        env={
            "DEPLOY_DIR": str(deploy_dir),
            "PATH": "/usr/bin:/bin",
            "MINIAPP_TENANT_ID": "bad tenant",
        },
    )

    assert result.returncode != 0
    assert "MINIAPP_TENANT_ID" in result.stderr


def _storage_deployment(tmp_path: Path, extra_env: str = "") -> tuple[dict[str, str], Path]:
    deploy_dir = tmp_path / "deployment"
    deploy_dir.mkdir()
    (deploy_dir / ".env.production").write_text(_valid_env() + extra_env, encoding="utf-8")
    (deploy_dir / ".release.env").write_text(
        "API_IMAGE=ghcr.io/acme/wangjia-sh-api:1111111\n", encoding="utf-8"
    )
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    fake_docker = fake_bin / "docker"
    fake_docker.write_text(
        "#!/bin/sh\n"
        'printf \'%s | bucket=%s\\n\' "$*" "$OBJECT_STORAGE_COS_BUCKET" >> "$DOCKER_LOG"\n'
        # 恢复前的卷存在性检查：报告不存在；其余命令成功，pg_dump 需要非空输出
        'case "$*" in "volume inspect "*) exit 1 ;; *pg_dump*) echo dump ;; esac\n'
        "exit 0\n",
        encoding="utf-8",
    )
    fake_docker.chmod(0o755)
    for name in ("curl", "jq"):
        tool = fake_bin / name
        tool.write_text("#!/bin/sh\necho smoke-token\n", encoding="utf-8")
        tool.chmod(0o755)
    env = {
        "DEPLOY_DIR": str(deploy_dir),
        "DOCKER_LOG": str(docker_log),
        "PATH": f"{fake_bin}:/usr/bin:/bin",
        "SMOKE_USERNAME": "smoke-user",
        "SMOKE_PASSWORD": "smoke-password",
        "SMOKE_CLIENT_ID": "platform-admin-web",
    }
    return env, docker_log


def _run_script(name: str, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPTS / name), *args],
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )


def test_backup_uploads_dump_then_mirrors_primary_bucket(tmp_path: Path) -> None:
    env, docker_log = _storage_deployment(tmp_path)
    env["BACKUP_ROOT"] = str(tmp_path / "backups")

    result = _run_script("backup.sh", env=env)

    assert result.returncode == 0, result.stderr
    commands = docker_log.read_text(encoding="utf-8")
    upload = commands.index("upload COS_BACKUP lighthouse-guangzhou-01/postgres/6hourly/")
    mirrored = commands.index(
        "mirror OBJECT_STORAGE_COS COS_BACKUP --target-prefix lighthouse-guangzhou-01/minio/"
    )
    assert upload < mirrored
    assert "secret-key-value" not in commands


def test_storage_check_failure_stops_deploy_before_switch(tmp_path: Path) -> None:
    env, docker_log = _storage_deployment(tmp_path)
    deploy_dir = Path(env["DEPLOY_DIR"])
    (deploy_dir / ".env.production.example").write_text(
        TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (deploy_dir / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    current = deploy_dir / ".release.env"
    original_release = current.read_text(encoding="utf-8")
    fake_bin = tmp_path / "bin"
    _write_model_host_tools(fake_bin)
    (fake_bin / "docker").write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$DOCKER_LOG"\n'
        'case "$*" in *"object_storage.py check"*) exit 1 ;; esac\n',
        encoding="utf-8",
    )
    env["MODEL_DERIVATION_DOCKER_ROOT"] = "/tmp"

    result = _run_script("deploy.sh", "acme", "2222222", env=env)

    assert result.returncode != 0
    assert "rolling back" not in result.stderr.lower()
    commands = docker_log.read_text(encoding="utf-8")
    assert "object_storage.py check OBJECT_STORAGE_COS" in commands
    assert "migration-expand" not in commands
    assert " up -d " not in commands
    assert current.read_text(encoding="utf-8") == original_release
    assert not (deploy_dir / ".release.env.tmp").exists()


def _restore_args(tmp_path: Path) -> list[str]:
    dump = tmp_path / "source.dump"
    dump.write_text("dump", encoding="utf-8")
    return ["--source", str(dump), "--project", "restore-drill", "--confirm-empty"]


@pytest.mark.parametrize(
    "bucket",
    ["", "wangjia-primary-1234567890", "wangjia-models-1234567890", "wangjia-backups"],
)
def test_restore_refuses_missing_or_production_bucket(tmp_path: Path, bucket: str) -> None:
    env, docker_log = _storage_deployment(tmp_path)
    env["RESTORE_OBJECT_STORAGE_COS_BUCKET"] = bucket

    result = _run_script("restore.sh", *_restore_args(tmp_path), env=env)

    assert result.returncode != 0
    assert "bucket" in result.stderr.lower()
    commands = docker_log.read_text(encoding="utf-8")
    assert "mirror" not in commands
    assert "compose" not in commands


def test_restore_never_targets_production_bucket(tmp_path: Path) -> None:
    env, docker_log = _storage_deployment(tmp_path)
    env["RESTORE_OBJECT_STORAGE_COS_BUCKET"] = "wangjia-restore-1234567890"

    result = _run_script("restore.sh", *_restore_args(tmp_path), env=env)

    assert result.returncode == 0, result.stderr
    used = [
        line
        for line in docker_log.read_text(encoding="utf-8").splitlines()
        if not line.startswith("volume inspect")
    ]
    assert any("mirror COS_BACKUP OBJECT_STORAGE_COS" in line for line in used)
    assert any(" up -d --no-deps " in line for line in used)
    assert all(line.endswith("bucket=wangjia-restore-1234567890") for line in used)


def test_minio_migration_requires_legacy_credentials(tmp_path: Path) -> None:
    env, docker_log = _storage_deployment(tmp_path)

    result = _run_script("migrate-minio-to-cos.sh", env=env)

    assert result.returncode != 0
    assert "MINIO_ROOT_USER" in result.stderr
    assert not docker_log.exists()


def test_minio_migration_copies_without_overwriting(tmp_path: Path) -> None:
    env, docker_log = _storage_deployment(
        tmp_path,
        "MINIO_ROOT_USER=wangjia-minio\n"
        "MINIO_ROOT_PASSWORD=minio-secret-value\n"
        "OBJECT_STORAGE_BUCKET=wangjia-prod\n",
    )

    result = _run_script("migrate-minio-to-cos.sh", env=env)

    assert result.returncode == 0, result.stderr
    command = docker_log.read_text(encoding="utf-8")
    assert "--network wangjia-prod_default" in command
    assert "mirror LEGACY_MINIO OBJECT_STORAGE_COS --skip-existing --verify" in command
    assert "minio-secret-value" not in command


_PLAN_WEB_ENV = """\
PLAN_WEB_ENABLED=true
PLAN_WEB_BASE_URL=https://plan.wangjia.test
PLAN_WEB_TENCENT_SECRET_ID=plan-web-secret-id
PLAN_WEB_TENCENT_SECRET_KEY=plan-web-secret-key
PLAN_WEB_SMS_SDK_APP_ID=1400000000
PLAN_WEB_SMS_SIGN_NAME=煜空间
PLAN_WEB_SMS_TEMPLATE_ID=100001
PLAN_WEB_CAPTCHA_APP_ID=190000000
PLAN_WEB_CAPTCHA_APP_SECRET_KEY=captcha-secret-value
"""


def test_check_env_accepts_enabled_plan_web(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.production"
    env_file.write_text(_valid_env() + _PLAN_WEB_ENV, encoding="utf-8")
    result = _run_check(env_file)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("line", "replacement", "key"),
    [
        ("PLAN_WEB_ENABLED=true", "PLAN_WEB_ENABLED=yes", "PLAN_WEB_ENABLED"),
        ("https://plan.wangjia.test", "https://plan.wangjia.test/", "PLAN_WEB_BASE_URL"),
        ("https://plan.wangjia.test", "http://plan.wangjia.test", "PLAN_WEB_BASE_URL"),
        ("=1400000000", "=CHANGE_ME_SMS_SDK_APP_ID", "PLAN_WEB_SMS_SDK_APP_ID"),
        ("=190000000", "=not-a-number", "PLAN_WEB_CAPTCHA_APP_ID"),
        ("=captcha-secret-value", "=", "PLAN_WEB_CAPTCHA_APP_SECRET_KEY"),
    ],
)
def test_check_env_rejects_invalid_plan_web(
    tmp_path: Path, line: str, replacement: str, key: str
) -> None:
    env_file = tmp_path / ".env.production"
    env_file.write_text(
        _valid_env() + _PLAN_WEB_ENV.replace(line, replacement), encoding="utf-8"
    )
    result = _run_check(env_file)
    assert result.returncode != 0
    assert key in result.stderr


def _run_with_plan_web(
    tmp_path: Path, script: str, *args: str, previous_has_site: bool = True, status: str = "401"
) -> tuple[subprocess.CompletedProcess[str], Path, str]:
    deploy_dir = tmp_path / "deployment"
    deploy_dir.mkdir()
    (deploy_dir / ".env.production").write_text(_valid_env() + _PLAN_WEB_ENV, encoding="utf-8")
    (deploy_dir / ".env.production.example").write_text(
        TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8"
    )
    (deploy_dir / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    release = (
        "API_IMAGE=ghcr.io/acme/wangjia-sh-api:1111111\n"
        "ADMIN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-admin-web:1111111\n"
        "MODEL_DERIVATION_IMAGE=ghcr.io/acme/wangjia-sh-model-derivation:1111111\n"
        "MODEL_DERIVATION_ENABLED=true\n"
    )
    if previous_has_site:
        release += "PLAN_WEB_IMAGE=ghcr.io/acme/wangjia-sh-plan-web:1111111\n"
    (deploy_dir / ".release.env").write_text(release, encoding="utf-8")
    (deploy_dir / ".release.previous.env").write_text(release, encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write_model_host_tools(fake_bin)
    docker_log = tmp_path / "docker.log"
    for name, body in {
        "docker": f'printf "%s\\n" "$*" >> "{docker_log}"\n'
        f'case "$*" in *" exec -T plan-web-api curl "*) printf {status} ;; esac\n',
        "curl": "exit 0\n",
        "jq": "if [ \"$1\" = \"-n\" ]; then echo '{}'; else echo smoke-token; fi\n",
    }.items():
        tool = fake_bin / name
        tool.write_text(f"#!/bin/sh\n{body}", encoding="utf-8")
        tool.chmod(0o755)

    result = subprocess.run(
        ["bash", str(SCRIPTS / script), *args],
        text=True,
        capture_output=True,
        check=False,
        env={
            "DEPLOY_DIR": str(deploy_dir),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
            "MODEL_DERIVATION_DOCKER_ROOT": "/tmp",
            "SMOKE_USERNAME": "smoke-user",
            "SMOKE_PASSWORD": "smoke-password",
            "SMOKE_CLIENT_ID": "platform-admin-web",
        },
    )
    return result, deploy_dir, docker_log.read_text(encoding="utf-8")


def test_deploy_starts_enabled_plan_web_after_platform_release(tmp_path: Path) -> None:
    result, _deploy_dir, commands = _run_with_plan_web(tmp_path, "deploy.sh", "acme", "2222222")

    assert result.returncode == 0, result.stderr
    assert commands.index("pull --policy missing plan-web") < commands.index("migration-expand")
    platform = commands.index("api admin-web celery-worker celery-beat model-derivation-worker")
    assert platform < commands.index("--wait-timeout 300 plan-web-api plan-web")


def test_plan_web_failure_keeps_the_platform_release(tmp_path: Path) -> None:
    result, deploy_dir, commands = _run_with_plan_web(
        tmp_path, "deploy.sh", "acme", "2222222", status="404"
    )

    assert result.returncode != 0
    assert "platform release is not affected" in result.stderr
    assert "do not rerun this deployment" in result.stderr
    assert "rolling back" not in result.stderr
    assert "wangjia-sh-api:2222222" in (deploy_dir / ".release.env").read_text(encoding="utf-8")
    assert commands.count("up -d --no-deps --wait --wait-timeout 600") == 1


@pytest.mark.parametrize("previous_has_site", [True, False])
def test_rollback_restores_or_stops_plan_web(tmp_path: Path, previous_has_site: bool) -> None:
    result, _deploy_dir, commands = _run_with_plan_web(
        tmp_path, "rollback.sh", previous_has_site=previous_has_site
    )

    assert result.returncode == 0, result.stderr
    started = "--wait-timeout 300 plan-web-api plan-web" in commands
    stopped = "rm --stop --force plan-web-api plan-web" in commands
    assert (started, stopped) == (previous_has_site, not previous_has_site)
