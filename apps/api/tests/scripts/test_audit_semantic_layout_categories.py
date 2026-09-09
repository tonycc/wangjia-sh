"""SEM-LAYOUT-001：只读类别盘点报告测试。"""

from __future__ import annotations

from types import SimpleNamespace

import scripts.audit_semantic_layout_categories as audit_module
from app.db import models as db_models
from app.domains.design_assets.models import DesignAsset, DesignAssetSemanticCategory
from scripts.audit_semantic_layout_categories import (
    database_audit_report,
    registry_baseline_report,
)


class _ScalarResult:
    def __init__(self, rows) -> None:
        self._rows = rows

    def all(self):
        return list(self._rows)


class _ReadOnlySession:
    def __init__(self, rows_by_model) -> None:
        self.rows_by_model = rows_by_model

    def scalars(self, statement):
        model = statement.column_descriptions[0]["entity"]
        return _ScalarResult(self.rows_by_model.get(model, ()))


def test_registry_baseline_report_exposes_mapping_and_versions() -> None:
    report = registry_baseline_report()

    assert report["category_count"] == 42
    assert report["registry_validation_errors"] == []
    assert report["legacy_layout_projection"]["validation_errors"] == []
    assert report["furniture_catalog_coverage"]["unmapped_names"] == []
    assert report["registry_version"] == "semantic-layout-category-registry-v2"


def test_database_audit_report_is_read_only_and_surfaces_custom_gaps() -> None:
    tenant_id = "tenant-a"
    category_rows = [
        SimpleNamespace(
            tenant_id=DesignAssetSemanticCategory.GLOBAL_TENANT_ID,
            code="chair",
            layout_category="chair",
            aliases_json=["seat"],
            enabled=True,
        ),
        SimpleNamespace(
            tenant_id=tenant_id,
            code="custom-dining",
            layout_category=None,
            aliases_json=[],
            enabled=True,
        ),
    ]
    asset = SimpleNamespace(
        id="asset-1",
        semantic_category="custom-dining",
        status="active",
        active_version_id=None,
        width_mm=1200,
        depth_mm=None,
        height_mm=750,
        anchor_json=None,
        bounding_box_json=None,
        canonical_forward_axis=None,
    )
    template = SimpleNamespace(
        style_kit_config={
            "furniture_sets_by_room": {"dining": [{"semantic_category": "unknown-category"}]}
        }
    )
    session = _ReadOnlySession(
        {
            DesignAssetSemanticCategory: category_rows,
            DesignAsset: [asset],
            db_models.StyleTemplate: [template],
            db_models.FurnitureLayoutOverride: [],
            db_models.RenderBindingPreparationSnapshot: [],
            db_models.SceneSpecSnapshot: [],
        }
    )

    report = database_audit_report(session, tenant_id)

    assert report["status"] == "available"
    assert report["category_rows"]["unmapped_custom_codes"] == ["custom-dining"]
    assert report["asset_coverage"]["assets_with_unmapped_custom_category"] == ["custom-dining"]
    assert report["asset_coverage"]["assets_missing_dimensions"] == 1
    assert report["style_kit_references"]["unregistered_references"] == ["unknown-category"]
    assert {finding["code"] for finding in report["findings"]} >= {
        "asset_category_unmapped",
    }


def test_database_audit_report_compares_pending_registry_with_tenant_values() -> None:
    tenant_id = "tenant-a"
    session = _ReadOnlySession(
        {
            DesignAssetSemanticCategory: [
                SimpleNamespace(
                    tenant_id=tenant_id,
                    code="desk",
                    layout_category=None,
                    aliases_json=[],
                    enabled=True,
                ),
                SimpleNamespace(
                    tenant_id=tenant_id,
                    code="custom-shelf",
                    layout_category=None,
                    aliases_json=["bookshelf"],
                    enabled=True,
                ),
            ]
        }
    )

    report = database_audit_report(session, tenant_id)

    assert report["category_rows"]["pending_registry_conflicts"] == {
        "bookshelf": {
            "existing_tenant_codes": ["custom-shelf"],
            "registry_codes": ["bookshelf"],
        },
        "desk": {
            "existing_tenant_codes": ["desk"],
            "registry_codes": ["desk"],
        },
    }
    assert any(finding["code"] == "pending_registry_conflict" for finding in report["findings"])


def test_metadata_only_fail_on_error_checks_baseline(monkeypatch) -> None:
    monkeypatch.setattr(
        audit_module,
        "registry_baseline_report",
        lambda: {
            "registry_validation_errors": ["synthetic registry error"],
            "legacy_layout_projection": {"validation_errors": []},
            "furniture_catalog_coverage": {"unmapped_names": []},
        },
    )

    assert audit_module.main(["--metadata-only", "--fail-on-error"]) == 2
