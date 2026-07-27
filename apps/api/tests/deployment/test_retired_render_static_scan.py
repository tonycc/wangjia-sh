import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SCANNER = ROOT / "scripts/check-ai-render-retired-paths.mjs"
ALLOWLIST = ROOT / "scripts/ai-render-retired-path-allowlist.json"


def _run_scanner(
    root: Path = ROOT,
    files_from: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    command = [
        "node",
        str(SCANNER),
        "--root",
        str(root),
        "--allowlist",
        str(ALLOWLIST),
    ]
    if files_from is not None:
        command.extend(["--files-from", str(files_from)])
    return subprocess.run(command, text=True, capture_output=True, check=False)


def test_current_repository_has_no_unexplained_retired_render_paths() -> None:
    result = _run_scanner()

    assert result.returncode == 0, result.stderr
    assert "retired-path scan passed" in result.stdout


def test_static_scan_fails_closed_for_retired_runtime_identifier(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime.py"
    runtime.write_text("request = control_image_bytes\n", encoding="utf-8")
    files = tmp_path / "files.txt"
    files.write_text("runtime.py\n", encoding="utf-8")

    result = _run_scanner(tmp_path, files)

    assert result.returncode != 0
    assert "runtime.py:1" in result.stderr
    assert "single_control_image" in result.stderr


def test_static_scan_fails_closed_for_high_confidence_secret(tmp_path: Path) -> None:
    runtime = tmp_path / "settings.env"
    runtime.write_text(
        f"PROVIDER_KEY={'sk-' + 'a' * 40}\n",
        encoding="utf-8",
    )
    files = tmp_path / "files.txt"
    files.write_text("settings.env\n", encoding="utf-8")

    result = _run_scanner(tmp_path, files)

    assert result.returncode != 0
    assert "secret_material" in result.stderr
