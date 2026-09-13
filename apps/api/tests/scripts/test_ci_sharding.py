from dataclasses import dataclass

import pytest

from tests.ci_sharding import select_shard, shard_for_nodeid, shard_settings


@dataclass(frozen=True)
class Item:
    nodeid: str


def test_shard_for_nodeid_is_stable_and_in_range() -> None:
    nodeid = "tests/domains/test_example.py::test_case[value]"

    assert shard_for_nodeid(nodeid, 4) == shard_for_nodeid(nodeid, 4)
    assert 0 <= shard_for_nodeid(nodeid, 4) < 4


def test_all_items_are_selected_exactly_once() -> None:
    items = [Item(f"tests/test_example.py::test_case[{index}]") for index in range(100)]

    selected_nodeids = [
        item.nodeid
        for shard_index in range(4)
        for item in select_shard(items, shard_index, 4)[0]
    ]

    assert sorted(selected_nodeids) == sorted(item.nodeid for item in items)
    assert len(selected_nodeids) == len(set(selected_nodeids))


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        ({}, None),
        ({"PYTEST_SHARD_INDEX": "0", "PYTEST_SHARD_TOTAL": "4"}, (0, 4)),
        ({"PYTEST_SHARD_INDEX": "3", "PYTEST_SHARD_TOTAL": "4"}, (3, 4)),
    ],
)
def test_shard_settings_accepts_valid_configuration(
    environ: dict[str, str], expected: tuple[int, int] | None
) -> None:
    assert shard_settings(environ) == expected


@pytest.mark.parametrize(
    "environ",
    [
        {"PYTEST_SHARD_INDEX": "0"},
        {"PYTEST_SHARD_TOTAL": "4"},
        {"PYTEST_SHARD_INDEX": "four", "PYTEST_SHARD_TOTAL": "4"},
        {"PYTEST_SHARD_INDEX": "0", "PYTEST_SHARD_TOTAL": "0"},
        {"PYTEST_SHARD_INDEX": "4", "PYTEST_SHARD_TOTAL": "4"},
        {"PYTEST_SHARD_INDEX": "-1", "PYTEST_SHARD_TOTAL": "4"},
    ],
)
def test_shard_settings_rejects_invalid_configuration(environ: dict[str, str]) -> None:
    with pytest.raises(pytest.UsageError):
        shard_settings(environ)
