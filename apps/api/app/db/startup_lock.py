"""多个 API 进程同时启动时，依次执行初始化写入。"""

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import Engine, text

STARTUP_SEED_LOCK_KEY = 2026122001


@contextmanager
def startup_seed_lock(engine: Engine) -> Generator[None, None, None]:
    """初始化过程中途会提交事务，因此用独立连接持有会话级锁，而不是事务级锁。"""
    if engine.dialect.name != "postgresql":
        yield
        return
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": STARTUP_SEED_LOCK_KEY})
        try:
            yield
        finally:
            connection.execute(
                text("SELECT pg_advisory_unlock(:key)"), {"key": STARTUP_SEED_LOCK_KEY}
            )
