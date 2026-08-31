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
        "/api/v1/render-jobs",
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
        ("post", "/api/v1/render-jobs", "RenderJob"),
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


def test_openapi_exposes_render_job_room_name_overrides_contract() -> None:
    schema = app.openapi()

    request_schema = schema["components"]["schemas"]["CreateRenderJobRequest"]
    override_schema = schema["components"]["schemas"]["RenderRoomNameOverride"]

    assert request_schema["properties"]["room_name_overrides"]["items"]["$ref"] == (
        "#/components/schemas/RenderRoomNameOverride"
    )
    assert override_schema["required"] == ["room_id", "name"]
    assert "structure_snapshot_id" in request_schema["properties"]
    paths = schema["paths"]
    assert "/api/v1/render-jobs/{job_id}/scenes/{scene_id}/retry" in paths
    assert "/api/v1/render-jobs/{job_id}/quota-reversal" in paths
    assert "/api/v1/structure-snapshots/{snapshot_id}" in paths


def test_openapi_exposes_wall_editing_contract() -> None:
    schema = app.openapi()
    paths = schema["paths"]
    components = schema["components"]["schemas"]

    capability_path = (
        "/api/v1/structure-snapshots/{snapshot_id}/wall-edit-capabilities"
    )
    edit_path = "/api/v1/structure-snapshots/{snapshot_id}/wall-edits"
    assert capability_path in paths
    assert edit_path in paths
    capability_parameters = paths[capability_path]["get"]["parameters"]
    edit_parameters = paths[edit_path]["post"]["parameters"]
    assert any(parameter["name"] == "Authorization" for parameter in capability_parameters)
    assert any(parameter["name"] == "Authorization" for parameter in edit_parameters)

    assert components["WallEditOperationType"]["enum"] == [
        "MOVE_WALL",
        "DELETE_WALL",
    ]
    assert "UNKNOWN_LOAD_BEARING" in components["WallEditBlockedReason"]["enum"]
    assert "ROOM_SELF_INTERSECTION" in components["WallEditErrorCode"]["enum"]
    assert "409" in paths[edit_path]["post"]["responses"]
    assert "422" in paths[edit_path]["post"]["responses"]


def test_openapi_exposes_layout_solver_error_contract_on_all_entrypoints() -> None:
    schema = app.openapi()
    components = schema["components"]["schemas"]
    detail = components["LayoutSolverErrorDetail"]

    assert set(detail["required"]) == {
        "code",
        "message",
        "retryable",
        "room_id",
    }

    routes = [
        ("get", "/api/v1/structure-snapshots/{snapshot_id}/layout"),
        ("put", "/api/v1/structure-snapshots/{snapshot_id}/layout"),
        (
            "post",
            "/api/v1/structure-snapshots/{snapshot_id}/render-bindings/prepare",
        ),
        ("post", "/api/v1/render-jobs"),
        (
            "put",
            "/api/v1/render-jobs/{job_id}/scenes/{scene_id}/preview-artifact",
        ),
        (
            "post",
            "/api/v1/structure-snapshots/{structure_snapshot_id}/preview-artifact",
        ),
    ]
    for method, path in routes:
        responses = schema["paths"][path][method]["responses"]
        assert "LayoutSolverErrorResponse" in str(responses["422"])
        assert "LayoutSolverErrorResponse" in str(responses["503"])


def test_openapi_exposes_layout_solver_identity_and_quality_diagnostics() -> None:
    schema = app.openapi()
    components = schema["components"]["schemas"]
    response = components["StructureLayoutResponse"]
    room = components["RoomLayoutView"]

    assert {
        "solver_type",
        "catalog_version",
        "ruleset_version",
    }.issubset(response["required"])
    assert {"actual_coverage", "target_coverage"}.issubset(room["required"])
    assert response["properties"]["failed_rooms"]["items"]["$ref"] == (
        "#/components/schemas/RoomLayoutFailureView"
    )
    assert room["properties"]["skipped_details"]["items"]["$ref"] == (
        "#/components/schemas/LayoutSkippedItemView"
    )
    layout_path = schema["paths"]["/api/v1/structure-snapshots/{snapshot_id}/layout"]
    allow_partial = next(
        parameter
        for parameter in layout_path["get"]["parameters"]
        if parameter["name"] == "allow_partial"
    )
    assert allow_partial["required"] is False
    assert allow_partial["schema"]["default"] is False
    assert all(
        parameter["name"] != "allow_partial"
        for parameter in layout_path["put"]["parameters"]
    )
