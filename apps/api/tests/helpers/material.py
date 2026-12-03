"""物料测试辅助：把草稿产品直接置为已审核上架，供只关心下游可见性的用例使用。

产品上架审批全链路由 ``tests/domains/material/test_material_approval_flow.py`` 覆盖。
"""

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.domains.material.models import MaterialProduct


def mark_products_listed(db: Session, *product_ids: str) -> None:
    """将指定产品（不传则为全部草稿产品）置为 approved + active。"""
    query = update(MaterialProduct)
    if product_ids:
        query = query.where(MaterialProduct.id.in_(product_ids))
    else:
        query = query.where(MaterialProduct.approval_status == "draft")
    db.execute(query.values(approval_status="approved", status="active"))
    db.flush()
