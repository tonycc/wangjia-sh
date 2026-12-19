"""增加窗帘全局语义类别；冻结种子，不改写旧迁移或自动回填租户资产。"""

import json
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "261219_curtain_category"
down_revision = "261214_plan_furniture_builtin"
branch_labels = None
depends_on = None

CODE = "curtain"
LABEL = "窗帘"
ALIASES = ["布帘", "纱帘", "落地窗帘", "drape"]
SORT_ORDER = 430


def upgrade():
    connection = op.get_bind()
    table = sa.Table("design_asset_semantic_categories", sa.MetaData(), autoload_with=connection)
    rows = list(connection.execute(sa.select(table)).mappings())
    reserved = {CODE, *ALIASES}
    conflicts = []
    exists = False
    for row in rows:
        if row["tenant_id"] == "*" and row["code"] == CODE:
            exists = True
            continue
        aliases = row["aliases_json"] or []
        if isinstance(aliases, str):
            aliases = json.loads(aliases)
        if reserved & {str(value).strip().lower() for value in [row["code"], *aliases]}:
            conflicts.append(f"{row['tenant_id']}:{row['code']}")
    if conflicts:
        raise RuntimeError("新增类别编码/别名冲突，未写入：" + ",".join(sorted(conflicts)))
    if exists:
        return
    now = datetime.now(UTC)
    connection.execute(
        table.insert().values(
            id=f"semantic-category-{CODE}",
            tenant_id="*",
            code=CODE,
            label=LABEL,
            layout_category=CODE,
            aliases_json=ALIASES,
            enabled=True,
            sort_order=SORT_ORDER,
            version=1,
            created_at=now,
            updated_at=now,
        )
    )


def downgrade():
    # 类别可能已被模型/冻结任务引用，不自动删除。回退需显式审核引用和恢复方案。
    pass
