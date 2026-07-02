from app.core.readiness import check_readiness


class FakeResult:
    def scalar_one(self) -> int:
        return 1


class FakeSession:
    def __init__(self) -> None:
        self.sql: list[str] = []
        self.closed = False

    def execute(self, statement):
        self.sql.append(str(statement))
        return FakeResult()

    def close(self) -> None:
        self.closed = True


class FakeRedis:
    def __init__(self) -> None:
        self.ping_called = False

    def ping(self) -> bool:
        self.ping_called = True
        return True

    def close(self) -> None:
        pass


def test_check_readiness_checks_database_schema_and_redis() -> None:
    session = FakeSession()
    redis = FakeRedis()

    check_readiness(
        session_factory=lambda: session,
        redis_factory=lambda _url: redis,
        redis_url="redis://test/0",
    )

    assert any("identity_users" in sql for sql in session.sql)
    assert redis.ping_called is True
    assert session.closed is True
