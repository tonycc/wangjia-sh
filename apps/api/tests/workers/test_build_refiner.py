"""OPT4-5 T1:worker 精修模型构造(build_refiner)——按 name 取模型 + 降级。"""

import types

from app.domains.ai_models.errors import AiModelNotFoundError
from app.workers import tasks


def test_build_refiner_empty_name_is_single_model() -> None:
    # 空/空白 name = 不启用双模型(单模型现状)
    assert tasks.build_refiner(object(), "t", "") == (None, None)
    assert tasks.build_refiner(object(), "t", "   ") == (None, None)


def test_build_refiner_missing_model_degrades(monkeypatch) -> None:
    class FakeService:
        def __init__(self, db) -> None:
            pass

        def get_entity_by_name(self, *, tenant_id, name):
            raise AiModelNotFoundError(name)

    monkeypatch.setattr(tasks, "AiModelService", FakeService)
    # 配了名字但模型不存在 → 降级单模型,不抛(精修是增强)
    assert tasks.build_refiner(object(), "t", "wan2.7") == (None, None)


def test_build_refiner_build_failure_degrades(monkeypatch) -> None:
    ent = types.SimpleNamespace(protocol="ali_multimodal", model_id="wan", parameters_json={})

    class FakeService:
        def __init__(self, db) -> None:
            pass

        def get_entity_by_name(self, *, tenant_id, name):
            return ent

    def boom(entity):
        raise RuntimeError("bad key")

    monkeypatch.setattr(tasks, "AiModelService", FakeService)
    monkeypatch.setattr(tasks, "build_ai_renderer_from_model", boom)
    assert tasks.build_refiner(object(), "t", "wan") == (None, None)


def test_build_refiner_success_returns_renderer_and_snapshot(monkeypatch) -> None:
    ent = types.SimpleNamespace(
        id="model-refiner-1",
        protocol="ali_multimodal", model_id="wan2.7-image-pro",
        parameters_json={"unit_price": {"per_image": 0.1}, "image_size": "2K"},
    )

    class FakeService:
        def __init__(self, db) -> None:
            pass

        def get_entity_by_name(self, *, tenant_id, name):
            assert name == "wan2.7"  # trim 后精确匹配
            return ent

    monkeypatch.setattr(tasks, "AiModelService", FakeService)
    monkeypatch.setattr(tasks, "build_ai_renderer_from_model", lambda e: "RENDERER")
    monkeypatch.setattr(
        tasks,
        "guard_ai_renderer",
        lambda renderer, **kwargs: renderer,
    )

    renderer, snapshot = tasks.build_refiner(object(), "t", "  wan2.7  ")
    assert renderer == "RENDERER"
    assert snapshot["protocol"] == "ali_multimodal"
    assert snapshot["model"] == "wan2.7-image-pro"
    assert snapshot["unit_price"] == {"per_image": 0.1}  # 快照留痕成本
