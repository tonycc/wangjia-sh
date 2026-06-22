from app.main import app


def test_openapi_exposes_quantity_and_removes_legacy_quote_contract():
    schema = app.openapi()
    paths = schema["paths"]
    components = schema["components"]["schemas"]

    assert "/api/v1/su/quantities" in paths
    assert "/api/v1/supply/quantities" in paths
    assert "/api/v1/su/quotes" not in paths
    assert "/api/v1/supply/quotes" not in paths
    assert not any(name.startswith("Quote") for name in components)
