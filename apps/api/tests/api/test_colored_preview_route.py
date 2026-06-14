from fastapi.testclient import TestClient

from app.main import app


def test_colored_preview_route_returns_payload(monkeypatch) -> None:
    from app.domains.floorplans import router as fp_router

    def _fake_generate(  # noqa: ANN001
        self, plan_id, style_name, style_prompt_config, room_name_overrides=None
    ):
        return {
            "image_url": "http://assets.test/floorplans/p1/colored-preview.png",
            "canvas": {"width": 1280, "height": 1280},
            "overlay": {
                "rooms": [
                    {"id": "843", "name": "客厅", "area_text": "20.0㎡", "cx": 100, "cy": 200}
                ],
                "compass": {"cx": 10, "cy": 20},
            },
        }

    monkeypatch.setattr(fp_router.ColoredPreviewService, "generate", _fake_generate)
    client = TestClient(app)
    resp = client.post(
        "/api/v1/floorplans/p1/colored-preview",
        json={
            "style_template_id": "missing-id",
            "room_name_overrides": [{"room_id": "843", "name": "次卧"}],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["image_url"].endswith("colored-preview.png")
    assert body["canvas"]["width"] == 1280
    assert body["overlay"]["rooms"][0]["name"] == "客厅"
