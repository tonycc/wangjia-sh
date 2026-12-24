import json
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
CI_WORKFLOW = ROOT / ".github/workflows/ci.yml"
WORKFLOW = ROOT / ".github/workflows/deploy.yml"
VERIFY_SCRIPT = ROOT / "scripts/verify.mjs"
CONTRACT_WORKFLOW = ROOT / ".github/workflows/production-contract-migration.yml"
API_DOCKERFILE = ROOT / "apps/api/Dockerfile"
MODEL_DOCKERFILE = ROOT / "infra/model-derivation/Dockerfile"
API_PYPROJECT = ROOT / "apps/api/pyproject.toml"
DOCKERIGNORE = ROOT / ".dockerignore"

CI_VERIFY_COMMANDS = {
    "repo": {
        "npm run check:ai-render-retired-paths",
        "npm run check:repo-policy",
        "npm run check:secrets",
        "node --test scripts/check-secrets.test.mjs",
        "python3 scripts/check_attempt_fencing.py",
    },
    "contracts": {
        "导出 OpenAPI 并核对生成类型",
        "npm run check:openapi-drift",
        "npm --workspace packages/api-client run typecheck",
        "npm --workspace packages/api-client run test",
        "npm --workspace packages/api-client run check:contents",
        "npm --workspace packages/shared-contracts run typecheck",
    },
    "admin": {
        "npm --workspace packages/plan-editor run typecheck",
        "npm --workspace packages/plan-editor run test",
        "npm --workspace packages/plan-editor run build",
        "npm run typecheck:admin",
        "npm run lint:admin",
        "npm --workspace apps/admin-web run validate:ui",
        "npm --workspace apps/admin-web run test",
        "npm --workspace apps/admin-web run build",
        "npm --workspace apps/plan-web run typecheck",
        "npm --workspace apps/plan-web run test",
        "npm --workspace apps/plan-web run build",
    },
}


def test_ci_verify_groups_run_all_required_commands() -> None:
    result = subprocess.run(
        ["node", str(VERIFY_SCRIPT), "--list"],
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    groups = json.loads(result.stdout)
    for group, required in CI_VERIFY_COMMANDS.items():
        assert required <= set(groups[group])


def test_ci_workflow_runs_on_pr_and_main_without_deploying_production() -> None:
    source = CI_WORKFLOW.read_text(encoding="utf-8")
    trigger_section = source.split("\njobs:\n", 1)[0]

    assert "pull_request:" in trigger_section
    assert "branches: [main]" in trigger_section
    assert "workflow_call:" in trigger_section
    assert "workflow_dispatch:" in trigger_section
    assert "push:" not in trigger_section
    assert "deploy:" not in source
    assert "environment: production" not in source
    assert "appleboy/ssh-action" not in source
    for group in CI_VERIFY_COMMANDS:
        assert f"run: npm run verify -- {group}\n" in source
    assert "shard: [0, 1]" in source
    assert "PYTEST_SHARD_INDEX: ${{ matrix.shard }}" in source
    assert "PYTEST_SHARD_TOTAL: 2" in source
    assert "enable-cache: true" in source
    assert "--dist=worksteal" in source
    assert "--durations=30" in source
    assert "pytest --collect-only" not in source
    assert "verify-model:" in source
    assert "target: acceptance" in source
    assert "needs.changes.outputs.model == 'true'" in source
    assert "production:\n              - 'apps/api/**'" not in source
    assert "- 'apps/api/app/**'" in source
    assert "- 'apps/api/scripts/**'" in source
    production_paths = source.split("            production:\n", 1)[1]
    production_paths = production_paths.split("            api:\n", 1)[0]
    assert "- 'apps/plan-web/**'" in production_paths
    api_paths = source.split("            api:\n", 1)[1].split("            admin:\n", 1)[0]
    assert "- 'infra/production/**'" in api_paths
    assert "inputs.rebuild_model" in source
    model_paths = source.split("            model:\n", 1)[1].split(
        "\n      - name: Run repository policy checks", 1
    )[0]
    assert "apps/api/app/**" not in model_paths
    for path in (
        "apps/api/app/domains/design_assets/**",
        "apps/api/app/domains/identity/base.py",
        "apps/api/app/workers/celery_app.py",
        "apps/api/app/workers/design_asset_tasks.py",
        "apps/api/app/core/config.py",
        "apps/api/app/core/storage.py",
        "apps/api/app/db/base.py",
        "apps/api/app/db/session.py",
        "infra/model-derivation/**",
    ):
        assert f"- '{path}'" in model_paths


def test_deploy_workflow_is_manual_main_guarded_and_deploys_sha_images() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")
    trigger_section = source.split("\nenv:\n", 1)[0]
    assert "workflow_dispatch:" in trigger_section
    assert "push:" not in trigger_section
    assert "pull_request:" not in trigger_section

    for job in ("guard-main:", "verify:", "build:", "package:", "deploy:"):
        assert job in source
    assert "git merge-base --is-ancestor \"$GITHUB_SHA\" origin/main" in source
    assert "uses: ./.github/workflows/ci.yml" in source
    assert "force_all: true" in source
    assert "git pull" not in source
    assert ":latest" not in source
    assert "environment: production" in source
    assert "PRODUCTION_BOOTSTRAPPED" in source
    assert "infra/production" in source
    assert "github.sha" in source
    assert "actions/upload-artifact" in source
    assert "actions/download-artifact" in source
    assert "smoke is executed inside deploy.sh" in source
    assert "command_timeout: 180m" in source
    assert "wangjia-sh-model-derivation:${{ github.sha }}" in source
    assert "wangjia-sh-blender-runtime:" in source
    assert "infra/model-derivation/Dockerfile" in source
    assert "infra/model-derivation/Dockerfile.blender-runtime" in source
    assert "build-contexts:" in source
    assert "blender-runtime=docker-image://" in source
    assert "platforms: linux/amd64" in source
    assert source.count("passphrase: ${{ secrets.DEPLOY_SSH_PASSPHRASE }}") == 2
    assert "run_full_ci:" in trigger_section
    assert "needs.guard-main.outputs.run_verify == 'true'" in source
    verify_ok_expr = "(needs.verify.result == 'success' || needs.verify.result == 'skipped')"
    assert source.count(verify_ok_expr) == 7
    assert "needs.build.result == 'success'" in source
    assert "needs.package.result == 'success'" in source
    assert "MODEL_DERIVATION_REUSE" in source
    assert "MINIAPP_TENANT_ID: ${{ vars.MINIAPP_TENANT_ID }}" in source
    assert "model_reuse" in source
    for job in (
        "build-api:",
        "build-admin:",
        "build-plan-web:",
        "build-blender-runtime:",
        "build-model:",
    ):
        assert job in source
    assert "target: runtime" in source
    assert "inputs.rebuild_model" in source


def test_contract_migration_workflow_is_manual_backed_up_and_release_bound() -> None:
    source = CONTRACT_WORKFLOW.read_text(encoding="utf-8")

    assert "workflow_dispatch:" in source
    assert "environment: production" in source
    assert "group: production-deploy" in source
    assert "cancel-in-progress: false" in source
    assert "DROP_STYLE_COVER_AFTER_BACKUP_AND_DRAIN" in source
    assert "RETENTION_DAYS=36500 ./scripts/backup.sh" in source
    assert "verify_active_api_only" in source
    assert "./scripts/run-contract-migration.sh" in source
    assert 'current_git_sha=${current_api_image#"$expected_prefix"}' in source
    assert 'run-contract-migration.sh "$IMAGE_OWNER" "$current_git_sha"' in source
    assert "github.sha" not in source
    assert source.index("RETENTION_DAYS=36500 ./scripts/backup.sh") < source.index(
        "./scripts/run-contract-migration.sh"
    )
    assert source.count("passphrase: ${{ secrets.DEPLOY_SSH_PASSPHRASE }}") == 1


def test_model_image_separates_runtime_source_from_expensive_acceptance() -> None:
    dockerfile = MODEL_DOCKERFILE.read_text(encoding="utf-8")
    blender_dockerfile = (ROOT / "infra/model-derivation/Dockerfile.blender-runtime").read_text(
        encoding="utf-8"
    )

    assert "FROM debian:bookworm-slim AS blender-runtime" in dockerfile
    assert "COPY --from=blender-runtime /opt/blender /opt/blender" in dockerfile
    assert "FROM python:3.12-slim-bookworm AS runtime" in dockerfile
    assert "FROM runtime AS acceptance" in dockerfile
    assert "COPY apps/api/app/ ./app/" in dockerfile
    assert "COPY apps/api/ ./" not in dockerfile
    # worker 以非 root 运行，源码必须对所有用户可读，不能依赖构建机的文件模式。
    assert "chmod -R a+rX /app/app /app/infra" in dockerfile
    assert dockerfile.index("chmod -R a+rX") < dockerfile.index("USER model-worker")
    assert "BLENDER_VERSION=4.5.12" in blender_dockerfile
    assert "BLENDER_SHA256=" in blender_dockerfile
    assert "/opt/blender" in blender_dockerfile
    assert "download.blender.org/release/Blender4.5/" in blender_dockerfile
    assert "BLENDER_SHA256=" in dockerfile


def test_api_image_excludes_local_artifacts_and_dependency_caches() -> None:
    dockerfile = API_DOCKERFILE.read_text(encoding="utf-8")
    dockerignore = DOCKERIGNORE.read_text(encoding="utf-8")

    assert "pip install --no-cache-dir uv" in dockerfile
    assert "uv sync --frozen --no-cache --no-dev" in dockerfile
    assert "ENV UV_NO_SYNC=1" in dockerfile
    for ignored_path in ("**/.venv", "**/node_modules", "apps/api/runs"):
        assert ignored_path in dockerignore


def test_api_image_excludes_test_and_lint_dependencies() -> None:
    pyproject = tomllib.loads(API_PYPROJECT.read_text(encoding="utf-8"))
    runtime_dependencies = pyproject["project"]["dependencies"]
    dev_dependencies = pyproject["dependency-groups"]["dev"]
    development_tools = ("pytest", "pytest-xdist", "ruff")

    for tool in development_tools:
        assert not any(dependency.startswith(tool) for dependency in runtime_dependencies)
        assert any(dependency.startswith(tool) for dependency in dev_dependencies)
