from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
COMPOSE = ROOT / "infra/production/docker-compose.yml"
PRODUCTION_EXPAND = ROOT / "apps/api/scripts/run_production_expand.py"


def test_production_compose_requires_immutable_images_and_migration_gate() -> None:
    source = COMPOSE.read_text(encoding="utf-8")
    assert "${API_IMAGE:?" in source
    assert "${ADMIN_WEB_IMAGE:?" in source
    assert "${MODEL_DERIVATION_IMAGE:?" in source
    assert "entrypoint: []" in source
    # P1-a：预切换迁移使用固定、不可覆盖且 fail-closed 的生产 runner。
    assert "migration-expand:" in source
    assert '"scripts/run_production_expand.py"' in source
    runner = PRODUCTION_EXPAND.read_text(encoding="utf-8")
    assert 'TARGET_REVISION = "261228_quota_ledger_user_plan"' in runner
    assert "LEGACY_CONTRACT_COLUMN" in runner
    # 应用部署链路 depends_on 只能依赖 expand 服务
    assert "migration-expand:" in source
    assert "minio" not in source.lower()
    # api、plan-web-api、celery-*、model-derivation-worker 均等待 expand 迁移完成
    assert source.count("condition: service_completed_successfully") == 5
    for field in ("BUCKET", "ENDPOINT", "REGION", "SECRET_ID", "SECRET_KEY"):
        assert f"${{OBJECT_STORAGE_COS_{field}:?}}" in source
    assert "AI_INTERIOR_OBJECT_STORAGE_ADDRESSING_STYLE" in source
    assert 'AI_INTERIOR_OBJECT_STORAGE_PUBLIC_BASE_URL: ""' in source
    assert "http://127.0.0.1/admin/" in source
    assert ":latest" not in source
    assert "model-derivation-worker:" in source
    assert "--queues=model-derivation" in source
    assert "--concurrency=1" in source
    assert "mem_limit:" in source
    assert "pids_limit:" in source
    assert "no-new-privileges:true" in source
    assert "AI_INTERIOR_DESIGN_MODEL_STORAGE_ADDRESSING_STYLE" in source
    celery_worker = source.split("celery-worker:", 1)[1].split("celery-beat:", 1)[0]
    assert "<<: [*api-runtime-env, *design-model-storage-env]" in celery_worker


def test_migration_targets_are_fixed_and_not_overridable() -> None:
    """P1-a：三个迁移服务目标全部硬编码，无 env 插值（不可被 shell/env 覆盖）。"""
    source = COMPOSE.read_text(encoding="utf-8")
    # 不再存在可被覆盖的 ALEMBIC_UPGRADE_TARGET
    assert "ALEMBIC_UPGRADE_TARGET" not in source
    runner = PRODUCTION_EXPAND.read_text(encoding="utf-8")
    # expand runner 固定已审核目标、contract 固定删列 revision、head 供 restore
    assert 'TARGET_REVISION = "261228_quota_ledger_user_plan"' in runner
    assert "ALEMBIC_UPGRADE_TARGET" not in runner
    assert '"upgrade", "260823_drop_legacy_cover_fk"' in source
    assert '"upgrade", "head"' in source  # 仅 migration-head（restore 专用）
    # 删列 revision 只出现在 migration-contract 服务
    contract_section = source.split("migration-contract:")[1].split("migration-head:")[0]
    assert "260823_drop_legacy_cover_fk" in contract_section


def test_compose_yaml_is_valid_via_docker_compose_config() -> None:
    """P1-1：实际执行 docker compose config 校验 YAML，而非仅字符串搜索。"""
    import shutil
    import subprocess

    if shutil.which("docker") is None:
        import pytest

        pytest.skip("docker CLI not available")
    result = subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE), "config", "--no-interpolate", "--quiet"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, f"compose config failed: {result.stderr}"


def test_destructive_migrations_not_in_default_profile() -> None:
    """P1-2：migration-contract/head 移出默认 profile，无服务参数的 up 不会启动它们。"""
    import shutil
    import subprocess

    import yaml

    if shutil.which("docker") is None:
        import pytest

        pytest.skip("docker CLI not available")
    result = subprocess.run(
        ["docker", "compose", "-f", str(COMPOSE), "config", "--no-interpolate"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    config = yaml.safe_load(result.stdout)
    services = config.get("services", {})
    # 破坏性迁移服务必须带非默认 profile（不在默认启动集）；expand 无 profile（默认含）
    assert services["migration-contract"].get("profiles") == ["contract"]
    assert services["migration-head"].get("profiles") == ["restore"]
    assert not services["migration-expand"].get("profiles")  # 默认 profile 含 expand


def test_deploy_and_restore_use_distinct_migration_services() -> None:
    """P1-a：deploy 用 migration-expand，restore 用 migration-head，互不串用。"""
    deploy = (ROOT / "infra/production/scripts/deploy.sh").read_text(encoding="utf-8")
    restore = (ROOT / "infra/production/scripts/restore.sh").read_text(encoding="utf-8")
    assert "run --rm migration-expand" in deploy
    assert "--profile restore run --rm migration-head" in restore
    # deploy 不得触发 contract 或 head（避免切换前删列）
    assert "migration-contract" not in deploy
    assert "migration-head" not in deploy


def test_contract_migration_is_separate_post_drain_step() -> None:
    """P1-1/P1-b：删列 contract migration 独立、固定目标、含身份/排空/preflight 门禁。"""
    compose = COMPOSE.read_text(encoding="utf-8")
    # 应用部署路径不会直接调用删列服务；runner 必须在前进前检查旧列已删除。
    assert '"scripts/run_production_expand.py"' in compose
    runner = PRODUCTION_EXPAND.read_text(encoding="utf-8")
    assert 'TARGET_REVISION = "261228_quota_ledger_user_plan"' in runner
    assert "contract_gate_state" in runner
    assert "run-contract-migration.sh" in runner
    script = ROOT / "infra/production/scripts/run-contract-migration.sh"
    assert script.exists()
    body = script.read_text(encoding="utf-8")
    assert "260823_drop_legacy_cover_fk" in body
    assert "--profile contract run --rm migration-contract" in body  # 固定服务+显式 profile
    assert "ALEMBIC_UPGRADE_TARGET" not in body  # 不再可覆盖
    assert "drained" in body  # 排空确认门禁
    # P1-b：发布身份与运行镜像校验 + preflight 门禁
    assert "API_IMAGE" in body and "docker inspect" in body
    assert "contract_preflight.py" in body and "--require-clean" in body


def test_layout_solver_column_stays_on_non_destructive_expand_branch() -> None:
    """布局覆盖新增列可随应用部署，且最终仍汇合为单一 migration head。"""
    migrations = ROOT / "apps/api/app/db/migrations/versions"
    expand = (migrations / "260827_layout_solver_ver.py").read_text(encoding="utf-8")
    merge = (migrations / "260827_merge_layout_solver.py").read_text(encoding="utf-8")

    assert 'down_revision: str | None = "260825_prep_cleanup_idx"' in expand
    assert "260823_drop_legacy_cover_fk" not in expand
    assert '"260826_merge_cover_fk_prep_idx"' in merge
    assert '"260827_layout_solver_ver"' in merge


def test_contract_script_drain_confirmation_precedes_final_preflight() -> None:
    """P1-b：排空确认必须早于最终 preflight，且 preflight 紧邻 migration。"""
    body = (ROOT / "infra/production/scripts/run-contract-migration.sh").read_text(encoding="utf-8")
    drain_idx = body.index("Type 'drained' to confirm")
    preflight_idx = body.index("contract_preflight.py --require-clean")
    migration_idx = body.index("run --rm migration-contract")
    # 排空确认 < 最终 preflight < migration
    assert drain_idx < preflight_idx < migration_idx


def test_api_entrypoint_does_not_run_migrations() -> None:
    source = (ROOT / "apps/api/entrypoint.sh").read_text(encoding="utf-8")
    assert "alembic" not in source
    assert 'exec "$@"' in source


def test_production_images_and_release_config_exclude_retired_renderers() -> None:
    paths = [
        ROOT / "apps/api/Dockerfile",
        ROOT / "apps/admin-web/Dockerfile",
        ROOT / "apps/api/pyproject.toml",
    ]
    retired_tokens = (
        "liblib",
        "render_refiner_model_name",
        "control_image_bytes",
        "openai_images",
        "ai_enhanced",
        "blender",
        "bpy",
        "pyrender",
        "pbr_pipeline",
        "render_shadow",
        "shadow_pipeline",
    )

    for path in paths:
        source = path.read_text(encoding="utf-8").lower()
        for token in retired_tokens:
            assert token not in source, f"{path.relative_to(ROOT)} contains {token}"


def test_blender_is_isolated_to_offline_model_derivation_image() -> None:
    dockerfile = (ROOT / "infra/model-derivation/Dockerfile").read_text(encoding="utf-8")
    blender_dockerfile = (
        ROOT / "infra/model-derivation/Dockerfile.blender-runtime"
    ).read_text(encoding="utf-8")
    compose = COMPOSE.read_text(encoding="utf-8")

    assert "FROM debian:bookworm-slim AS blender-runtime" in dockerfile
    assert "BLENDER_VERSION=4.5.12" in dockerfile
    assert "BLENDER_VERSION=4.5.12" in blender_dockerfile
    assert "BLENDER_SHA256=" in dockerfile
    assert "BLENDER_SHA256=" in blender_dockerfile
    assert "COPY --from=blender-runtime /opt/blender /opt/blender" in dockerfile
    assert 'test "$TARGETARCH" = "amd64"' in dockerfile
    assert 'test "$TARGETARCH" = "amd64"' in blender_dockerfile
    assert "generate_smoke_fbx.py" in dockerfile
    assert "verify_smoke.py" in dockerfile
    assert "model-derivation-worker:" in compose
    assert "MODEL_DERIVATION_IMAGE" in compose


def test_nginx_proxies_admin_api_readiness_and_cached_storage() -> None:
    source = (ROOT / "infra/production/nginx/default.conf").read_text(encoding="utf-8")
    assert "location /admin/" in source
    assert "location /api/" in source
    assert "location /storage/" in source
    assert "proxy_cache storage_cache" in source
    assert "location /readyz" in source
    assert "127.0.0.1:9000" not in source


def test_plan_web_runs_separately_and_is_enabled_only_on_its_own_api() -> None:
    import yaml

    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    site_api = services["plan-web-api"]
    assert site_api["image"] == services["api"]["image"]
    for name in ("plan-web-api", "plan-web"):
        assert services[name]["profiles"] == ["plan-web"]
        assert all(port.startswith("127.0.0.1:") for port in services[name]["ports"])
    # 旧的 release 文件没有网站镜像，其他命令解析 Compose 时不能报错。
    assert services["plan-web"]["image"].startswith("${PLAN_WEB_IMAGE:-")

    enabled = "AI_INTERIOR_PLAN_WEB_ENABLED"
    assert [name for name, item in services.items() if enabled in item.get("environment", {})] == [
        "plan-web-api"
    ]
    environment = site_api["environment"]
    assert environment["AI_INTERIOR_PUBLIC_API_BASE_URL"] == "${PLAN_WEB_BASE_URL:-}"
    assert not any("ADMIN_LOCAL" in key for key in environment)


def test_plan_web_nginx_exposes_only_site_api_and_images() -> None:
    source = (ROOT / "infra/production/nginx/plan-web.conf").read_text(encoding="utf-8")
    assert "server_name plan.example.com;" in source
    assert "location /api/ {\n    return 404;" in source
    assert "location /api/v1/plan-web/ {" in source
    assert "location /storage/ {" in source
    assert "proxy_set_header X-Real-IP $remote_addr;" in source
    assert "client_max_body_size 2m;" in source
    assert "127.0.0.1:8000" not in source
