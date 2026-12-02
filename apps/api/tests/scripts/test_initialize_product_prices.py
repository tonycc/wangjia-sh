from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.domains.identity.models import IdentityAuditEvent
from app.domains.material.models import (
    MaterialPriceList,
    MaterialPriceListItem,
    MaterialProduct,
    MaterialSku,
)
from scripts import initialize_product_prices as script

TODAY = date(2026, 10, 19)
DELETED_AT = datetime(2026, 10, 1, tzinfo=UTC)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _product(db, product_id="product-a", tenant_id="tenant-a", **kwargs):
    product = MaterialProduct(
        approval_status="approved",
        id=product_id,
        tenant_id=tenant_id,
        code=product_id,
        name=product_id,
        **kwargs,
    )
    db.add(product)
    db.flush()
    return product


def _sku(db, product, sku_id="sku-a", tenant_id=None, **kwargs):
    sku = MaterialSku(
        id=sku_id,
        tenant_id=tenant_id or product.tenant_id,
        product_id=product.id,
        code=sku_id,
        name=sku_id,
        unit="件",
        **kwargs,
    )
    db.add(sku)
    db.flush()
    return sku


def _price(
    db, sku, suffix="a", *, list_tenant=None, item_tenant=None, item_deleted_at=None, **kwargs
):
    fields = {"status": "published", "effective_from": TODAY}
    fields.update(kwargs)
    price_list = MaterialPriceList(
        id=f"list-{suffix}",
        tenant_id=list_tenant or sku.tenant_id,
        code=f"list-{suffix}",
        name="既有价格",
        **fields,
    )
    db.add(price_list)
    db.flush()
    item = MaterialPriceListItem(
        id=f"item-{suffix}",
        tenant_id=item_tenant or sku.tenant_id,
        price_list_id=price_list.id,
        sku_id=sku.id,
        unit_price=Decimal("12.34"),
        currency="CNY",
        deleted_at=item_deleted_at,
    )
    db.add(item)
    db.flush()
    return item


def _run(db, **kwargs):
    options = {"amount": "100.00", "tenant_id": "tenant-a", "today": TODAY}
    options.update(kwargs)
    return script.initialize_product_prices(db, **options)


def test_dry_run_reports_all_active_skus_without_writing(db):
    product = _product(db)
    _sku(db, product)
    _sku(db, product, "sku-b")
    db.commit()
    report = _run(db)
    assert report["mode"] == "dry-run"
    assert report["planned_product_count"] == 1
    assert report["planned_sku_count"] == 2
    assert report["written_price_item_count"] == 0
    assert not list(db.scalars(select(MaterialPriceList)))
    assert not list(db.scalars(select(MaterialPriceListItem)))
    assert not list(db.scalars(select(IdentityAuditEvent)))
    assert not db.new and not db.dirty


def test_apply_prices_all_skus_records_audit_and_is_idempotent(db):
    product = _product(db, status="discontinued")
    _sku(db, product)
    _sku(db, product, "sku-b")
    db.commit()
    report = _run(db, apply=True, note="  业务确认统一初始价  ")
    db.commit()
    assert report["written_price_list_count"] == 1
    assert report["written_price_item_count"] == 2
    price_list = db.scalars(select(MaterialPriceList)).one()
    assert price_list.status == "published"
    assert price_list.effective_from == TODAY
    items = list(db.scalars(select(MaterialPriceListItem)))
    assert {item.sku_id for item in items} == {"sku-a", "sku-b"}
    assert all(item.unit_price == Decimal("100.00") and item.currency == "CNY" for item in items)
    assert all(item.notes == "业务确认统一初始价" for item in items)
    events = list(db.scalars(select(IdentityAuditEvent)))
    assert len(events) == 3
    assert {row.target_id for row in events} == {price_list.id, *(item.id for item in items)}
    assert all(row.identity_user_id is None and row.client_type == "script" for row in events)
    assert all(row.tenant_id == "tenant-a" and row.payload_diff for row in events)
    assert len({row.trace_id for row in events}) == 1
    assert product.status == "discontinued"
    assert product.version == 1
    repeated = _run(db, apply=True, amount="999.99")
    db.commit()
    assert repeated["written_price_item_count"] == 0
    assert repeated["skipped_priced_product_count"] == 1
    assert len(list(db.scalars(select(MaterialPriceList)))) == 1
    assert len(list(db.scalars(select(IdentityAuditEvent)))) == 3


def test_current_price_skips_entire_product_without_changing_its_range(db):
    product = _product(db)
    first = _sku(db, product)
    _sku(db, product, "sku-b")
    existing = _price(db, first, effective_to=TODAY)
    db.commit()
    report = _run(db, apply=True)
    db.commit()
    assert report["skipped_priced_product_count"] == 1
    assert report["written_price_item_count"] == 0
    assert db.scalars(select(MaterialPriceListItem)).one().id == existing.id
    assert existing.unit_price == Decimal("12.34")


@pytest.mark.parametrize(
    "changes",
    [
        {"effective_from": TODAY + timedelta(days=1)},
        {"effective_from": TODAY - timedelta(days=2), "effective_to": TODAY - timedelta(days=1)},
        {"status": "draft"},
        {"deleted_at": DELETED_AT},
        {"item_deleted_at": DELETED_AT},
        {"list_tenant": "tenant-b"},
        {"item_tenant": "tenant-b"},
    ],
)
def test_non_current_or_cross_tenant_prices_do_not_block_initialization(db, changes):
    sku = _sku(db, _product(db))
    _price(db, sku, **changes)
    db.commit()
    report = _run(db, apply=True)
    db.commit()
    assert report["written_price_item_count"] == 1
    assert len(list(db.scalars(select(MaterialPriceListItem)))) == 2


def test_scope_soft_deletes_inactive_and_cross_tenant_skus(db):
    product = _product(db)
    _sku(db, product)
    _sku(db, product, "inactive", status="inactive")
    _sku(db, product, "deleted", deleted_at=DELETED_AT)
    _sku(db, product, "wrong-tenant", tenant_id="tenant-b")
    _sku(db, _product(db, "deleted-product", deleted_at=DELETED_AT), "deleted-product-sku")
    _sku(db, _product(db, "product-b", tenant_id="tenant-b"), "sku-other")
    no_sku = _product(db, "no-sku")
    _sku(db, no_sku, "no-active", status="inactive")
    _sku(db, no_sku, "no-owned", tenant_id="tenant-b")
    db.commit()
    report = _run(db, apply=True)
    db.commit()
    assert report["product_count"] == 2
    assert report["written_price_item_count"] == 1
    assert report["missing_active_sku_product_count"] == 1
    assert report["tenants"][0]["missing_active_sku_product_ids"] == ["no-sku"]
    assert db.scalars(select(MaterialPriceListItem)).one().sku_id == "sku-a"


def test_all_tenants_builds_separate_price_lists(db):
    for suffix in ("a", "b"):
        _sku(db, _product(db, f"product-{suffix}", f"tenant-{suffix}"), f"sku-{suffix}")
    db.commit()
    report = _run(db, apply=True, tenant_id=None, all_tenants=True)
    db.commit()
    assert report["written_price_list_count"] == 2
    items = list(db.scalars(select(MaterialPriceListItem)))
    for item in items:
        assert db.get(MaterialPriceList, item.price_list_id).tenant_id == item.tenant_id
        assert db.get(MaterialSku, item.sku_id).tenant_id == item.tenant_id


@pytest.mark.parametrize(
    "amount",
    ["abc", "NaN", "sNaN", "Infinity", "-Infinity", "-0.01", "10000000000", "0.001", "1.000"],
)
def test_invalid_amounts_rejected_before_writes(db, amount):
    with pytest.raises(ValueError):
        _run(db, amount=amount, apply=True)
    assert not db.in_transaction()


@pytest.mark.parametrize("amount", ["0", "0.01", "9999999999.99"])
def test_amount_boundaries(amount):
    assert script.parse_amount(amount) == Decimal(amount)


@pytest.mark.parametrize(
    "scope",
    [
        {"tenant_id": None},
        {"tenant_id": " "},
        {"tenant_id": "tenant-a", "all_tenants": True},
    ],
)
def test_scope_must_be_explicit_and_exclusive(db, scope):
    with pytest.raises(ValueError):
        _run(db, **scope)
    assert not db.in_transaction()


def test_cli_defaults_to_preview_and_apply_commits(db, monkeypatch, capsys):
    import json

    _sku(db, _product(db))
    db.commit()
    monkeypatch.setattr(script, "SessionLocal", lambda: Session(db.bind))
    args = ["--tenant-id", "tenant-a", "--amount", "100.00"]
    assert script.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "dry-run"
    assert report["notes"] is None
    assert not list(db.scalars(select(MaterialPriceListItem)))
    db.rollback()
    assert script.main([*args, "--apply"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["written_price_item_count"] == 1
    assert report["notes"] is None
    item = db.scalars(select(MaterialPriceListItem)).one()
    assert item.unit_price == Decimal("100.00")
    assert item.notes is None


def test_cli_rolls_back_prices_and_audit_for_all_tenants_on_failure(db, monkeypatch, capsys):
    for suffix in ("a", "b"):
        _sku(db, _product(db, f"product-{suffix}", f"tenant-{suffix}"), f"sku-{suffix}")
    db.commit()

    def failing_session():
        session = Session(db.bind)

        @event.listens_for(session, "after_flush")
        def fail_second_tenant(current, _context):
            if any(
                isinstance(row, MaterialPriceList) and row.tenant_id == "tenant-b"
                for row in current.new
            ):
                raise RuntimeError("模拟数据库错误含 secret-password")

        return session

    monkeypatch.setattr(script, "SessionLocal", failing_session)
    assert script.main(["--all-tenants", "--amount", "100.00", "--apply"]) == 2
    assert "secret-password" not in capsys.readouterr().err
    assert not list(db.scalars(select(MaterialPriceList)))
    assert not list(db.scalars(select(MaterialPriceListItem)))
    assert not list(db.scalars(select(IdentityAuditEvent)))
