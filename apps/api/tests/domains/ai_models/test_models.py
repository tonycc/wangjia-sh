from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import RenderJob
from app.domains.ai_models.models import AiModelConfig


def make_model(
    *, id: str, tenant_id: str, name: str, is_default: bool
) -> AiModelConfig:
    return AiModelConfig(
        id=id,
        tenant_id=tenant_id,
        name=name,
        provider_preset="wanxiang",
        protocol="ali_multimodal",
        endpoint_mode="base_url",
        endpoint="https://api.openai.com/v1",
        model_id="wan2.7-image-pro",
        api_key_ciphertext="encrypted",
        parameters_json={"image_size": "1024x1024", "render_mode": "edit"},
        is_default=is_default,
    )


def test_tenant_can_have_only_one_default_model() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(
            [
                make_model(
                    id="m1", tenant_id="t1", name="primary", is_default=True
                ),
                make_model(
                    id="m2", tenant_id="t1", name="backup", is_default=True
                ),
            ]
        )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
        else:
            raise AssertionError("expected unique default constraint")


def test_different_tenants_can_each_have_default_model() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all(
            [
                make_model(
                    id="m1", tenant_id="t1", name="primary", is_default=True
                ),
                make_model(
                    id="m2", tenant_id="t2", name="primary", is_default=True
                ),
            ]
        )
        db.commit()
        assert len(db.scalars(select(AiModelConfig)).all()) == 2


def test_render_job_records_tenant_id() -> None:
    assert RenderJob.__table__.columns["tenant_id"].nullable is False
