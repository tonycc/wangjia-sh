from app.main import app


def test_openapi_contains_core_mvp_paths() -> None:
    schema = app.openapi()

    expected_paths = {
        "/api/v1/auth/wechat-login",
        "/api/v1/users/me/phone/wechat",
        "/api/v1/quotas/me/today",
        "/api/v1/floorplans/search",
        "/api/v1/floorplans/{plan_id}/snapshots",
        "/api/v1/style-templates",
        "/api/v1/users/me/render-jobs",
        "/api/v1/render-jobs/{job_id}",
        "/api/v1/leads",
        "/api/v1/supply/projects",
        "/api/v1/supply/projects/{project_id}/products",
        "/api/v1/supply/projects/{project_id}/products/batch",
    }

    assert expected_paths.issubset(schema["paths"].keys())
    assert "/api/v1/auth/mock-wechat-login" not in schema["paths"]


def test_openapi_contains_core_response_schemas() -> None:
    schema = app.openapi()

    component_schemas = schema["components"]["schemas"]

    for schema_name in [
        "RenderJob",
        "RenderScene",
        "RenderAsset",
        "ConsultLead",
        "ProjectResponse",
        "ProjectProductResponse",
        "ProductCatalogItemResponse",
    ]:
        assert schema_name in component_schemas


def test_core_routes_declare_response_models() -> None:
    schema = app.openapi()

    route_checks = [
        ("get", "/api/v1/render-jobs/{job_id}", "RenderJob"),
        ("post", "/api/v1/leads", "ConsultLead"),
    ]

    for method, path, schema_name in route_checks:
        responses = schema["paths"][path][method]["responses"]
        success_response = responses.get("200") or responses.get("201")
        assert success_response is not None
        response_schema = success_response["content"]["application/json"]["schema"]
        assert schema_name in str(response_schema)


def test_openapi_style_code_is_free_string() -> None:
    # 支持新增自定义风格：code 不再是固定枚举，而是自由字符串
    schema = app.openapi()

    assert "StyleCode" not in schema["components"]["schemas"]
    style_template_schema = schema["components"]["schemas"]["StyleTemplate"]
    assert style_template_schema["properties"]["code"]["type"] == "string"


def test_retired_editor_contract_is_absent_and_history_remains():
    schema = app.openapi()
    paths = schema["paths"]
    assert "post" not in paths.get("/api/v1/render-jobs", {})
    # 2026-10-12 取消云端同步：方案文档读写接口已删除，文档结构随方案出图请求携带。
    for path in (
        "/api/v1/users/me/plan-documents",
        "/api/v1/floorplans/{plan_id}/plan-document",
        "/api/v1/plan-documents/{instance_id}",
    ):
        assert path not in paths
    assert "PlanDocument" in schema["components"]["schemas"]
    assert "SavePlanDocument" not in schema["components"]["schemas"]
    for suffix in ("layout", "wall-edits", "wall-edit-capabilities", "render-bindings/prepare"):
        assert "/api/v1/structure-snapshots/{snapshot_id}/" + suffix not in paths
    assert not any("preview-artifact" in path for path in paths)
    for name in (
        "CreateRenderJobRequest",
        "RenderRoomNameOverride",
        "StructureLayoutResponse",
        "WallEditOperation",
        "LayoutSolverErrorDetail",
    ):
        assert name not in schema["components"]["schemas"]
    assert "/api/v1/plan-render-jobs" in paths
    assert "/api/v1/plan-web/render-jobs" in paths
    assert "/api/v1/render-jobs/{job_id}/scenes/{scene_id}/retry" not in paths
