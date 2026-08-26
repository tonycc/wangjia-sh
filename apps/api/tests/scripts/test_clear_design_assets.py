"""clear_design_assets S3 delete error handling."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.clear_design_assets import _delete_object_prefix  # noqa: E402


class _FakePaginator:
    def __init__(self, pages):
        self._pages = pages

    def paginate(self, **kwargs):  # noqa: ANN003
        return iter(self._pages)


class _FakeClient:
    def __init__(self, *, delete_response):
        self.delete_response = delete_response
        self.last_delete = None

    def get_paginator(self, name: str):
        assert name == "list_objects_v2"
        return _FakePaginator(
            [{"Contents": [{"Key": "design-assets/a.bin"}, {"Key": "design-assets/b.bin"}]}]
        )

    def delete_objects(self, **kwargs):  # noqa: ANN003
        self.last_delete = kwargs
        return self.delete_response


def test_delete_object_prefix_counts_deleted_and_raises_on_errors() -> None:
    client = _FakeClient(
        delete_response={
            "Deleted": [{"Key": "design-assets/a.bin"}],
            "Errors": [
                {
                    "Key": "design-assets/b.bin",
                    "Code": "AccessDenied",
                    "Message": "forbidden",
                }
            ],
        }
    )
    storage = SimpleNamespace(client=client, bucket="bucket")

    with pytest.raises(RuntimeError, match="S3 delete_objects 部分失败"):
        _delete_object_prefix(storage, "design-assets/")

    assert client.last_delete["Delete"]["Quiet"] is False


def test_delete_object_prefix_counts_only_deleted_keys() -> None:
    client = _FakeClient(
        delete_response={
            "Deleted": [
                {"Key": "design-assets/a.bin"},
                {"Key": "design-assets/b.bin"},
            ],
            "Errors": [],
        }
    )
    storage = SimpleNamespace(client=client, bucket="bucket")
    assert _delete_object_prefix(storage, "design-assets/") == 2
