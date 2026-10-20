#!/usr/bin/env python3
"""为缺少当前价格的存量产品初始化统一价格，默认只读预览。

在 apps/api 下执行，沿用当前 .env 的数据库配置：
    .venv/bin/python scripts/initialize_product_prices.py \
        --tenant-id system_default --amount 100.00
确认金额及预览后追加 --apply。也可明确使用 --all-tenants 覆盖所有租户。
已有当前价格的产品整体跳过；仅为未删除产品的 active、未删除、同租户 SKU
写入 CNY 价格，不新建 SKU、不改变产品状态。所有租户的写入及审计整体提交或回滚。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import SessionLocal  # noqa: E402
from app.domains.identity.audit_schemas import SubjectScope  # noqa: E402
from app.domains.identity.audit_service import IdentityAuditService  # noqa: E402
from app.domains.material.models import (  # noqa: E402
    MaterialPriceList,
    MaterialPriceListItem,
    MaterialProduct,
    MaterialSku,
)

MAX_AMOUNT = Decimal("9999999999.99")
_LOCK_ID = 75640190815137


def parse_amount(raw: str | Decimal) -> Decimal:
    """校验 Numeric(12, 2) 的非负金额，不静默四舍五入。"""
    try:
        amount = Decimal(raw)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("金额必须是有效数字") from exc
    if not amount.is_finite() or amount < 0 or amount > MAX_AMOUNT:
        raise ValueError("金额必须为有限非负数，且不超过 9999999999.99")
    if amount.as_tuple().exponent < -2:
        raise ValueError("金额最多保留两位小数")
    return amount.quantize(Decimal("0.01"))


def _lock_initialization(db: Session) -> None:
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        # 与本脚本其它写入实例互斥，锁随整个事务提交或回滚释放。
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_ID})
    elif dialect == "sqlite":
        # 测试数据库同样在读取候选项之前获取写锁，不改动任何产品。
        db.execute(text("UPDATE materials_products SET id = id WHERE 1 = 0"))
    else:
        raise ValueError("价格初始化仅支持 PostgreSQL 或 SQLite")


def initialize_product_prices(
    db: Session,
    *,
    amount: str | Decimal,
    tenant_id: str | None = None,
    all_tenants: bool = False,
    apply: bool = False,
    note: str | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """计算并可选写入初始价格；调用方负责整体提交或回滚事务。"""
    amount = parse_amount(amount)
    if bool(tenant_id) == all_tenants or (tenant_id is not None and not tenant_id.strip()):
        raise ValueError("必须且只能指定 tenant_id 或 all_tenants")
    today = today or date.today()
    if apply:
        _lock_initialization(db)

    products_query = select(MaterialProduct).where(MaterialProduct.deleted_at.is_(None))
    if tenant_id:
        products_query = products_query.where(MaterialProduct.tenant_id == tenant_id)
    products = db.scalars(products_query.order_by(MaterialProduct.tenant_id, MaterialProduct.id))
    by_tenant: dict[str, list[MaterialProduct]] = {}
    for product in products:
        by_tenant.setdefault(product.tenant_id, []).append(product)

    trace_id = str(uuid4())
    notes = (note or "").strip() or None
    report: dict[str, Any] = {
        "mode": "apply" if apply else "dry-run",
        "amount": f"{amount:.2f}",
        "currency": "CNY",
        "effective_from": today.isoformat(),
        "notes": notes,
        "tenants": [],
        "product_count": 0,
        "planned_product_count": 0,
        "planned_sku_count": 0,
        "skipped_priced_product_count": 0,
        "missing_active_sku_product_count": 0,
        "written_price_list_count": 0,
        "written_price_item_count": 0,
    }
    audit = IdentityAuditService(db)
    for current_tenant, tenant_products in by_tenant.items():
        product_ids = [product.id for product in tenant_products]
        skus = list(
            db.scalars(
                select(MaterialSku)
                .where(
                    MaterialSku.product_id.in_(product_ids),
                    MaterialSku.tenant_id == current_tenant,
                    MaterialSku.deleted_at.is_(None),
                    MaterialSku.status == "active",
                )
                .order_by(MaterialSku.id)
            )
        )
        active_product_ids = {sku.product_id for sku in skus}
        priced_product_ids = set(
            db.scalars(
                select(MaterialSku.product_id)
                .join(MaterialPriceListItem, MaterialPriceListItem.sku_id == MaterialSku.id)
                .join(
                    MaterialPriceList, MaterialPriceList.id == MaterialPriceListItem.price_list_id
                )
                .where(
                    MaterialSku.product_id.in_(product_ids),
                    MaterialSku.tenant_id == current_tenant,
                    MaterialSku.deleted_at.is_(None),
                    MaterialSku.status == "active",
                    MaterialPriceListItem.tenant_id == current_tenant,
                    MaterialPriceListItem.deleted_at.is_(None),
                    MaterialPriceList.tenant_id == current_tenant,
                    MaterialPriceList.deleted_at.is_(None),
                    MaterialPriceList.status == "published",
                    MaterialPriceList.effective_from <= today,
                    or_(
                        MaterialPriceList.effective_to.is_(None),
                        MaterialPriceList.effective_to >= today,
                    ),
                )
            )
        )
        planned_skus = [sku for sku in skus if sku.product_id not in priced_product_ids]
        tenant_report = {
            "tenant_id": current_tenant,
            "product_count": len(tenant_products),
            "planned_product_count": len(active_product_ids - priced_product_ids),
            "planned_sku_count": len(planned_skus),
            "skipped_priced_product_count": len(priced_product_ids),
            "missing_active_sku_product_count": len(set(product_ids) - active_product_ids),
            "missing_active_sku_product_ids": sorted(set(product_ids) - active_product_ids),
            "planned_product_ids": sorted(active_product_ids - priced_product_ids),
            "written_price_list_count": 0,
            "written_price_item_count": 0,
            "price_list_id": None,
        }
        if apply and planned_skus:
            price_list = MaterialPriceList(
                id=str(uuid4()),
                tenant_id=current_tenant,
                code=f"INIT-{uuid4().hex}",
                name=f"产品统一初始价 {today.isoformat()}",
                effective_from=today,
                status="published",
            )
            db.add(price_list)
            db.flush()
            audit_context = {
                "subject_scope": SubjectScope.TENANT,
                "identity_user_id": None,
                "tenant_id": current_tenant,
                "client_id": "initialize-product-prices",
                "client_type": "script",
                "result": "success",
                "trace_id": trace_id,
            }
            audit.record_event(
                **audit_context,
                action="price_list.create",
                target_type="material_price_list",
                target_id=price_list.id,
                payload_diff={"amount": f"{amount:.2f}", "currency": "CNY", "notes": notes},
            )
            for sku in planned_skus:
                item = MaterialPriceListItem(
                    id=str(uuid4()),
                    tenant_id=current_tenant,
                    price_list_id=price_list.id,
                    sku_id=sku.id,
                    unit_price=amount,
                    currency="CNY",
                    notes=notes,
                )
                db.add(item)
                audit.record_event(
                    **audit_context,
                    action="price_list_item.create",
                    target_type="material_price_list_item",
                    target_id=item.id,
                    payload_diff={
                        "sku_id": sku.id,
                        "unit_price": f"{amount:.2f}",
                        "currency": "CNY",
                        "notes": notes,
                    },
                )
            tenant_report["price_list_id"] = price_list.id
            tenant_report["written_price_list_count"] = 1
            tenant_report["written_price_item_count"] = len(planned_skus)
        report["tenants"].append(tenant_report)
        for key in report.keys() & tenant_report.keys():
            if key.endswith("_count"):
                report[key] += tenant_report[key]
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--tenant-id", help="需要初始化价格的租户 ID")
    scope.add_argument("--all-tenants", action="store_true", help="明确处理所有租户")
    parser.add_argument("--amount", required=True, help="统一初始单价，CNY，最多两位小数")
    parser.add_argument("--note", help="可选的价格备注，默认不填写")
    parser.add_argument("--apply", action="store_true", help="提交写入；默认仅预览")
    args = parser.parse_args(argv)
    try:
        amount = parse_amount(args.amount)
        with SessionLocal() as db:
            try:
                report = initialize_product_prices(
                    db,
                    amount=amount,
                    tenant_id=args.tenant_id,
                    all_tenants=args.all_tenants,
                    apply=args.apply,
                    note=args.note,
                )
                if args.apply:
                    db.commit()
                else:
                    db.rollback()
            except Exception:
                db.rollback()
                raise
    except ValueError as exc:
        print(f"初始化失败：{exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        # 数据库异常可能包含连接信息或 SQL 参数，不直接输出异常内容。
        print(f"初始化失败，事务已回滚（{type(exc).__name__}）", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
