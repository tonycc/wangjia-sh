from app.main import app


def test_openapi_exposes_quantity_and_removes_legacy_quote_contract():
    schema = app.openapi()
    paths = schema["paths"]
    components = schema["components"]["schemas"]

    assert "/api/v1/su/quantities" in paths
    assert "/api/v1/supply/quantities" in paths
    assert "/api/v1/su/quotes" not in paths
    assert "/api/v1/supply/quotes" not in paths
    assert "/api/v1/supply/quantities/sync-records" in paths
    assert "/api/v1/supply/quantities/sync-records/{record_id}" in paths
    assert not any(name.startswith("Quote") for name in components)


def test_openapi_exposes_project_product_component_binding_and_optional_material_tags():
    schema = app.openapi()
    components = schema["components"]["schemas"]

    component = components["SuQuantityComponent"]
    assert "project_product_id" in component["properties"]
    assert "project_product_id" not in component["required"]
    assert "quantity_tag" in component["properties"]
    assert "quantity_tag" not in component["required"]

    face = components["SuQuantityFace"]
    part = components["SuQuantityPart"]
    assert "material_tag" not in face["required"]
    assert "material_tag" not in part["required"]


def test_openapi_exposes_optional_plugin_model_metadata():
    schema = app.openapi()["components"]["schemas"]

    payload = schema["SuQuantityPayload"]
    assert "model_version_no" in payload["properties"]
    assert "update_content" in payload["properties"]
    assert "model_version_no" not in payload["required"]
    assert "update_content" not in payload["required"]
    for field in (
        "su_plugin_version",
        "design_id",
        "design_name",
        "file_size_kb",
        "checksum",
        "extras",
    ):
        assert field in payload["properties"]
        assert field not in payload["required"]

    sync_record = schema["QuantitySyncRecordResponse"]
    assert "model_version_no" in sync_record["properties"]
    assert "update_content" in sync_record["properties"]

    component = schema["SuQuantityComponent"]
    for field in ("parent_code", "strategy", "confidence"):
        assert field in component["properties"]
        assert field not in component["required"]

    ingest_resp = schema["SuQuantityIngestResponse"]
    assert {"sheet_id", "model_version_id", "deduplicated"} <= set(ingest_resp["properties"])

    paths = app.openapi()["paths"]
    assert "/api/v1/su/projects" in paths
    assert "/api/v1/su/projects/{project_id}" in paths
    assert "/api/v1/su/projects/{project_id}/products" in paths

    project_product = schema["ProjectProductResponse"]
    for field in ("category_id", "category_parent_id", "category_parent_name"):
        assert field in project_product["properties"]
