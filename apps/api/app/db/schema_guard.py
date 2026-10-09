"""新服务启动前拒绝仍携带旧快照权限字段的数据库。"""

from sqlalchemy import inspect
from sqlalchemy.orm import Session

RETIRED_STRUCTURE_COLUMNS = frozenset(
    {
        "source_structure_snapshot_id",
        "created_by_user_id",
        "edit_revision",
        "edit_request_id",
        "edit_operations",
    }
)


def require_current_structure_schema(session: Session) -> None:
    inspector = inspect(session.connection())
    if not inspector.has_table("structure_snapshots"):
        return
    columns = {column["name"] for column in inspector.get_columns("structure_snapshots")}
    if columns & RETIRED_STRUCTURE_COLUMNS:
        raise RuntimeError("M3 数据库迁移尚未完成，拒绝启动以保护历史快照访问权限")
