"""联调服务只暴露临时数据；不替代真实微信鉴权验收。"""

from uuid import uuid4

from fastapi.testclient import TestClient

from scripts.serve_plan_document_smoke import smoke_app


def test_isolated_service_requires_its_own_identity_and_uses_real_tombstones():
    with smoke_app() as (app, manifest), TestClient(app) as client:
        path = f"/api/v1/floorplans/{manifest['plan_id']}/plan-document"
        assert client.get(path).status_code == 401
        headers = {"Authorization": f"Bearer {manifest['token']}"}
        assert client.get(path, headers=headers).status_code == 404
        instance = str(uuid4())
        write = {
            "plan_id": manifest["plan_id"], "base_revision": 0, "upload_id": str(uuid4()),
            "structure_snapshot_id": manifest["snapshot_id"],
            "document": {
                "schemaVersion": 1, "catalogVersion": "1", "generatorVersion": "1",
                "name": "合成联调", "source": {
                    "kujialePlanId": manifest["plan_id"],
                    "structureSnapshotId": manifest["snapshot_id"],
                },
                "nodes": {}, "walls": {}, "openings": {}, "structuralElements": {},
                "rooms": {}, "furniture": {}, "measurements": {},
            },
        }
        url = f"/api/v1/plan-documents/{instance}"
        assert client.put(url, json=write, headers=headers).status_code == 200
        assert client.get(path, headers=headers).json()["revision"] == 1
        assert client.delete(url, headers=headers).status_code == 204
        assert client.put(url, json=write, headers=headers).status_code == 410
    with smoke_app() as (new_app, new_manifest), TestClient(new_app) as client:
        assert new_manifest["owner"] != manifest["owner"]
        assert client.get(path, headers=headers).status_code == 401
        assert client.get(path, headers={
            "Authorization": f"Bearer {new_manifest['token']}"
        }).status_code == 404
