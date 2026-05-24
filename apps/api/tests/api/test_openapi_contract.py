from app.main import app


def test_openapi_contains_core_mvp_paths() -> None:
    schema = app.openapi()

    expected_paths = {
        "/api/v1/auth/mock-wechat-login",
        "/api/v1/users/me/phone",
        "/api/v1/quotas/me/today",
        "/api/v1/floorplans/search",
        "/api/v1/floorplans/{plan_id}/snapshots",
        "/api/v1/style-templates",
        "/api/v1/render-jobs",
        "/api/v1/render-jobs/{job_id}",
        "/api/v1/render-jobs/{job_id}/leads",
        "/api/v1/admin/auth/login",
        "/api/v1/admin/auth/me",
        "/api/v1/admin/render-jobs",
        "/api/v1/admin/render-jobs/{job_id}",
        "/api/v1/admin/dashboard/summary",
        "/api/v1/admin/config/quota",
        "/api/v1/admin/config/rendering",
        "/api/v1/admin/config/feature-flags",
        "/api/v1/admin/users/{user_id}",
        "/api/v1/admin/leads",
        "/api/v1/admin/leads/{lead_id}",
        "/api/v1/admin/style-templates/{template_id}",
        "/api/v1/admin/render-scenes/{scene_id}/retry",
    }

    assert expected_paths.issubset(schema["paths"].keys())


def test_openapi_contains_core_response_schemas() -> None:
    schema = app.openapi()

    component_schemas = schema["components"]["schemas"]

    for schema_name in [
        "RenderJob",
        "RenderScene",
        "RenderAsset",
        "ConsultLead",
        "ConsultLeadDetail",
        "ConsultLeadFollowUp",
        "SubmitConsultLeadResponse",
        "UpdateConsultLeadRequest",
        "AdminLoginRequest",
        "AdminLoginResponse",
        "CurrentAdmin",
        "AdminUserDetail",
        "AdminDashboardSummary",
        "AdminDashboardApiHealth",
        "AdminQuotaConfig",
        "UpdateAdminQuotaConfigRequest",
        "AdminRenderingConfig",
        "UpdateAdminRenderingConfigRequest",
        "AdminFeatureFlagsConfig",
        "UpdateAdminFeatureFlagsConfigRequest",
    ]:
        assert schema_name in component_schemas


def test_core_routes_declare_response_models() -> None:
    schema = app.openapi()

    route_checks = [
        ("post", "/api/v1/render-jobs", "RenderJob"),
        ("get", "/api/v1/render-jobs/{job_id}", "RenderJob"),
        ("post", "/api/v1/render-jobs/{job_id}/leads", "SubmitConsultLeadResponse"),
        ("post", "/api/v1/admin/auth/login", "AdminLoginResponse"),
        ("get", "/api/v1/admin/auth/me", "CurrentAdmin"),
        ("get", "/api/v1/admin/render-jobs/{job_id}", "RenderJob"),
        ("get", "/api/v1/admin/dashboard/summary", "AdminDashboardSummary"),
        ("get", "/api/v1/admin/config/quota", "AdminQuotaConfig"),
        ("patch", "/api/v1/admin/config/quota", "AdminQuotaConfig"),
        ("get", "/api/v1/admin/config/rendering", "AdminRenderingConfig"),
        ("patch", "/api/v1/admin/config/rendering", "AdminRenderingConfig"),
        ("get", "/api/v1/admin/config/feature-flags", "AdminFeatureFlagsConfig"),
        ("patch", "/api/v1/admin/config/feature-flags", "AdminFeatureFlagsConfig"),
        ("get", "/api/v1/admin/users/{user_id}", "AdminUserDetail"),
        ("get", "/api/v1/admin/leads", "ConsultLead"),
        ("get", "/api/v1/admin/leads/{lead_id}", "ConsultLeadDetail"),
        ("patch", "/api/v1/admin/leads/{lead_id}", "ConsultLeadDetail"),
    ]

    for method, path, schema_name in route_checks:
        responses = schema["paths"][path][method]["responses"]
        success_response = responses.get("200") or responses.get("201")
        assert success_response is not None
        response_schema = success_response["content"]["application/json"]["schema"]
        assert schema_name in str(response_schema)


def test_openapi_exposes_admin_lead_detail_and_update_contract() -> None:
    schema = app.openapi()

    lead_detail_path = schema["paths"]["/api/v1/admin/leads/{lead_id}"]
    update_request = lead_detail_path["patch"]["requestBody"]["content"][
        "application/json"
    ]["schema"]
    component_schemas = schema["components"]["schemas"]

    assert update_request["$ref"] == "#/components/schemas/UpdateConsultLeadRequest"
    assert component_schemas["ConsultLeadDetail"]["properties"]["followups"]["items"][
        "$ref"
    ] == "#/components/schemas/ConsultLeadFollowUp"
    assert component_schemas["UpdateConsultLeadRequest"]["properties"]["status"]["anyOf"][0][
        "enum"
    ] == [
        "new",
        "contacted",
        "invalid",
        "closed",
    ]


def test_openapi_exposes_admin_user_detail_contract() -> None:
    schema = app.openapi()

    user_detail_path = schema["paths"]["/api/v1/admin/users/{user_id}"]
    success_response = user_detail_path["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    detail_schema = schema["components"]["schemas"]["AdminUserDetail"]

    assert success_response["$ref"] == "#/components/schemas/AdminUserDetail"
    assert detail_schema["properties"]["quota"]["$ref"] == "#/components/schemas/QuotaSummary"
    assert detail_schema["properties"]["recent_render_jobs"]["items"]["$ref"] == (
        "#/components/schemas/RenderJobListItem"
    )
    assert detail_schema["properties"]["recent_leads"]["items"]["$ref"] == (
        "#/components/schemas/ConsultLead"
    )


def test_openapi_exposes_admin_dashboard_summary_contract() -> None:
    schema = app.openapi()

    dashboard_path = schema["paths"]["/api/v1/admin/dashboard/summary"]
    success_response = dashboard_path["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    summary_schema = schema["components"]["schemas"]["AdminDashboardSummary"]

    assert success_response["$ref"] == "#/components/schemas/AdminDashboardSummary"
    assert summary_schema["properties"]["api_health"]["$ref"] == (
        "#/components/schemas/AdminDashboardApiHealth"
    )
    assert summary_schema["properties"]["recent_render_jobs"]["items"]["$ref"] == (
        "#/components/schemas/RenderJobListItem"
    )
    assert summary_schema["properties"]["recent_leads"]["items"]["$ref"] == (
        "#/components/schemas/ConsultLead"
    )


def test_openapi_exposes_style_code_enum() -> None:
    schema = app.openapi()

    style_code_schema = schema["components"]["schemas"]["StyleCode"]
    style_template_schema = schema["components"]["schemas"]["StyleTemplate"]

    assert style_code_schema["enum"] == [
        "modern_minimal",
        "warm_wood",
        "light_luxury",
    ]
    assert style_template_schema["properties"]["code"]["$ref"] == (
        "#/components/schemas/StyleCode"
    )


def test_openapi_exposes_admin_config_contracts() -> None:
    schema = app.openapi()

    component_schemas = schema["components"]["schemas"]
    rendering_schema = component_schemas["AdminRenderingConfig"]["properties"]
    update_rendering_schema = component_schemas["UpdateAdminRenderingConfigRequest"][
        "properties"
    ]
    feature_flags_schema = component_schemas["AdminFeatureFlagsConfig"]["properties"]

    assert schema["paths"]["/api/v1/admin/config/quota"]["patch"]["requestBody"]["content"][
        "application/json"
    ]["schema"]["$ref"] == "#/components/schemas/UpdateAdminQuotaConfigRequest"
    assert schema["paths"]["/api/v1/admin/config/rendering"]["patch"]["requestBody"][
        "content"
    ]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/UpdateAdminRenderingConfigRequest"
    )
    assert schema["paths"]["/api/v1/admin/config/feature-flags"]["patch"]["requestBody"][
        "content"
    ]["application/json"]["schema"]["$ref"] == (
        "#/components/schemas/UpdateAdminFeatureFlagsConfigRequest"
    )
    assert rendering_schema["render_job_queue_backend"]["enum"] == [
        "noop",
        "inline",
        "celery",
    ]
    assert rendering_schema["ai_renderer_mode"]["enum"] == ["mock", "openai"]
    assert update_rendering_schema["render_job_queue_backend"]["anyOf"][0]["enum"] == [
        "noop",
        "inline",
        "celery",
    ]
    assert sorted(feature_flags_schema.keys()) == [
        "consult_lead_enabled",
        "render_retry_enabled",
        "wechat_subscribe_message_enabled",
    ]
