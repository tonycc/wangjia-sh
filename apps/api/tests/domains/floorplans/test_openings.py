import pytest

from app.domains.floorplans.openings import normalize_opening_kind


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"tp": "Window"}, "window"),
        ({"type": "FloorWindow"}, "window"),
        ({"elementType": "bay_window_v2"}, "window"),
        ({"windowType": 7}, "window"),
        ({"tp": "Door"}, "door"),
        ({"type": "SlidingDoor"}, "door"),
        ({"doorType": 4}, "door"),
        ({"tp": "Opening"}, "opening"),
        ({"type": "WallOpeningV2"}, "opening"),
        ({"elementType": "PassageOpening"}, "opening"),
        ({"tp": "墙体开口"}, "opening"),
        ({"tp": "PocketPortal"}, None),
        ({"tp": "pillar"}, None),
    ],
)
def test_normalize_opening_kind_covers_supplier_variants(
    payload: dict,
    expected: str | None,
) -> None:
    assert normalize_opening_kind(payload) == expected
