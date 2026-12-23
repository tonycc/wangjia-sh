from sqlalchemy import func, select
from sqlalchemy.orm import Session


def lock_phone(db_session: Session, phone_hash: str) -> None:
    """同一手机号的网站登录与小程序绑定依次执行，事务结束时自动释放。

    两边查找时都可能看不到对方未提交的改动，也不会触发唯一约束，只能先排队再查找。
    须在取得任何行锁之前调用。
    """
    if db_session.get_bind().dialect.name != "postgresql":
        return
    key = int.from_bytes(bytes.fromhex(phone_hash[:16]), signed=True)
    db_session.execute(select(func.pg_advisory_xact_lock(key)))
