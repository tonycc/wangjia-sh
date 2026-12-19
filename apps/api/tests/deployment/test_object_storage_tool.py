"""生产对象存储运维工具：增量镜像、元数据保留与防覆盖。"""

import hashlib
import importlib.util
import io
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

TOOL = Path(__file__).resolve().parents[4] / "infra/production/scripts/object_storage.py"


def _load_tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("production_object_storage", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = _load_tool()


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[str, dict[str, Any]] = {}
        self.clock = datetime(2026, 12, 1, tzinfo=UTC)

    def put_object(self, *, Bucket, Key, Body, ContentType, Metadata=None) -> None:
        self.clock += timedelta(seconds=1)
        self.objects[Key] = {
            "Body": Body,
            "ContentType": ContentType,
            "Metadata": Metadata or {},
            "LastModified": self.clock,
        }

    def upload_fileobj(self, body, bucket, key, ExtraArgs) -> None:
        self.put_object(Bucket=bucket, Key=key, Body=body.read(), **ExtraArgs)

    def get_object(self, *, Bucket, Key) -> dict[str, Any]:
        item = self.objects[Key]
        return {**item, "Body": io.BytesIO(item["Body"])}

    def delete_object(self, *, Bucket, Key) -> None:
        self.objects.pop(Key, None)

    def get_paginator(self, _name):
        return self

    def paginate(self, *, Bucket, Prefix):
        # 每页一个对象，覆盖分页合并
        for key, item in self.objects.items():
            if key.startswith(Prefix):
                yield {
                    "Contents": [
                        {
                            "Key": key,
                            "Size": len(item["Body"]),
                            "ETag": f'"{hashlib.md5(item["Body"]).hexdigest()}"',
                            "LastModified": item["LastModified"],
                        }
                    ]
                }
        yield {}


def _location(**objects: bytes):
    location = tool.Location(client=FakeS3(), bucket="bucket")
    for key, body in objects.items():
        location.client.put_object(Bucket="bucket", Key=key, Body=body, ContentType="image/png")
    return location


def test_mirror_is_incremental_and_preserves_type_and_metadata() -> None:
    source, target = _location(a=b"1", b=b"2"), _location()
    source.client.objects["a"]["Metadata"] = {"sha": "x"}

    assert tool.mirror(source, target, target_prefix="srv/minio/", verify=True) == 2
    copied = target.client.objects["srv/minio/a"]
    assert (copied["Body"], copied["ContentType"], copied["Metadata"]) == (
        b"1",
        "image/png",
        {"sha": "x"},
    )
    assert tool.mirror(source, target, target_prefix="srv/minio/") == 0

    # 同尺寸内容变化也必须重新复制
    source.client.objects["a"]["Body"] = b"9"
    assert tool.mirror(source, target, target_prefix="srv/minio/") == 1
    assert target.client.objects["srv/minio/a"]["Body"] == b"9"


def test_mirror_skip_existing_never_overwrites_newer_target() -> None:
    source, target = _location(a=b"old", b=b"2"), _location(a=b"written-after-cutover")

    assert tool.mirror(source, target, skip_existing=True, verify=True) == 1
    assert target.client.objects["a"]["Body"] == b"written-after-cutover"


def test_restore_guards_reject_non_empty_target_and_missing_source() -> None:
    target = _location(a=b"1")
    with pytest.raises(SystemExit, match="not empty"):
        tool.mirror(_location(b=b"2"), target, require_empty=True)
    with pytest.raises(SystemExit, match="no objects"):
        tool.mirror(_location(), _location(), source_prefix="srv/minio/", require_source=True)
    assert set(target.client.objects) == {"a"}


def test_mirror_verify_fails_when_target_loses_objects() -> None:
    target = _location()
    target.client.upload_fileobj = lambda *_args, **_kwargs: None
    with pytest.raises(SystemExit, match="failed verification"):
        tool.mirror(_location(a=b"1"), target, verify=True)


def test_check_removes_probe_object() -> None:
    location = _location()
    tool.check(location)
    assert location.client.objects == {}
