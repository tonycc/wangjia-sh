"""布局与免费预览的持久计算缓存；身份校验始终在调用方命中缓存之前执行。"""

from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from threading import RLock
from weakref import WeakValueDictionary

from pydantic import TypeAdapter, ValidationError
from pydantic_core import to_jsonable_python
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domains.scene_compiler.canonical import canonical_json_bytes
from app.domains.scene_compiler.model_aware_layout import ModelAwareLayoutResult
from app.domains.scene_compiler.models import PreviewComputationCache

_RESULT = TypeAdapter(ModelAwareLayoutResult)
_LOCKS: WeakValueDictionary[str, RLock] = WeakValueDictionary()
_LOCKS_GUARD = RLock()


@lru_cache(maxsize=1)
def computation_version() -> str:
    """部署代码改变即失效，避免仅靠人工升级规则常量遗漏安装/选模变更。"""
    root = Path(__file__).resolve().parents[1]
    digest = sha256(b"preview-computation-v1")
    for domain in ("rendering", "scene_compiler", "scenes", "floorplans", "design_assets"):
        for path in sorted((root / domain).rglob("*.py")):
            digest.update(str(path.relative_to(root)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def fingerprint(value) -> str:
    return sha256(canonical_json_bytes(to_jsonable_python(value))).hexdigest()


def layout_dependency_hash(
    *, snapshot, source, user_id, tenant_id, ready_assets, context, override,
) -> str:
    # 调用方传入与求解同次读取的覆盖事实（包括 None），禁止重新查询造成版本错配。
    return fingerprint({
        "version": computation_version(), "tenant": tenant_id, "user": user_id,
        "snapshot": snapshot.id, "edit_revision": snapshot.edit_revision,
        "source": source, "assets": ready_assets, "context": context,
        "override": None if override is None else {
            "structure_hash": override.structure_hash, "solver_version": override.solver_version,
            "revision": override.layout_revision, "items": override.overrides,
        },
    })


class ComputationEntry:
    def __init__(self, session: Session, key: str, tenant_id: str, user_id: str, kind: str):
        self.session, self.key = session, key
        self.tenant_id, self.user_id, self.kind = tenant_id, user_id, kind
        self.row = session.get(PreviewComputationCache, key)

    def read(self):
        if self.row is None:
            return None
        if (self.row.tenant_id, self.row.user_id, self.row.kind) != (
            self.tenant_id, self.user_id, self.kind,
        ):
            raise ValueError("计算缓存归属不匹配")
        return self.row.payload

    def write(self, payload):
        if self.row is None:
            self.row = PreviewComputationCache(
                id=self.key, tenant_id=self.tenant_id, user_id=self.user_id,
                kind=self.kind, payload=payload,
            )
            self.session.add(self.row)
        else:
            self.row.payload = payload
        # 交由所属事务统一落盘：冷预览随后还要写 SceneSpec/产物，提前 flush
        # 会让 SQLite 的另一业务连接被缓存写锁阻塞；失败时也应整体丢弃缓存。


@contextmanager
def computation_entry(session: Session, *, tenant_id: str, user_id: str | None,
                      kind: str, inputs, cache_session: Session | None = None):
    key = fingerprint({"version": computation_version(), "tenant": tenant_id,
                       "user": user_id, "kind": kind, "inputs": inputs})
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(key, RLock())
    def locked_entry(current):
        if current.bind.dialect.name == "postgresql":
            lock_id = int.from_bytes(bytes.fromhex(key[:16]), "big", signed=True)
            current.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_id})
        return ComputationEntry(current, key, tenant_id, user_id or "", kind)

    with lock:
        if cache_session is not None:
            # preview 内的房间求解共用缓存事务，避免锁内再等待第二条池连接。
            yield locked_entry(cache_session)
        else:
            # 独立事务绝不提交调用方尚未验证的布局覆盖/渲染业务事务。
            with Session(bind=session.get_bind(), expire_on_commit=False) as current:
                with current.begin():
                    yield locked_entry(current)


def cached_room_layout(session, *, tenant_id, user_id, snapshot_id, solve, room,
                       structure_hash, _cache_session=None, **kwargs):
    inputs = {"snapshot": snapshot_id, "room": room, "structure_hash": structure_hash,
              **{key: value for key, value in kwargs.items() if key != "deadline_monotonic"}}
    # None 与空数组都表示无固定家具，保证布局与 preview 的入口身份一致。
    inputs["fixed_items"] = inputs.get("fixed_items") or None
    with computation_entry(session, tenant_id=tenant_id, user_id=user_id,
                           kind="room-layout", inputs=inputs,
                           cache_session=_cache_session) as entry:
        payload = entry.read()
        if payload is not None:
            try:
                # 严格 dataclass 的 tuple 在 JSON 中合法表示为数组，必须按 JSON 口径还原。
                return _RESULT.validate_json(canonical_json_bytes(payload))
            except ValidationError:
                # 缓存损坏可重建，不能让一次坏缓存永久阻断预览或保存。
                pass
        result = solve(room, structure_hash, **kwargs)
        entry.write(_RESULT.dump_python(result, mode="json"))
        return result
