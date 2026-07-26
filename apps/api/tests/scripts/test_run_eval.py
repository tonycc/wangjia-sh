"""run_eval 语料选择回归测试。"""

from pathlib import Path

from scripts.run_eval import CORPUS_FIXTURES_DIR, FIXTURES_DIR, fixture_directory


def test_full_tier_defaults_to_frozen_generated_corpus() -> None:
    assert fixture_directory(tier="full") == CORPUS_FIXTURES_DIR


def test_smoke_tier_keeps_top_level_fixtures() -> None:
    assert fixture_directory(tier="smoke") == FIXTURES_DIR


def test_explicit_fixture_directory_overrides_tier_default(tmp_path: Path) -> None:
    assert fixture_directory(tier="full", override=tmp_path) == tmp_path
