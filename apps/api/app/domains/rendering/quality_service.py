"""RenderQualityReport 持久化服务(阶段 B1 / Task B1.2,设计 §5.1/§5.4)。

职责边界:本模块只做**持久化**——幂等落库、按租户查询、资产 provenance 条件
挂接、行 → 契约重建。Q0-Q2 规则引擎(B1.3-B1.5)、outbox 事件与 worker 接入
(B1.6)不在这里。

幂等与 insert-only(§5.1):
- 行身份由唯一键 ``(render_asset_id, report_type, schema_version,
  policy_version, input_hash)`` 决定;重复提交同一质量事实返回既有行,不产生
  新行;
- 唯一键相同但 ``report_hash`` 不同 = 同一组输入竟产出两份质量事实,这是
  **确定性违规**(§5.2 稳定性断言被打破):抛 ``QualityReportConflictError``,
  绝不静默覆盖;
- 本 service 不暴露任何 update 路径;规则/阈值变化只能升 policy_version 后
  写新报告。

并发假设(§5.4 provenance 条件更新):资产内容的写方只有渲染 pipeline,报告
挂接的写方只有 quality worker,且同一资产的评测任务串行(唯一键幂等兜底)。
provenance 合并用「按 content_hash 条件 SELECT → Python 内合并 → 以同一
content_hash 为条件的 UPDATE」两步完成:条件 UPDATE 未命中即视为资产内容已
变化(过期任务),返回 False 且不写入。若未来出现多 worker 并发挂接同一资产,
需升级为数据库级 JSON merge 或对资产行加锁——报告表唯一键仍保证报告本身不
重复。

归属链与隔离语义(§5.1 + 评审 P1-4):表级 FK 保证 tenant/scene/asset 存在
(且 ON DELETE RESTRICT)，但不保证三键同属一条 tenant → job → scene → asset
链。``save_report``
落库前强制校验归属链:资产必须存在、``asset.render_scene_id`` 必须等于传入
scene、``scene.render_job.tenant_id`` 必须等于传入 tenant——任一不符抛
``QualityReportOwnershipError`` 且绝不写行。幂等命中路径仍按 tenant_id 限定
查询(跨租户永不命中彼此唯一键行),既有行一致性由 ``_verify_existing``
的 report_hash 对账兜底。
"""

from typing import Any
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import models as db_models
from app.domains.rendering.quality_report import (
    INPUT_HASH_FIELDS,
    QualityIssueV1,
    QualityMetricV1,
    QualityReportV1,
    compute_report_hash,
    derive_quality_input_hash,
)
from app.domains.rendering.semantic_quality import (
    SemanticQualityReportV1,
    compute_semantic_quality_report_hash,
)

#: provenance 挂接条目(§5.4)的必备键:只存引用,不复制整份报告。
PROVENANCE_REPORT_REF_FIELDS = frozenset(
    {"id", "type", "schema_version", "policy_version", "report_hash", "decision"}
)


class QualityReportPersistenceError(RuntimeError):
    """持久化前置校验失败:调用方输入与唯一键/契约不一致,或触碰 B1 不变量。"""


class QualityReportConflictError(RuntimeError):
    """确定性违规:唯一键命中既有行但 report_hash 不同(§5.2 稳定性断言破裂)。

    报告 insert-only,出现这种情况说明同一 canonical 输入产出了两份质量事实
    (规则引擎或依赖非确定),必须显式失败并保留原行,而不是覆盖。
    """


class QualityReportOwnershipError(RuntimeError):
    """归属链断裂(P1-4):tenant/scene/asset 三键不属同一条 tenant → job →
    scene → asset 链(资产缺失、资产挂在别的场景、或场景所属 job 的 tenant
    与传入不符)。

    报告是租户隔离的审计事实:错链落库会把 A 租户/A 场景的质量结论记到 B
    名下,且行一旦写入便 insert-only、无法回改——宁可拒写,绝不放行。
    """


class QualityReportService:
    """质量报告持久化面:save/get/attach,无 update 路径(insert-only)。"""

    def __init__(self, db_session: Session) -> None:
        self.db_session = db_session

    def save_report(
        self,
        report: QualityReportV1,
        *,
        tenant_id: str,
        render_scene_id: str,
        render_asset_id: str,
        input_hash: str,
        input_hash_fields: dict[str, str] | None = None,
        report_type: str | None = None,
        runtime_version_json: dict[str, Any] | None = None,
        source_attempt_id: str | None = None,
        _assume_unique_key_raced: bool = False,
    ) -> db_models.RenderQualityReport:
        """幂等落库一份质量报告,返回落库行(可能是命中唯一键的既有行)。

        - ``input_hash`` 是唯一键上的组合 hash,**必须**等于
          ``derive_quality_input_hash(report)``(B1.6 钉住的派生约定:
          从 ``report.input_hashes`` 按 ``INPUT_HASH_FIELDS`` 声明顺序经
          共享 canonical helper 派生)——不一致即调用方装配 bug,拒绝落库,
          唯一键绝不与报告内容脱钩;
        - ``input_hash_fields`` 若提供,必须与 ``report.input_hashes``
          一致——调用方(B1.6 worker)用它声明组合 hash 的组成,是派生
          校验之上的第二道防呆;
        - ``report_type`` 缺省取报告的 report_type(v1 固定 deterministic);
          显式传入时参与唯一键,必须与报告一致;
        - B1 不变量(§4.1):``source_attempt_id`` 必须为空,B2 开放 quality_vlm
          时移除本拒绝;
        - 归属链(P1-4):``render_asset_id``/``render_scene_id``/``tenant_id``
          必须同属一条 tenant → job → scene → asset 链,落库前经
          ``_verify_ownership_chain`` 校验,错链抛
          ``QualityReportOwnershipError``,绝不写行(幂等命中既有行时跳过
          该校验——同一报告事实重复提交直接返回原行,行归属由写入时一次
          校验 + 写入后 insert-only 共同钉死);
        - ``_assume_unique_key_raced`` 仅测试/竞态模拟用:跳过 pre-SELECT
          直走 insert,强制暴露 flush 时唯一冲突的竞态回退路径(B1.2 评审
          minor #1 的覆盖入口);生产调用方不得传——它只会让正常路径多
          挨一次 IntegrityError + rollback,语义不变。
        """
        if source_attempt_id is not None:
            raise QualityReportPersistenceError(
                "B1 阶段 source_attempt_id 必须为空(§4.1);"
                "B2 quality_vlm 接入时才允许引用 attempt"
            )
        effective_report_type = report_type or report.report_type
        if effective_report_type != report.report_type:
            raise QualityReportPersistenceError(
                f"report_type 与报告内容不一致: 键={effective_report_type!r} "
                f"报告={report.report_type!r}"
            )
        derived_input_hash = derive_quality_input_hash(report)
        if input_hash != derived_input_hash:
            raise QualityReportPersistenceError(
                "input_hash 与报告内容脱钩:唯一键组合 hash 必须等于 "
                f"derive_quality_input_hash(report)(传={input_hash!r} "
                f"派生={derived_input_hash!r});从 report.input_hashes 按 "
                "INPUT_HASH_FIELDS 声明顺序经 canonical helper 派生,不得自造"
            )
        if input_hash_fields is not None:
            unknown = set(input_hash_fields) - set(INPUT_HASH_FIELDS)
            if unknown:
                raise QualityReportPersistenceError(
                    f"input_hash_fields 含未知键: {sorted(unknown)}"
                )
            if dict(input_hash_fields) != dict(report.input_hashes):
                raise QualityReportPersistenceError(
                    "input_hash_fields 与 report.input_hashes 不一致;唯一键的 "
                    "input_hash 必须由报告所载同一组输入 hash 组合而成"
                )

        report_hash = compute_report_hash(report)

        if not _assume_unique_key_raced:
            existing = self._find_by_unique_key(
                tenant_id=tenant_id,
                render_asset_id=render_asset_id,
                report_type=effective_report_type,
                schema_version=report.schema_version,
                policy_version=report.policy_version,
                input_hash=input_hash,
            )
            if existing is not None:
                return self._verify_existing(existing, report_hash=report_hash)

        self._verify_ownership_chain(
            tenant_id=tenant_id,
            render_scene_id=render_scene_id,
            render_asset_id=render_asset_id,
        )

        row = db_models.RenderQualityReport(
            id=str(uuid4()),
            tenant_id=tenant_id,
            render_scene_id=render_scene_id,
            render_asset_id=render_asset_id,
            report_type=effective_report_type,
            schema_version=report.schema_version,
            policy_version=report.policy_version,
            mode=report.mode,
            decision=report.decision,
            input_hash=input_hash,
            input_hashes_json={key: str(value) for key, value in report.input_hashes.items()},
            report_hash=report_hash,
            rule_versions_json={key: str(value) for key, value in report.rule_versions.items()},
            metrics_json=_metrics_json(report),
            issues_json=_issues_json(report),
            source_attempt_id=None,
            runtime_version_json=runtime_version_json,
        )
        self.db_session.add(row)
        try:
            self.db_session.flush()
        except IntegrityError:
            # 并发重复提交撞唯一键:回到 SELECT 路径,返回既有行。
            # 注意:rollback 会回退调用方在本事务中已做的其他未提交写入——
            # 与 render_attempts 的 write-ahead 独立 commit 惯例一致,B1.6 的
            # quality worker 必须在**独立事务**中调用 save_report,不得把它编进
            # 渲染主链事务(阶段 B 接入顺序 §4.2 也要求评测与主链隔离)。
            self.db_session.rollback()
            existing = self._find_by_unique_key(
                tenant_id=tenant_id,
                render_asset_id=render_asset_id,
                report_type=effective_report_type,
                schema_version=report.schema_version,
                policy_version=report.policy_version,
                input_hash=input_hash,
            )
            if existing is None:  # pragma: no cover - 唯一键冲突后必存在
                raise
            return self._verify_existing(existing, report_hash=report_hash)
        return row

    def save_semantic_report(
        self,
        report: SemanticQualityReportV1,
        *,
        tenant_id: str,
        render_scene_id: str,
        render_asset_id: str,
        input_hash: str,
        input_hashes: dict[str, str],
        policy_version: str,
        source_attempt_id: str,
        runtime_version_json: dict[str, Any] | None = None,
    ) -> db_models.RenderQualityReport:
        """Persist one Q3 result, anchored to its write-ahead attempt.

        Q3 provider calls are nondeterministic. Its report hash deliberately includes
        the attempt identity, while the unique input hash prevents a redelivery from
        creating another charged provider call for the same frozen Q3 request.
        """

        if not input_hash:
            raise QualityReportPersistenceError("Q3 input_hash 不能为空")
        if not policy_version:
            raise QualityReportPersistenceError("Q3 policy_version 不能为空")
        report_hash = compute_semantic_quality_report_hash(report, source_attempt_id)
        existing = self._find_by_unique_key(
            tenant_id=tenant_id,
            render_asset_id=render_asset_id,
            report_type="semantic",
            schema_version=report.schema_version,
            policy_version=policy_version,
            input_hash=input_hash,
        )
        if existing is not None:
            if (
                existing.report_hash != report_hash
                or existing.source_attempt_id != source_attempt_id
            ):
                # B2.8 补偿重试:首次 response_invalid 已落 UNKNOWN 占位(attempt 1),
                # 补偿调用成功(attempt 2)应以成功报告替换占位,而非与占位冲突。
                # 仅当既有报告是 UNKNOWN 占位且本次是成功重试时允许替换。
                if existing.decision == "UNKNOWN" and report.decision != "UNKNOWN":
                    self.db_session.delete(existing)
                    self.db_session.flush()
                else:
                    raise QualityReportConflictError(
                        "同一 Q3 输入已关联到不同 attempt 或报告内容，拒绝覆盖"
                    )
            else:
                return existing

        self._verify_ownership_chain(
            tenant_id=tenant_id,
            render_scene_id=render_scene_id,
            render_asset_id=render_asset_id,
        )
        source_attempt = self.db_session.get(db_models.RenderAttempt, source_attempt_id)
        if (
            source_attempt is None
            or source_attempt.attempt_type != "quality_vlm"
            or source_attempt.render_scene_id != render_scene_id
        ):
            raise QualityReportPersistenceError(
                "Q3 source_attempt_id 必须引用同场景的 quality_vlm attempt"
            )

        row = db_models.RenderQualityReport(
            id=str(uuid4()),
            tenant_id=tenant_id,
            render_scene_id=render_scene_id,
            render_asset_id=render_asset_id,
            report_type="semantic",
            schema_version=report.schema_version,
            policy_version=policy_version,
            mode="shadow",
            decision=report.decision,
            input_hash=input_hash,
            input_hashes_json={key: str(value) for key, value in input_hashes.items()},
            report_hash=report_hash,
            rule_versions_json={"q3_semantic": policy_version},
            metrics_json=_semantic_metrics_json(report),
            issues_json=_semantic_issues_json(report),
            source_attempt_id=source_attempt_id,
            runtime_version_json=runtime_version_json,
        )
        self.db_session.add(row)
        try:
            self.db_session.flush()
        except IntegrityError:
            self.db_session.rollback()
            existing = self._find_by_unique_key(
                tenant_id=tenant_id,
                render_asset_id=render_asset_id,
                report_type="semantic",
                schema_version=report.schema_version,
                policy_version=policy_version,
                input_hash=input_hash,
            )
            if existing is None:  # pragma: no cover - unique conflict must expose a row
                raise
            if (
                existing.report_hash != report_hash
                or existing.source_attempt_id != source_attempt_id
            ):
                raise QualityReportConflictError(
                    "并发 Q3 写入关联到不同 attempt 或报告内容，拒绝覆盖"
                ) from None
            return existing
        return row

    def _verify_ownership_chain(
        self, *, tenant_id: str, render_scene_id: str, render_asset_id: str
    ) -> None:
        """落库前校验 tenant → job → scene → asset 归属链(P1-4)。

        三键在签名上是独立参数、表级 FK 只查存在性——``asset.render_scene_id``
        与传入 scene 的从属关系、scene 所属 job 的租户归属均无复合外键兜底，
        只能在这里应用层钉死:报告是租户隔离的
        审计事实,错链写入即污染他租户/他场景,且 insert-only 无法回改。

        校验放在唯一键 pre-SELECT 之后、insert 之前:同一报告事实的幂等重放
        直接返回既有行(按 tenant_id 限定查询,跨租户永不命中),不再为防御性
        校验多付一次父链读取;行归属由「写入时一次校验 + 写入后 insert-only」
        钉死。竞态插入回退路径同理:回退只发生在唯一键已命中(他人已合法
        写入)时。
        """
        asset = self.db_session.get(db_models.RenderAsset, render_asset_id)
        if asset is None:
            raise QualityReportOwnershipError(
                f"报告引用的资产不存在: render_asset_id={render_asset_id!r}"
                "(FK 之外显式校验——归属链校验必须先有真实资产)"
            )
        if asset.render_scene_id != render_scene_id:
            raise QualityReportOwnershipError(
                "资产不属于传入场景: "
                f"asset.render_scene_id={asset.render_scene_id!r} "
                f"传入 render_scene_id={render_scene_id!r} "
                f"(render_asset_id={render_asset_id!r})"
            )
        scene = self.db_session.get(db_models.RenderScene, render_scene_id)
        if scene is None:
            raise QualityReportOwnershipError(
                f"报告引用的场景不存在: render_scene_id={render_scene_id!r}"
            )
        job = self.db_session.get(db_models.RenderJob, scene.render_job_id)
        if job is None or job.tenant_id != tenant_id:
            raise QualityReportOwnershipError(
                "场景所属 job 与传入租户不符: "
                f"render_job_id={scene.render_job_id!r} "
                f"job.tenant_id={(job.tenant_id if job is not None else None)!r} "
                f"传入 tenant_id={tenant_id!r} "
                f"(render_scene_id={render_scene_id!r})"
            )

    def get_report(
        self, report_id: str, *, tenant_id: str
    ) -> db_models.RenderQualityReport | None:
        """按租户隔离查询:报告 id 不构成跨租户访问通道。"""
        return self.db_session.scalar(
            select(db_models.RenderQualityReport).where(
                db_models.RenderQualityReport.id == report_id,
                db_models.RenderQualityReport.tenant_id == tenant_id,
            )
        )

    def attach_report_to_asset_provenance(
        self,
        *,
        asset_id: str,
        expected_content_hash: str | None,
        report_ref: dict[str, Any],
    ) -> bool:
        """把报告引用挂进资产 provenance(§5.4),仅当资产内容未变化。

        ``report_ref`` 只含引用字段(id/type/schema_version/policy_version/
        report_hash/decision),不复制整份报告。合并语义:保留
        provenance_manifest_json 既有键;quality_reports 按报告 id 去重——
        同 id 条目替换(幂等重挂),其余追加。

        返回 True 表示已挂接;False 表示资产不存在或 content_hash 已不匹配
        (过期评测任务严禁把报告挂到已变化的资产上)。
        """
        missing = PROVENANCE_REPORT_REF_FIELDS - set(report_ref)
        if missing:
            raise QualityReportPersistenceError(
                f"report_ref 缺字段: {sorted(missing)}"
                f"(必备 {sorted(PROVENANCE_REPORT_REF_FIELDS)})"
            )

        asset = self.db_session.scalar(
            select(db_models.RenderAsset).where(
                db_models.RenderAsset.id == asset_id,
                db_models.RenderAsset.content_hash == expected_content_hash,
            )
        )
        if asset is None:
            return False

        provenance = dict(asset.provenance_manifest_json or {})
        entries = [dict(entry) for entry in provenance.get("quality_reports") or []]
        entries = [entry for entry in entries if entry.get("id") != report_ref["id"]]
        entries.append(dict(report_ref))
        provenance["quality_reports"] = entries

        # 条件 UPDATE(见模块 docstring 并发假设):合并期间 content_hash 被并发
        # 改写则不落库;rowcount 即真实写入结果,与 expire_on_commit 无关。
        result = self.db_session.execute(
            update(db_models.RenderAsset)
            .where(
                db_models.RenderAsset.id == asset_id,
                db_models.RenderAsset.content_hash == expected_content_hash,
            )
            .values(provenance_manifest_json=provenance)
        )
        if result.rowcount != 1:
            return False
        # 会话内同名 ORM 对象与已执行的 UPDATE 对齐,避免之后读到旧值。
        self.db_session.expire(asset, ["provenance_manifest_json"])
        return True

    def _find_by_unique_key(
        self,
        *,
        tenant_id: str,
        render_asset_id: str,
        report_type: str,
        schema_version: str,
        policy_version: str,
        input_hash: str,
    ) -> db_models.RenderQualityReport | None:
        # 幂等查询带 tenant_id:跨租户不得命中彼此的唯一键行(行身份仍由
        # 数据库唯一约束兜底,租户过滤是隔离语义的一部分)。
        return self.db_session.scalar(
            select(db_models.RenderQualityReport).where(
                db_models.RenderQualityReport.tenant_id == tenant_id,
                db_models.RenderQualityReport.render_asset_id == render_asset_id,
                db_models.RenderQualityReport.report_type == report_type,
                db_models.RenderQualityReport.schema_version == schema_version,
                db_models.RenderQualityReport.policy_version == policy_version,
                db_models.RenderQualityReport.input_hash == input_hash,
            )
        )

    @staticmethod
    def _verify_existing(
        existing: db_models.RenderQualityReport, *, report_hash: str
    ) -> db_models.RenderQualityReport:
        if existing.report_hash != report_hash:
            raise QualityReportConflictError(
                "确定性违规:唯一键 "
                f"(asset={existing.render_asset_id}, type={existing.report_type}, "
                f"schema={existing.schema_version}, policy={existing.policy_version}, "
                f"input_hash={existing.input_hash}) 已存在报告 {existing.id},"
                f"但 report_hash 不同(存={existing.report_hash} 新={report_hash});"
                "报告 insert-only,绝不覆盖——检查规则引擎或依赖是否非确定"
            )
        return existing


def report_from_row(row: db_models.RenderQualityReport) -> QualityReportV1:
    """把持久化行重建为 QualityReportV1 契约(round-trip 目标)。

    DB 行身份(id/tenant/scene/asset 外键、created_at、runtime_version_json)
    是运行事实(§5.2 排除项),不回灌契约;重建对象与原始报告在 canonical 面
    全等,``compute_report_hash(重建) == row.report_hash``。message 随行持久化
    (排障/展示用),但不进 canonical 文档、不影响 report_hash。
    """
    metrics = tuple(
        QualityMetricV1(
            name=name,
            value=float(entry["value"]),
            decision=entry.get("decision"),
            threshold=(float(entry["threshold"]) if entry.get("threshold") is not None else None),
        )
        for name, entry in sorted(row.metrics_json.items())
    )
    issues = tuple(
        QualityIssueV1(
            code=entry["code"],
            severity=entry["severity"],
            decision=entry["decision"],
            metric=entry.get("metric"),
            value=entry.get("value"),
            threshold=entry.get("threshold"),
            confidence=entry.get("confidence"),
            bbox=tuple(entry["bbox"]) if entry.get("bbox") is not None else None,
            evidence=entry.get("evidence") or {},
            object_id=entry.get("object_id"),
            message=entry.get("message"),
        )
        for entry in row.issues_json
    )
    return QualityReportV1(
        decision=row.decision,
        rule_versions=dict(row.rule_versions_json),
        input_hashes=dict(row.input_hashes_json),
        metrics=metrics,
        issues=issues,
        schema_version=row.schema_version,
        policy_version=row.policy_version,
        report_type=row.report_type,
        mode=row.mode,
        source_attempt_id=row.source_attempt_id,
    )


def _metrics_json(report: QualityReportV1) -> dict[str, Any]:
    """metrics 落库形态 = canonical 文档形态(object,键=name;§5.3)。

    值已在契约层按字段 schema 量化,这里只做显式 float 还原,保证 JSON 列里
    是标准 number。
    """
    return {
        metric.name: {
            key: value
            for key, value in (
                ("value", float(metric.value)),
                ("decision", metric.decision),
                ("threshold", float(metric.threshold) if metric.threshold is not None else None),
            )
            if value is not None
        }
        for metric in sorted(report.metrics, key=lambda metric: metric.name)
    }


def _issues_json(report: QualityReportV1) -> list[dict[str, Any]]:
    """issues 落库形态:canonical 字段全集 + 排障用 message(§5.3 允许随报告
    持久化;message 永不进入 canonical 文档与 report_hash,由契约层保证)。"""
    entries: list[dict[str, Any]] = []
    for issue in report.issues:
        entry: dict[str, Any] = {
            "code": issue.code,
            "severity": issue.severity,
            "decision": issue.decision,
            "metric": issue.metric,
            "value": issue.value,
            "threshold": issue.threshold,
            "confidence": issue.confidence,
            "bbox": list(issue.bbox) if issue.bbox is not None else None,
            "evidence": dict(issue.evidence),
            "object_id": issue.object_id,
        }
        if issue.message is not None:
            entry["message"] = issue.message
        entries.append(entry)
    return entries


def _semantic_metrics_json(report: SemanticQualityReportV1) -> dict[str, Any]:
    """Flatten frozen Q3 fields into the shared report metrics column."""

    values = {
        "room_type_match": float(report.room_type_match),
        "visible_opening_recall": report.visible_opening_recall,
        "unexpected_opening_count": float(report.unexpected_opening_count),
        "opening_position_match": float(report.opening_position_match),
        "core_furniture_recall": report.core_furniture_recall,
        "furniture_position_match": float(report.furniture_position_match),
        "camera_composition_match": float(report.camera_composition_match),
        "wireframe_or_placeholder_detected": float(report.wireframe_or_placeholder_detected),
        "severe_structure_drift": float(report.severe_structure_drift),
        "aesthetic_score": report.aesthetic_score,
        "confidence": report.confidence,
    }
    metrics = {name: {"value": value} for name, value in values.items()}
    # Q3 解析契约要求 UNKNOWN 说明原因；它不是数值 metric，却是从不可变报告
    # 无损重建 strict provider document 的必要 provenance，不能只留在 worker 日志。
    if report.unknown_reason is not None:
        metrics["unknown_reason"] = {"value": report.unknown_reason}
    return metrics


def _semantic_issues_json(report: SemanticQualityReportV1) -> list[dict[str, Any]]:
    return [
        {
            "code": issue.code,
            "severity": issue.severity,
            "decision": report.decision,
            "confidence": issue.confidence,
            "bbox": list(issue.observed_bbox) if issue.observed_bbox is not None else None,
            "object_id": issue.expected_id,
            "evidence": {"refs": list(issue.evidence_refs)},
        }
        for issue in report.issues
    ]
