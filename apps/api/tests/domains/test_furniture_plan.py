from app.domains.rendering.control_maps import OpeningGeometry, Point2D, RoomGeometry
from app.domains.rendering.furniture_plan import build_room_furniture_plan


def _room() -> RoomGeometry:
    return RoomGeometry(
        id="843",
        name="未命名",
        room_type="未命名",
        area=35.0,
        polygon=[Point2D(0, 0), Point2D(5000, 0), Point2D(5000, 3000), Point2D(0, 3000)],
    )


def _window() -> OpeningGeometry:
    return OpeningGeometry(
        id="w", kind="window", points=[Point2D(0, 1000), Point2D(0, 2000)], host_ids=[]
    )


def _door() -> OpeningGeometry:
    return OpeningGeometry(
        id="d", kind="door", points=[Point2D(2000, 3000), Point2D(2600, 3000)], host_ids=[]
    )


def test_children_room_catalog_and_window_anchoring() -> None:
    plan = build_room_furniture_plan("儿童房", _room(), [_window(), _door()])
    text = plan.to_prompt_text()
    assert "儿童床" in text and "书桌" in text and "衣柜" in text  # catalog
    assert "书桌紧靠窗户" in text  # desk anchored to window (spike-proven)
    assert "远离窗户" in text  # bed away from window
    assert "房门口留出通道" in text  # door note


def test_no_window_falls_back_to_wall() -> None:
    plan = build_room_furniture_plan("书房", _room(), [])
    text = plan.to_prompt_text()
    assert "靠窗" not in text  # no window → no "靠窗"
    assert "书桌靠墙摆放" in text


def test_deterministic_same_input_same_text() -> None:
    a = build_room_furniture_plan("主卧", _room(), [_window()])
    b = build_room_furniture_plan("主卧", _room(), [_window()])
    assert a.to_prompt_text() == b.to_prompt_text()


def test_unknown_room_uses_default() -> None:
    plan = build_room_furniture_plan("某未知房间", _room(), [])
    assert plan.to_prompt_text()  # non-empty default


def test_notch_window_of_neighbor_room_is_not_treated_as_room_window() -> None:
    # L 形书房:凹口内是邻室,其窗端点落在书房 bbox 内——旧 bbox 判定会误判 has_window,
    # 书桌被错误地"紧靠窗户摆放";贴边判定应排除
    room = RoomGeometry(
        id="L", name="书房", room_type="书房", area=27.0,
        polygon=[
            Point2D(0, 0), Point2D(6000, 0), Point2D(6000, 3000),
            Point2D(3000, 3000), Point2D(3000, 6000), Point2D(0, 6000),
        ],
    )
    neighbor_window = OpeningGeometry(
        id="w9", kind="window", points=[Point2D(4500, 4500), Point2D(5500, 4500)], host_ids=[]
    )
    plan = build_room_furniture_plan("书房", room, [neighbor_window])
    text = plan.to_prompt_text()
    assert "书桌靠墙摆放" in text
    assert "靠窗" not in text
