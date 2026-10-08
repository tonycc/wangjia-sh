"""仅监听回环地址的 M1 联调服务：真实文档路由、临时 SQLite、隔离测试身份。"""

import argparse
import json
import secrets
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.security import get_current_user_id  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.models import FloorPlanSnapshot, StructureSnapshot, User  # noqa: E402
from app.db.session import get_db_session  # noqa: E402
from app.domains.plan_documents.router import router  # noqa: E402


@contextmanager
def smoke_app():
    """不读取业务数据、不复用生产鉴权、不修改主应用的 dependency_overrides。"""
    with tempfile.TemporaryDirectory(prefix="plan-document-smoke-") as directory:
        engine = create_engine(
            f"sqlite:///{directory}/plans.db", connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(engine)
        owner, plan_id, snapshot_id = (str(uuid4()) for _ in range(3))
        token = secrets.token_urlsafe(32)
        with Session(engine) as db:
            db.add(User(id=owner, openid=f"smoke-{owner}"))
            db.add(
                FloorPlanSnapshot(
                    id="smoke-floor", source_plan_id=plan_id, city="合成测试",
                    community_name="合成测试", name="合成卧室", area_square_meters=36,
                    room_summary="单间",
                )
            )
            db.flush()
            db.add(
                StructureSnapshot(
                    id=snapshot_id, floor_plan_snapshot_id="smoke-floor", rooms=[],
                    walls=[], openings=[], element_mesh_summary=[],
                )
            )
            db.commit()

        def session():
            with Session(engine, expire_on_commit=False) as db:
                try:
                    yield db
                    db.commit()
                except Exception:
                    db.rollback()
                    raise

        def identity(request: Request):
            if request.headers.get("authorization") != f"Bearer {token}":
                raise HTTPException(401, "仅接受本次临时联调身份")
            return owner

        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        app.include_router(router)
        app.dependency_overrides[get_db_session] = session
        app.dependency_overrides[get_current_user_id] = identity
        manifest = {
            "kind": "isolated_plan_document_smoke_v1", "token": token,
            "owner": owner, "plan_id": plan_id, "snapshot_id": snapshot_id,
        }
        try:
            yield app, manifest
        finally:
            engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18081)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    with smoke_app() as (app, manifest):
        manifest["base_url"] = f"http://127.0.0.1:{args.port}"
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        # 测试令牌只写指定本地文件，禁止打印到日志或进入仓库。
        args.manifest.touch(mode=0o600, exist_ok=False)
        args.manifest.write_text(json.dumps(manifest) + "\n")
        try:
            uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
        finally:
            args.manifest.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
