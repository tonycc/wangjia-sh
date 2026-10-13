"""结果页视角缩略图家具模型：按所选风格挑选（同出图绑定）、preview_lod2、派生器 v6 起的网格。"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.domains.design_assets.models import (
    DesignAsset,
    DesignAssetDerivationJob,
    DesignAssetStyleBinding,
)
from app.domains.rendering.schemas import PlanFurnitureModelItem, PlanFurnitureModelRequest
from app.domains.scenes.preview_models import (
    PREVIEW_URL_EXPIRES_SECONDS,
    preview_furniture_models,
)
from tests.domains.design_assets._ready_asset import seed_ready_asset

TENANT = "system_default"


class FakeStorage:
    def __init__(self, fail: set[str] | None = None) -> None:
        self.fail = fail or set()
        self.signed: list[tuple[str, int]] = []

    def signed_url(self, path: str, expires_seconds: int) -> str:
        if path in self.fail:
            raise RuntimeError("signing failed")
        self.signed.append((path, expires_seconds))
        return f"https://cdn.test/{path}?sig=1"


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()


def _seed(
    db: Session,
    asset_id: str,
    *,
    size: tuple[float, float, float] = (2400, 950, 850),
    category: str = "sofa",
    lod2: bool = True,
    converter: str | None = "fbx-obj-derivation-v7",
    style: str | None = None,
    rooms: list[str] | None = None,
) -> None:
    seed_ready_asset(
        db, tenant_id=TENANT, asset_id=asset_id, code=asset_id, semantic_category=category,
        width_mm=size[0], depth_mm=size[1], height_mm=size[2], with_optional=lod2,
        default_orientation_deg=90.0,
    )
    job = db.get(DesignAssetDerivationJob, f"job-{asset_id}")
    if converter is not None:
        job.result_manifest_json = {"toolchain": {"converter_version": converter}}
    if rooms is not None:
        db.get(DesignAsset, asset_id).applicable_room_type_codes_json = rooms
    if style is not None:
        db.add(DesignAssetStyleBinding(
            id=f"bind-{asset_id}", tenant_id=TENANT, design_asset_id=asset_id,
            style_template_id=style, priority=0,
        ))
    db.commit()


def _request(
    *items: tuple[str, str, tuple[float, float, float]],
    room: str | None = None,
    style: str = "style-1",
):
    return PlanFurnitureModelRequest(style_template_id=style, items=[
        PlanFurnitureModelItem(
            key=key, category_id=category, width_mm=size[0], depth_mm=size[1],
            height_mm=size[2], room_type=room,
        )
        for key, category, size in items
    ])


def _models(db: Session, request, storage: FakeStorage | None = None) -> dict:
    response = preview_furniture_models(
        db, storage or FakeStorage(), tenant_id=TENANT, request=request
    )
    assert response.url_expires_in_seconds == PREVIEW_URL_EXPIRES_SECONDS
    return {m.key: m for m in response.models}


def test_resolves_generic_preview_lod2_with_signed_url(db_session: Session) -> None:
    _seed(db_session, "sofa-generic")
    storage = FakeStorage()
    models = _models(db_session, _request(("s", "sofa", (2400, 950, 850))), storage)
    model = models["s"]
    assert model.status == "resolved"
    assert model.asset_id == "sofa-generic"
    assert model.content_hash == "a" * 64
    assert model.byte_size == 800_000
    assert model.default_orientation_deg == 90.0
    assert model.url == "https://cdn.test/assets/preview_lod2.glb?sig=1"
    assert storage.signed == [("assets/preview_lod2.glb", PREVIEW_URL_EXPIRES_SECONDS)]


def test_prefers_assets_bound_to_the_selected_style(db_session: Session) -> None:
    # 与出图绑定一致：所选风格的资产优先于尺寸更贴合的通用资产。
    _seed(db_session, "sofa-styled", size=(2200, 900, 800), style="style-1")
    _seed(db_session, "sofa-generic")
    request = _request(("s", "sofa", (2400, 950, 850)), style="style-1")
    assert _models(db_session, request)["s"].asset_id == "sofa-styled"
    # 其他风格看不到 style-1 的资产，退回通用资产。
    request = _request(("s", "sofa", (2400, 950, 850)), style="style-2")
    assert _models(db_session, request)["s"].asset_id == "sofa-generic"


def test_assets_bound_only_to_other_styles_are_never_used(db_session: Session) -> None:
    _seed(db_session, "sofa-styled", style="style-1")
    request = _request(("s", "sofa", (2400, 950, 850)), style="style-2")
    assert _models(db_session, request)["s"].status == "unavailable"


@pytest.mark.parametrize(
    ("lod2", "converter"),
    [(False, "fbx-obj-derivation-v7"), (True, "fbx-obj-derivation-v5"), (True, None)],
)
def test_requires_lod2_from_orientation_fixed_converter(
    db_session: Session, lod2: bool, converter: str | None
) -> None:
    _seed(db_session, "sofa-1", lod2=lod2, converter=converter)
    assert _models(db_session, _request(("s", "sofa", (2400, 950, 850))))["s"].status == (
        "unavailable"
    )


def test_reuses_render_selection_rules(db_session: Session) -> None:
    _seed(db_session, "sofa-far", size=(1900, 900, 800))
    _seed(db_session, "sofa-close", size=(2350, 940, 850))
    _seed(db_session, "armchair", size=(1075, 1420, 931))
    _seed(db_session, "cabinet", category="kitchen_cabinet")
    models = _models(db_session, _request(
        ("sofa", "sofa", (2400, 950, 850)),
        # 扶手椅拉成三人沙发：比例校验不放行
        ("narrow", "sofa", (1000, 1420, 900)),
        # 厨房台面件不绑定资产，与出图一致
        ("cabinet", "kitchen-cabinet", (2400, 950, 850)),
        ("rug", "rug", (2000, 1400, 10)),
        ("unknown", "not-a-category", (500, 500, 500)),
    ))
    assert models["sofa"].asset_id == "sofa-close"
    assert models["narrow"].asset_id == "armchair"
    assert [models[k].status for k in ("cabinet", "rug", "unknown")] == ["unavailable"] * 3


def test_prefers_assets_declared_for_the_room_type(db_session: Session) -> None:
    _seed(db_session, "sofa-close", size=(2400, 950, 850), rooms=["bedroom"])
    _seed(db_session, "sofa-living", size=(2300, 920, 830), rooms=["living"])
    request = _request(("s", "sofa", (2400, 950, 850)), room="living")
    assert _models(db_session, request)["s"].asset_id == "sofa-living"
    assert _models(db_session, _request(("s", "sofa", (2400, 950, 850))))["s"].asset_id == (
        "sofa-close"
    )


def test_borrows_fallback_category_and_keeps_order(db_session: Session) -> None:
    _seed(db_session, "coffee", size=(500, 500, 450), category="coffee_table")
    models = preview_furniture_models(
        db_session, FakeStorage(), tenant_id=TENANT,
        request=_request(("b", "sofa", (2400, 950, 850)), ("a", "side-table", (500, 500, 550))),
    ).models
    assert [m.key for m in models] == ["b", "a"]
    assert models[1].asset_id == "coffee"


def test_signing_failure_only_downgrades_that_item(db_session: Session) -> None:
    _seed(db_session, "sofa-1")
    storage = FakeStorage(fail={"assets/preview_lod2.glb"})
    models = _models(db_session, _request(("s", "sofa", (2400, 950, 850))), storage)
    assert models["s"].status == "unavailable"
    assert models["s"].url is None
