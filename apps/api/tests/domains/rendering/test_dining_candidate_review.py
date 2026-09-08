"""005 独立审查回归：实际餐组候选截断必须保留最少座位方案。"""

from collections import Counter

import pytest

from app.domains.rendering import furniture_layout as layout_module
from tests.domains.rendering.test_dining_layout import _descriptor, _room, _solve


def _signature(candidate):
    """比较交给 CP-SAT 的成员身份、姿态和净空，不只比较候选数量。"""
    return (
        candidate.option,
        candidate.item.to_dict(),
        [member.to_dict() for member in candidate.dining_members],
        candidate.footprint.wkb,
        candidate.use_clearance.wkb,
    )


@pytest.mark.parametrize("min_seats", [2, 3])
def test_actual_finalize_preserves_minimum_seats_under_candidate_pressure(monkeypatch, min_seats):
    room = _room(8000, 6000, combined=True)
    descriptor = _descriptor(min_seats=min_seats)
    finalize = layout_module._finalize_slot_candidates
    captured = []

    def observe(slot, drafts, **kwargs):
        result = finalize(slot, drafts, **kwargs)
        if slot.required_category == "dining_table":
            captured.append((slot, list(drafts), kwargs, result))
        return result

    # 仅观察；保留实际候选生成、座位几何、finalize、冲突检查和 CP-SAT 求解。
    monkeypatch.setattr(layout_module, "_finalize_slot_candidates", observe)
    layout = _solve(room, descriptor)
    assert len(captured) == 1
    slot, drafts, kwargs, finalized = captured[0]
    limit = layout_module._CP_MAX_ANCHOR_CANDIDATES
    before = Counter(len(draft.dining_members) for draft in drafts)
    after = Counter(len(candidate.dining_members) for candidate in finalized)

    # 确认此夹具实际触发旧缺陷，避免少于上限的输入让测试空通过。
    assert len(drafts) > limit
    assert min(before) == descriptor.geometry.min_seats
    legacy_top = sorted(drafts, key=lambda draft: -draft.score)[:limit]
    assert all(len(draft.dining_members) > min_seats for draft in legacy_top)

    assert 0 < len(finalized) <= limit
    assert set(after) == set(before), (before, after)
    assert after[min_seats] > 0
    assert after[max(before)] > 0
    assert len({candidate.option.candidate_id for candidate in finalized}) == len(finalized)
    for candidate in finalized:
        assert all(member.parent_slot_id == slot.slot_id for member in candidate.dining_members)
        assert all(
            member.group_id == candidate.item.group_id for member in candidate.dining_members
        )
        assert len({member.seat_index for member in candidate.dining_members}) == len(
            candidate.dining_members
        )

    # 候选输入顺序不改变保留下来的成员、几何、分数或稳定 candidate ID。
    reversed_result = finalize(slot, list(reversed(drafts)), **kwargs)
    assert [_signature(candidate) for candidate in reversed_result] == [
        _signature(candidate) for candidate in finalized
    ]
    assert sum(item.required_category == "dining_table" for item in layout.items) == 1
    assert sum(item.required_category == "dining_chair" for item in layout.items) >= min_seats
