"""增加厨房吊柜和地毯；冻结种子，不改写旧迁移或自动回填租户资产。"""

import json
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from alembic import op

revision = "260909_wall_cabinet_rug"
down_revision = "260907_semcat_registry"
branch_labels = None
depends_on = None

FROZEN_ROWS = (("kitchen_wall_cabinet", "厨房吊柜", 410), ("rug", "地毯", 420))


def upgrade():
    connection = op.get_bind()
    table = sa.Table("design_asset_semantic_categories", sa.MetaData(), autoload_with=connection)
    rows = list(connection.execute(sa.select(table)).mappings())
    codes = {code for code, _, _ in FROZEN_ROWS}
    conflicts = []
    for row in rows:
        aliases = row["aliases_json"] or []
        if isinstance(aliases, str):
            aliases = json.loads(aliases)
        owned = {str(v).strip().lower() for v in [row["code"], *aliases]}
        hits = owned & codes
        own_global_code = {row["code"]} if row["tenant_id"] == "*" else set()
        if hits - own_global_code:
            conflicts.append(f"{row['tenant_id']}:{row['code']}")
    if conflicts:
        raise RuntimeError("新增类别编码/别名冲突，未写入：" + ",".join(sorted(conflicts)))
    now = datetime.now(UTC)
    for code, label, order in FROZEN_ROWS:
        if any(row["tenant_id"] == "*" and row["code"] == code for row in rows):
            continue
        connection.execute(
            table.insert().values(
                id=(
                    str(uuid5(NAMESPACE_URL, f"semantic-category-{code}"))
                    if len(f"semantic-category-{code}") > 36
                    else f"semantic-category-{code}"
                ),
                tenant_id="*",
                code=code,
                label=label,
                layout_category=code,
                aliases_json=[],
                enabled=True,
                sort_order=order,
                version=1,
                created_at=now,
                updated_at=now,
            )
        )


def downgrade():
    # 类别可能已被模型/冻结任务引用，不自动删除。回退需显式审核引用和恢复方案。
    pass
