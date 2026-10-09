"""可选 PostgreSQL 隔离 schema 验证；不修改现有业务表。"""
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import StructureSnapshot
from app.domains.floorplans.service import FloorPlanService, StructureResolutionError
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter


@pytest.fixture
def pg_engine():
    url = os.environ.get("TEST_PLAN_DOCUMENT_DATABASE_URL")
    if not url:
        pytest.skip("需提供隔离 PostgreSQL 测试连接")
    schema = "floorplan_test_" + uuid4().hex
    admin = create_engine(url)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        Base.metadata.create_all(engine)
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


class CountingAdapter(MockKujialeAdapter):
    def __init__(self):
        super().__init__()
        self.created = 0
        self.fetched = 0
        self.fail = False

    def create_design(self, plan_id):
        self.created += 1
        time.sleep(0.1)
        return super().create_design(plan_id)

    def get_structure_mesh(self, plan_id):
        self.fetched += 1
        if self.fail:
            raise RuntimeError("测试临时故障")
        return super().get_structure_mesh(plan_id)


def test_first_creation_serializes_supplier_calls_and_snapshot(pg_engine):
    adapter = CountingAdapter()
    barrier = threading.Barrier(2)

    def run():
        with Session(pg_engine) as db:
            barrier.wait(timeout=5)
            return FloorPlanService(db, adapter, KujialeCache(db)).create_snapshots(
                "kjl-sz-sunshine-a2",
            ).structure_snapshot.id

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(run), pool.submit(run)
        assert a.result(timeout=20) == b.result(timeout=20)
    assert adapter.created == adapter.fetched == 1
    with Session(pg_engine) as db:
        assert db.scalar(select(func.count()).select_from(StructureSnapshot)) == 1


def test_supplier_design_survives_failed_mesh_transaction(pg_engine):
    adapter = CountingAdapter()
    adapter.fail = True
    with Session(pg_engine) as db:
        with pytest.raises(StructureResolutionError):
            FloorPlanService(db, adapter, KujialeCache(db)).create_snapshots("kjl-sz-sunshine-a2")
        db.rollback()
    adapter.fail = False
    with Session(pg_engine) as db:
        FloorPlanService(db, adapter, KujialeCache(db)).create_snapshots("kjl-sz-sunshine-a2")
    assert adapter.created == 1 and adapter.fetched == 2


def test_parallel_search_cache_upsert_preserves_design_id(pg_engine):
    adapter = MockKujialeAdapter()
    plans = adapter.search_floorplans(city="深圳", community="阳光花园").items
    with Session(pg_engine) as db:
        KujialeCache(db).save_design_id(plans[0].plan_id, "existing-design")
        db.commit()
    barrier = threading.Barrier(2)
    def run():
        with Session(pg_engine) as db:
            barrier.wait(timeout=5)
            KujialeCache(db).save_floorplans(plans)
            db.commit()
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(run), pool.submit(run)
        a.result(timeout=20)
        b.result(timeout=20)
    with Session(pg_engine) as db:
        assert KujialeCache(db).get_design_id(plans[0].plan_id) == "existing-design"
