"""持久缓存的身份隔离、失败原子性与 PostgreSQL 多进程去重。"""

import multiprocessing
import os
import time
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.db.base import Base
from app.domains.rendering.control_maps import Point2D, RoomGeometry
from app.domains.rendering.furniture_layout import FurnitureItem, FurnitureLayout
from app.domains.scene_compiler.layout_cache import cached_room_layout, computation_entry
from app.domains.scene_compiler.model_aware_layout import ModelAwareLayoutResult


def test_persistent_layout_cache_isolated_and_preserves_exact_geometry():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    room = RoomGeometry("room", "客厅", "living", None, [Point2D(0, 0)])
    calls = []

    def solve(room, structure_hash, **kwargs):
        calls.append(1)
        return ModelAwareLayoutResult(
            layout=FurnitureLayout(room.id, [FurnitureItem(
                "slot", "柜", "storage", 111.123456789, 222.987654321,
                300, 400, 500, 12.123456789, base_elevation_mm=800,
            )], structure_hash, 0, 0), bindings_by_slot={},
        )

    args = dict(tenant_id="t1", user_id="u1", snapshot_id="s1", room=room,
                structure_hash="h1", solve=solve, fixed_items=None, ready_assets=[])
    with Session(engine) as session:
        first = cached_room_layout(session, **args)
    with Session(engine) as session:
        assert cached_room_layout(session, **args) == first
        assert len(calls) == 1
        for changes in ({"user_id": "u2"}, {"tenant_id": "t2"}, {"snapshot_id": "s2"},
                        {"structure_hash": "h2"}, {"ready_assets": [{"version": 2}]}):
            cached_room_layout(session, **(args | changes))
        assert len(calls) == 6


def test_failed_computation_does_not_persist():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    args = dict(tenant_id="t", user_id="u", kind="test", inputs={"id": 1})
    with Session(engine) as session:
        with pytest.raises(RuntimeError):
            with computation_entry(session, **args) as entry:
                entry.write({"incomplete": True})
                raise RuntimeError("编译失败")
        with computation_entry(session, **args) as entry:
            assert entry.read() is None


def _pg_cache_worker(url, barrier, result_queue, key):
    engine = create_engine(url)
    try:
        barrier.wait(timeout=15)
        with Session(engine) as session:
            with computation_entry(session, tenant_id="test", user_id="user",
                                   kind="concurrency", inputs={"run": key}) as entry:
                result = entry.read()
                if result is None:
                    # 计数写入同一受锁事务；其余 worker 必须等待后读到该结果。
                    time.sleep(0.15)
                    entry.session.execute(text(
                        "INSERT INTO preview_cache_probe (run_id) VALUES (:run)"
                    ), {"run": key})
                    result = {"completed": True}
                    entry.write(result)
                result_queue.put(result)
    finally:
        engine.dispose()


def test_postgresql_four_workers_compute_once():
    url = os.getenv("WANGJIA_CACHE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("设置独立 PostgreSQL 演练数据库后执行")
    engine = create_engine(url)
    assert engine.url.host in {"127.0.0.1", "localhost"}
    assert engine.url.database == "preview_cache_test"
    key = str(uuid4())
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE IF NOT EXISTS preview_cache_probe (run_id text)"))
    ctx = multiprocessing.get_context("spawn")
    barrier, queue = ctx.Barrier(4), ctx.Queue()
    workers = [ctx.Process(target=_pg_cache_worker, args=(url, barrier, queue, key))
               for _ in range(4)]
    try:
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=30)
            assert worker.exitcode == 0
        assert [queue.get(timeout=3) for _ in workers] == [{"completed": True}] * 4
        with engine.connect() as connection:
            assert connection.scalar(text(
                "SELECT count(*) FROM preview_cache_probe WHERE run_id = :run"
            ), {"run": key}) == 1
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM preview_cache_probe WHERE run_id = :run"),
                               {"run": key})
        engine.dispose()


def test_cache_in_business_transaction_rolls_back_with_override():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    args = dict(tenant_id="t", user_id="u", kind="room-layout", inputs={"revision": 2})
    with Session(engine) as session:
        with computation_entry(session, **args, cache_session=session) as entry:
            entry.write({"saved_layout": True})
        session.rollback()
    with Session(engine) as session:
        with computation_entry(session, **args) as entry:
            assert entry.read() is None
