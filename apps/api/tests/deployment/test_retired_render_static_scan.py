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


def test_static_scan_allows_blender_mention_in_appearance_fidelity_eval(
    tmp_path: Path,
) -> None:
    eval_script = tmp_path / "apps/api/scripts/run_appearance_fidelity_eval.py"
    eval_script.parent.mkdir(parents=True)
    eval_script.write_text("note = 'real blender derivation is not inlined'\n", encoding="utf-8")
    files = tmp_path / "files.txt"
    files.write_text("apps/api/scripts/run_appearance_fidelity_eval.py\n", encoding="utf-8")

    result = _run_scanner(tmp_path, files)

    assert result.returncode == 0, result.stderr


def test_static_scan_allows_blender_only_in_offline_model_converter(tmp_path: Path) -> None:
    converter = tmp_path / "infra/model-derivation/convert_fbx.py"
    converter.parent.mkdir(parents=True)
    converter.write_text("runtime = 'blender'\n", encoding="utf-8")
    files = tmp_path / "files.txt"
    files.write_text("infra/model-derivation/convert_fbx.py\n", encoding="utf-8")

    result = _run_scanner(tmp_path, files)

    assert result.returncode == 0, result.stderr


def test_static_scan_still_rejects_blender_in_api_image(tmp_path: Path) -> None:
    dockerfile = tmp_path / "apps/api/Dockerfile"
    dockerfile.parent.mkdir(parents=True)
    dockerfile.write_text("RUN install blender\n", encoding="utf-8")
    files = tmp_path / "files.txt"
    files.write_text("apps/api/Dockerfile\n", encoding="utf-8")

    result = _run_scanner(tmp_path, files)

    assert result.returncode != 0
    assert "apps/api/Dockerfile:1" in result.stderr
    assert "blender" in result.stderr
