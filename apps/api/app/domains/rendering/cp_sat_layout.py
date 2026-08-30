"""家具候选布局的 CP-SAT 选择器。

几何候选由 ``furniture_layout`` 使用 Shapely 生成并完成精确预校验；本模块只负责
在候选之间执行全局组合优化。斜墙和任意角度家具不能安全退化为 ``NoOverlap2D`` 的
轴对齐矩形，因此碰撞关系由 Shapely 预先转成候选互斥约束。
"""

from __future__ import annotations

from dataclasses import dataclass

from ortools.sat.python import cp_model

# 质量优先：单空间允许更充分的确定性搜索。墙钟仍负责保护接口资源，只有证明全局
# 最优才允许返回；达到任一上限但未证明最优时统一向上抛出可重试错误。
DEFAULT_SOLVE_TIMEOUT_SECONDS = 20.0
DEFAULT_SOLVE_DETERMINISTIC_TIME = 8.0
# 必须低于生产反向代理的 120 秒读取超时，为序列化、数据库与网络传输预留余量。
LAYOUT_REQUEST_DEADLINE_SECONDS = 105.0


class LayoutSolverError(RuntimeError):
    """布局求解失败；调用方必须向用户展示，不允许静默回退旧求解器。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        room_id: str | None = None,
        retryable: bool = False,
    ) -> None:
        self.code = code
        self.room_id = room_id
        self.retryable = retryable
        super().__init__(message)


@dataclass(frozen=True)
class CpSatPlacementCandidate:
    """一个家具槽位的离散摆放候选。"""

    candidate_id: str
    slot_id: str
    score: int
    area_mm2: int = 0
    requires_candidate_id: str | None = None


def select_layout_candidates(
    candidates: list[CpSatPlacementCandidate],
    conflicts: set[tuple[str, str]],
    *,
    room_id: str,
    required_slot_ids: frozenset[str] = frozenset(),
    dependent_slot_requirements: frozenset[tuple[str, str]] = frozenset(),
    minimum_selected_area_mm2: int = 0,
    timeout_seconds: float = DEFAULT_SOLVE_TIMEOUT_SECONDS,
    deterministic_time: float = DEFAULT_SOLVE_DETERMINISTIC_TIME,
) -> set[str]:
    """选择全局最高分组合，并强制核心槽位与实际占地率达到最低要求。"""

    if not candidates:
        if required_slot_ids:
            raise LayoutSolverError(
                "LAYOUT_SOLVER_INFEASIBLE",
                "当前空间缺少核心家具的合法候选，无法生成完整布局",
                room_id=room_id,
            )
        if minimum_selected_area_mm2 > 0:
            raise LayoutSolverError(
                "LAYOUT_SOLVER_INFEASIBLE",
                "当前空间的家具实际占地率无法达到功能要求",
                room_id=room_id,
            )
        return set()
    if minimum_selected_area_mm2 < 0:
        raise LayoutSolverError(
            "LAYOUT_SOLVER_MODEL_INVALID",
            "家具布局最低占地面积无效",
            room_id=room_id,
        )

    by_id = {candidate.candidate_id: candidate for candidate in candidates}
    if len(by_id) != len(candidates):
        raise LayoutSolverError(
            "LAYOUT_SOLVER_MODEL_INVALID",
            "家具布局候选标识重复，无法生成布局",
            room_id=room_id,
        )

    model = cp_model.CpModel()
    variables = {
        candidate.candidate_id: model.new_bool_var(candidate.candidate_id)
        for candidate in candidates
    }

    candidates_by_slot: dict[str, list[CpSatPlacementCandidate]] = {}
    for candidate in candidates:
        candidates_by_slot.setdefault(candidate.slot_id, []).append(candidate)
    missing_required_slots = required_slot_ids - candidates_by_slot.keys()
    if missing_required_slots:
        raise LayoutSolverError(
            "LAYOUT_SOLVER_INFEASIBLE",
            "当前空间无法完整放置核心家具，请调整户型或门洞后重试",
            room_id=room_id,
        )
    for slot_id, slot_candidates in candidates_by_slot.items():
        slot_variables = [
            variables[candidate.candidate_id] for candidate in slot_candidates
        ]
        if slot_id in required_slot_ids:
            model.add_exactly_one(slot_variables)
        else:
            model.add_at_most_one(slot_variables)

    for candidate in candidates:
        required_id = candidate.requires_candidate_id
        if required_id is None:
            continue
        required_var = variables.get(required_id)
        if required_var is None:
            raise LayoutSolverError(
                "LAYOUT_SOLVER_MODEL_INVALID",
                "家具组合候选缺少锚点，无法生成布局",
                room_id=room_id,
            )
        model.add(variables[candidate.candidate_id] <= required_var)

    # 某些功能组需要双向完整：普通依赖只保证“餐边柜不能脱离餐桌”，这里再保证
    # “选中餐桌时必须同时选中与该餐桌候选匹配的餐边柜”。按具体候选关联，而不是
    # 只检查槽位存在，避免餐桌 A 与餐边柜 B 被错误拼成一个组合。
    for anchor_slot_id, dependent_slot_id in sorted(dependent_slot_requirements):
        anchor_candidates = candidates_by_slot.get(anchor_slot_id, [])
        dependent_candidates = candidates_by_slot.get(dependent_slot_id, [])
        for anchor in anchor_candidates:
            matching_dependents = [
                candidate
                for candidate in dependent_candidates
                if candidate.requires_candidate_id == anchor.candidate_id
            ]
            anchor_var = variables[anchor.candidate_id]
            if not matching_dependents:
                model.add(anchor_var == 0)
                continue
            model.add(
                anchor_var
                <= sum(variables[candidate.candidate_id] for candidate in matching_dependents)
            )

    for first_id, second_id in sorted(conflicts):
        first_var = variables.get(first_id)
        second_var = variables.get(second_id)
        if first_var is None or second_var is None:
            raise LayoutSolverError(
                "LAYOUT_SOLVER_MODEL_INVALID",
                "家具碰撞约束引用了未知候选",
                room_id=room_id,
            )
        model.add(first_var + second_var <= 1)

    if minimum_selected_area_mm2 > 0:
        model.add(
            sum(
                candidate.area_mm2 * variables[candidate.candidate_id]
                for candidate in candidates
            )
            >= minimum_selected_area_mm2
        )

    model.maximize(
        sum(
            candidate.score * variables[candidate.candidate_id]
            for candidate in candidates
        )
    )
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = timeout_seconds
    solver.parameters.max_deterministic_time = deterministic_time
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = 0
    status = solver.solve(model)

    if status in {cp_model.UNKNOWN, cp_model.FEASIBLE}:
        raise LayoutSolverError(
            "LAYOUT_SOLVER_TIMEOUT",
            "家具布局未能在时限内证明最优，请稍后重试",
            room_id=room_id,
            retryable=True,
        )
    if status == cp_model.INFEASIBLE:
        raise LayoutSolverError(
            "LAYOUT_SOLVER_INFEASIBLE",
            "当前空间无法生成满足通道和碰撞约束的家具布局",
            room_id=room_id,
        )
    if status == cp_model.MODEL_INVALID:
        raise LayoutSolverError(
            "LAYOUT_SOLVER_MODEL_INVALID",
            "家具布局约束无效，暂时无法生成布局",
            room_id=room_id,
        )
    if status != cp_model.OPTIMAL:
        raise LayoutSolverError(
            "LAYOUT_SOLVER_FAILED",
            "家具布局计算失败，请稍后重试",
            room_id=room_id,
            retryable=True,
        )

    return {
        candidate.candidate_id
        for candidate in candidates
        if solver.boolean_value(variables[candidate.candidate_id])
    }
