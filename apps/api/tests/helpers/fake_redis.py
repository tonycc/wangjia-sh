import threading
import time


class FakeRedis:
    """验证码用到的 Redis 命令；每条命令原子执行，时间可推进。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._values: dict[str, tuple[bytes, float | None]] = {}
        self.offset = 0.0

    def _now(self) -> float:
        return time.time() + self.offset

    def _read(self, key: str) -> bytes | None:
        value = self._values.get(key)
        if value is None or (value[1] is not None and value[1] <= self._now()):
            self._values.pop(key, None)
            return None
        return value[0]

    def get(self, key: str) -> bytes | None:
        with self._lock:
            return self._read(key)

    def set(self, key: str, value, nx: bool = False, ex: int | None = None) -> bool | None:
        with self._lock:
            if nx and self._read(key) is not None:
                return None
            self._values[key] = (str(value).encode(), self._now() + ex if ex else None)
            return True

    def setex(self, key: str, ttl: int, value) -> bool | None:
        return self.set(key, value, ex=ttl)

    def exists(self, key: str) -> int:
        with self._lock:
            return int(self._read(key) is not None)

    def ttl(self, key: str) -> int:
        with self._lock:
            if self._read(key) is None:
                return -2
            expires_at = self._values[key][1]
            return -1 if expires_at is None else int(expires_at - self._now())

    def _add(self, key: str, amount: int) -> int:
        with self._lock:
            count = int(self._read(key) or 0) + amount
            expires_at = self._values.get(key, (b"", None))[1]
            self._values[key] = (str(count).encode(), expires_at)
            return count

    def incr(self, key: str) -> int:
        return self._add(key, 1)

    def decr(self, key: str) -> int:
        return self._add(key, -1)

    def delete(self, key: str) -> int:
        with self._lock:
            existed = self._read(key) is not None
            self._values.pop(key, None)
            return int(existed)
