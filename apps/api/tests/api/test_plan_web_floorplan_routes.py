from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import httpx
import pytest
from botocore.exceptions import ClientError
from sqlalchemy import delete, func, select

from app.core.runtime_config import invalidate_cache
from app.core.tenancy import PlanWebTenantResolutionError, resolve_plan_web_tenant_context
from app.db.models import AdminConfig, KujialeCommunity, StructureSnapshot
from app.domains.floorplans.schemas import CreateSnapshotRequest
from app.domains.floorplans.service import FloorPlanService
from app.domains.identity.models import Tenant
from app.domains.ops_plan_layouts.schemas import PlanLayoutSeed
from app.domains.ops_plan_layouts.service import write_for_snapshot
from app.domains.plan_web import counters, floorplan_router, floorplans
from app.integrations.kujiale.cache import KujialeCache
from app.integrations.kujiale.mock import MockKujialeAdapter
from tests.helpers.plan_web import OTHER_PHONE, BrokenRedis, login

BASE = "/api/v1/plan-web"
PLAN = "kjl-sz-sunshine-a2"
OTHER_PLAN = "kjl-sz-sunshine-b1"


class NoSummaryAdapter(MockKujialeAdapter):
    def get_floorplan(self, plan_id):
        raise KeyError(plan_id)


class Adapter(MockKujialeAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []
        self.error: Exception | None = None
        self.gate: Event | None = None
        self.entered = Event()

    def _record(self, name: str) -> None:
        self.calls.append(name)
        self.entered.set()
        if self.gate is not None:
            assert self.gate.wait(10)
        if self.error is not None:
            raise self.error

    def list_areas(self):
        self._record("areas")
        return super().list_areas()

    def search_communities(self, area_id, keyword):
        self._record("communities")
        return super().search_communities(area_id, keyword)

    def search_floorplans(self, **kwargs):
        self._record("floorplans")
        return super().search_floorplans(**kwargs)

    def create_design(self, plan_id):
        self._record("design")
        return super().create_design(plan_id)

    def get_structure_mesh(self, plan_id):
        self._record("structure")
        return super().get_structure_mesh(plan_id)


@pytest.fixture
def env(plan_web_env, monkeypatch):
    plan_web_env.adapter = Adapter()
    monkeypatch.setattr(
        floorplan_router, "build_kujiale_adapter", lambda _config: plan_web_env.adapter
    )
    return plan_web_env


def search(client, **params):
    return client.get(
        f"{BASE}/floorplans/search", params={"area_id": 440300, "keyword": "阳光", **params}
    )


def open_plan(client, plan_id: str = PLAN, **body):
    return client.post(f"{BASE}/floorplans/{plan_id}/snapshots", json=body or None)


def code(response) -> tuple[int, str]:
    return response.status_code, response.json()["detail"]["code"]


def limits(env, **values) -> None:
    env.settings = env.settings.model_copy(
        update={f"plan_web_{name}": value for name, value in values.items()}
    )


def test_every_endpoint_requires_login_and_the_switch(env) -> None:
    client = login(env)
    paths = [
        ("GET", "/floorplans/areas"),
        ("GET", "/floorplans/communities/search?area_id=1&keyword=阳光"),
        ("GET", "/floorplans/search?area_id=1&keyword=阳光"),
        ("POST", f"/floorplans/{PLAN}/snapshots"),
        ("GET", f"/layout-seeds/{uuid4()}"),
        ("GET", "/furniture-catalog"),
        ("GET", "/plans"),
        ("GET", f"/plans/{uuid4()}"),
        ("DELETE", f"/plans/{uuid4()}"),
    ]
    for method, path in paths:
        assert env.client().request(method, BASE + path).status_code == 401, path
    assert env.adapter.calls == []
    limits(env, enabled=False)
    for method, path in paths:
        response = client.request(method, BASE + path)
        assert (response.status_code, response.json()["detail"]) == (404, "Not Found"), path


def test_search_results_are_cached_for_ten_minutes(env) -> None:
    client = login(env)
    first = search(client)
    assert first.status_code == 200 and first.json()["items"]
    assert search(login(env, OTHER_PHONE)).json() == first.json()
    assert env.adapter.calls == ["floorplans"]
    search(client, start=20)
    assert env.adapter.calls == ["floorplans"] * 2
    env.redis.offset += 601
    search(client)
    assert env.adapter.calls == ["floorplans"] * 3

    for _ in range(2):
        assert client.get(f"{BASE}/floorplans/areas").json()["provinces"]
    assert env.adapter.calls.count("areas") == 1
    for _ in range(2):
        response = client.get(
            f"{BASE}/floorplans/communities/search", params={"area_id": 440300, "keyword": "阳光"}
        )
        assert response.status_code == 200 and response.json()
    assert env.adapter.calls.count("communities") == 1


def test_search_validation_and_provider_errors(env) -> None:
    client = login(env)
    assert code(client.get(f"{BASE}/floorplans/search", params={"area_id": 1})) == (
        422, "SEARCH_INVALID",
    )
    assert client.get(f"{BASE}/floorplans/search", params={"keyword": "阳光"}).status_code == 422
    env.adapter.error = httpx.ReadTimeout("slow")
    assert code(search(client)) == (503, "FLOORPLAN_UNAVAILABLE")
    env.adapter.error = None
    assert search(client).status_code == 200


def test_search_limits(env) -> None:
    client = login(env)
    limits(env, search_user_minute_limit=3, search_site_minute_limit=2)
    # 命中缓存的搜索计入每人次数，不计入全站
    for _ in range(3):
        assert search(client).status_code == 200
    limited = search(client)
    assert code(limited) == (429, "SEARCH_LIMITED")
    assert 0 < int(limited.headers["Retry-After"]) <= 60
    other = login(env, OTHER_PHONE)
    assert search(other, start=20).status_code == 200
    assert code(search(other, start=40)) == (429, "SEARCH_LIMITED")
    assert search(other).status_code == 200


def test_import_uses_only_searched_metadata_and_hides_raw_url(env) -> None:
    client = login(env)
    assert code(open_plan(client, name="伪造", city="伪造", area_square_meters=1)) == (
        404, "FLOORPLAN_NOT_FOUND",
    )
    assert env.adapter.calls == []
    search(client)
    response = open_plan(client, name="伪造", community_name="伪造", area_square_meters=1)
    assert response.status_code == 200, response.text
    assert "raw_snapshot_url" not in response.text and "伪造" not in response.text
    body = response.json()
    assert body["floor_plan"]["source_plan_id"] == PLAN
    assert body["structure_snapshot"]["rooms"] and body["structure_snapshot"]["walls"]
    with env.db() as db:
        assert db.scalar(select(StructureSnapshot)).raw_snapshot_url


def test_imported_floorplans_skip_limits_slots_and_provider(env, monkeypatch) -> None:
    client = login(env)
    search(client)
    first = open_plan(client).json()
    env.adapter.calls.clear()
    limits(env, import_user_daily_limit=1, import_site_daily_limit=1)
    monkeypatch.setattr(floorplans, "_provider_slots", floorplans.BoundedSemaphore(1))
    with floorplans.provider_slot():
        monkeypatch.setattr(counters, "_redis_client", BrokenRedis())
        assert open_plan(client).json() == first
        # Redis 不可用时不能搜索，也不能导入新户型
        assert search(client).status_code == 503
    assert code(open_plan(client, OTHER_PLAN)) == (503, "SERVICE_UNAVAILABLE")
    assert env.adapter.calls == []


def test_import_limits_count_only_created_designs(env, caplog) -> None:
    client = login(env)
    search(client)
    limits(env, import_user_daily_limit=1)
    # 酷家乐方案没有建成，不占次数
    env.adapter.error = httpx.ConnectError("down")
    for _ in range(3):
        assert code(open_plan(client)) == (422, "FLOORPLAN_UNAVAILABLE")
    env.adapter.error = None
    assert open_plan(client).status_code == 200
    limited = open_plan(client, OTHER_PLAN)
    assert code(limited) == (429, "IMPORT_LIMITED")
    assert "明天" in limited.json()["detail"]["message"]
    assert open_plan(client).status_code == 200

    limits(env, import_site_daily_limit=1)
    assert code(open_plan(login(env, OTHER_PHONE), OTHER_PLAN)) == (429, "IMPORT_LIMITED")
    assert "import.site_daily_limit_reached" in caplog.text


def test_import_counts_once_per_created_design(env, monkeypatch) -> None:
    client = login(env)
    search(client)
    # 建成酷家乐方案后对象存储故障：提示稍后重试
    client_type = type(floorplan_router.build_storage(env.settings).client)
    original = client_type.put_object

    def fail(self, **kwargs):
        raise ClientError({"Error": {"Code": "SlowDown"}}, "PutObject")

    monkeypatch.setattr(client_type, "put_object", fail)
    for _ in range(3):
        assert code(open_plan(client)) == (503, "SERVICE_UNAVAILABLE")
    monkeypatch.setattr(client_type, "put_object", original)
    assert open_plan(client).status_code == 200
    [key] = [key for key in env.redis._values if "import:site" in key]
    # 内存库没有独立事务，失败时连同方案编号一起回滚，每次都算新建
    assert int(env.redis.get(key)) == env.adapter.calls.count("design")


def test_community_name_from_search_is_kept(env) -> None:
    client = login(env)
    with env.db() as db:
        db.execute(delete(KujialeCommunity))
        db.commit()
    [found] = [item for item in search(client).json()["items"] if item["plan_id"] == PLAN]
    assert found["community_name"]
    opened = open_plan(client).json()["floor_plan"]
    assert opened["community_name"] == found["community_name"]


def test_snapshot_with_forged_summary_is_corrected(env, monkeypatch) -> None:
    client = login(env)
    # 小程序用户在平台搜到之前提交了假摘要
    with env.db() as db:
        FloorPlanService(db, NoSummaryAdapter(), KujialeCache(db)).create_snapshots(
            PLAN,
            CreateSnapshotRequest(
                city="假城市", community_name="假小区", name="假户型", area_square_meters=1
            ),
        )
    assert open_plan(client).json()["floor_plan"]["community_name"] == "假小区"
    [found] = [item for item in search(client).json()["items"] if item["plan_id"] == PLAN]

    # 名额已满时先给出现有快照，不影响打开
    monkeypatch.setattr(floorplans, "_provider_slots", floorplans.BoundedSemaphore(1))
    with floorplans.provider_slot():
        assert open_plan(client).json()["floor_plan"]["community_name"] == "假小区"
    env.adapter.calls.clear()
    corrected = open_plan(client).json()
    for field in ("city", "community_name", "name", "area_square_meters", "room_summary"):
        assert corrected["floor_plan"][field] == found[field]
    # 用本地结构重建，不再请求酷家乐；之后保持稳定
    assert open_plan(client).json() == corrected
    assert env.adapter.calls == []


def test_invalid_requests_use_the_common_error_body(env) -> None:
    client = login(env)
    monopolized = [floorplans.provider_slot() for _ in range(floorplans.PROVIDER_SLOTS)]
    for slot in monopolized:
        slot.__enter__()
    # 参数不合格时不占名额，因此名额已满也先提示参数问题
    assert code(client.get(f"{BASE}/floorplans/search", params={"area_id": 1})) == (
        422, "SEARCH_INVALID",
    )
    for slot in monopolized:
        slot.__exit__(None, None, None)
    for path, params in (
        ("/floorplans/communities/search", {"area_id": 1, "keyword": "  "}),
        ("/floorplans/search", {"keyword": "阳光"}),
    ):
        assert code(client.get(BASE + path, params=params)) == (422, "INVALID_REQUEST")
    assert env.adapter.calls == []


def test_provider_slots_reject_immediately_and_recover(env) -> None:
    clients = [login(env)] * floorplans.PROVIDER_SLOTS
    env.adapter.gate = Event()
    with ThreadPoolExecutor(floorplans.PROVIDER_SLOTS) as pool:
        # 名额全部被慢请求占住
        slots = [floorplans.provider_slot() for _ in range(floorplans.PROVIDER_SLOTS - 1)]
        for slot in slots:
            slot.__enter__()
        waiting = pool.submit(search, clients[0])
        assert env.adapter.entered.wait(10)
        busy = search(clients[0], start=20)
        assert code(busy) == (503, "FLOORPLAN_BUSY")
        # 其他功能不受影响
        assert clients[0].get(f"{BASE}/plans").status_code == 200
        env.adapter.gate.set()
        assert waiting.result().status_code == 200
        for slot in slots:
            slot.__exit__(None, None, None)
    env.adapter.error = httpx.ReadTimeout("slow")
    for index in range(floorplans.PROVIDER_SLOTS + 2):
        assert code(search(clients[0], start=100 + index)) == (503, "FLOORPLAN_UNAVAILABLE")
    env.adapter.error = None
    assert search(clients[0], start=20).status_code == 200


def test_mock_provider_is_refused_outside_local(env) -> None:
    client = login(env)
    env.settings = env.settings.model_copy(update={"environment": "production"})
    assert code(search(client)) == (503, "SERVICE_UNAVAILABLE")
    assert code(open_plan(client)) == (503, "SERVICE_UNAVAILABLE")
    assert client.get(f"{BASE}/plans").status_code == 200


def test_layout_seed_is_read_only(env) -> None:
    client = login(env)
    search(client)
    snapshot_id = open_plan(client).json()["structure_snapshot"]["id"]
    seed_path = f"{BASE}/layout-seeds/{snapshot_id}"
    assert code(client.get(seed_path)) == (404, "LAYOUT_NOT_FOUND")
    assert code(client.get(f"{BASE}/layout-seeds/{uuid4()}")) == (404, "LAYOUT_NOT_FOUND")
    seed = PlanLayoutSeed.model_validate({
        "schemaVersion": 1, "catalogVersion": "1", "generatorVersion": "1",
        "furniture": {
            "bed": {
                "categoryId": "bed", "presetId": "bed-1", "x": 1, "y": 1, "rotation": 0,
                "width": 1500, "depth": 2000, "height": 450, "locked": False, "origin": "user",
            }
        },
    })
    with env.db() as db:
        write_for_snapshot(db, snapshot_id, seed, None, "ops")
        db.commit()
    assert client.get(seed_path).json() == seed.model_dump(mode="json", exclude_none=True)
    assert client.put(seed_path, json={}).status_code == 405


def test_tenant_decides_catalog_and_kujiale_account(env, monkeypatch) -> None:
    client = login(env)
    with env.db() as db:
        for tenant_id, status in (("site", "active"), ("closed", "disabled")):
            db.add(Tenant(id=tenant_id, code=f"{tenant_id}-code", name=tenant_id, status=status))
        db.add(AdminConfig(
            id="cfg", tenant_id="site", key="kujiale", value_json={"kujiale_appuid": "site-user"},
        ))
        db.commit()
    invalidate_cache()
    used: list[str | None] = []
    monkeypatch.setattr(
        floorplan_router, "build_kujiale_adapter",
        lambda config: used.append(config.kujiale_appuid) or env.adapter,
    )
    catalogs: list[str] = []
    original = floorplan_router.PlanFurnitureService.list_published_catalog

    def record(self, *, tenant_id: str):
        catalogs.append(tenant_id)
        return original(self, tenant_id=tenant_id)

    monkeypatch.setattr(floorplan_router.PlanFurnitureService, "list_published_catalog", record)
    for configured in (None, "site-code"):
        limits(env, tenant_id=configured)
        assert search(client).status_code == 200
        response = client.get(f"{BASE}/furniture-catalog")
        assert response.status_code == 200 and response.json()["items"]
    assert used == [None, "site-user"]
    assert catalogs == ["system_default", "site"]
    # 不同租户不共用搜索缓存
    assert env.adapter.calls == ["floorplans"] * 2

    with env.db() as db:
        for configured in ("closed", "missing"):
            limits(env, tenant_id=configured)
            assert client.get(f"{BASE}/furniture-catalog").status_code == 503
            with pytest.raises(PlanWebTenantResolutionError, match="户型编辑网站"):
                resolve_plan_web_tenant_context(db, env.settings)


def test_repeated_import_creates_one_snapshot(env) -> None:
    client = login(env)
    search(client)
    ids = {open_plan(client).json()["structure_snapshot"]["id"] for _ in range(3)}
    assert len(ids) == 1
    with env.db() as db:
        assert db.scalar(select(func.count()).select_from(StructureSnapshot)) == 1
    assert env.adapter.calls.count("design") == 1
