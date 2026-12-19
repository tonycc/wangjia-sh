"""增加墙面装饰全局语义类别；冻结种子，不改写旧迁移或自动回填租户资产。"""

import json
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "261219_wall_decor_categories"
down_revision = "261219_curtain_category"
branch_labels = None
depends_on = None

# (code, label, aliases, sort_order)；壁灯 wall_lamp 已由 260907 写入。
SEED_ROWS = (
    ("wall_art", "装饰画", ["挂画", "墙画"], 440),
    ("wall_mirror", "挂镜", ["壁镜", "墙镜"], 450),
    ("wall_tv", "壁挂电视", ["挂墙电视"], 460),
    ("wall_shelf", "壁挂置物架", ["墙面置物架"], 470),
)


def upgrade():
    connection = op.get_bind()
    table = sa.Table("design_asset_semantic_categories", sa.MetaData(), autoload_with=connection)
    rows = list(connection.execute(sa.select(table)).mappings())
    codes = {code for code, *_ in SEED_ROWS}
    reserved = codes | {alias for _, _, aliases, _ in SEED_ROWS for alias in aliases}
    conflicts = []
    existing = set()
    for row in rows:
        if row["tenant_id"] == "*" and row["code"] in codes:
            existing.add(row["code"])
            continue
        aliases = row["aliases_json"] or []
        if isinstance(aliases, str):
            aliases = json.loads(aliases)
        if reserved & {str(value).strip().lower() for value in [row["code"], *aliases]}:
            conflicts.append(f"{row['tenant_id']}:{row['code']}")
    if conflicts:
        raise RuntimeError("新增类别编码/别名冲突，未写入：" + ",".join(sorted(conflicts)))
    now = datetime.now(UTC)
    for code, label, aliases, sort_order in SEED_ROWS:
        if code in existing:
            continue
        connection.execute(
            table.insert().values(
                id=f"semantic-category-{code}",
                tenant_id="*",
                code=code,
                label=label,
                layout_category=code,
                aliases_json=aliases,
                enabled=True,
                sort_order=sort_order,
                version=1,
                created_at=now,
                updated_at=now,
            )
        )


def downgrade():
    # 类别可能已被模型/冻结任务引用，不自动删除。回退需显式审核引用和恢复方案。
    pass
