"""Offline penetration diagnostic for Blender furniture LOD placement."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

_API = Path(__file__).resolve().parents[2]
if str(_API) not in sys.path:
    sys.path.insert(0, str(_API))

DIAG_SCRIPT = """
import json
import sys
from pathlib import Path

job_path = Path(sys.argv[-1])
driver_path = Path(sys.argv[-2])
job = json.loads(job_path.read_text(encoding="utf-8"))

import bpy

import importlib.util
spec = importlib.util.spec_from_file_location("blender_driver", str(driver_path))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

mod._clear_scene()
glb = Path(job["preview_glb"])
if not glb.is_file():
    glb = Path.cwd() / job["preview_glb"]
imported = mod._import_glb(glb)
mod._tag_objects_from_job(imported, job)
lod_stats = mod._replace_furniture_with_lods(job)

def wb(obj):
    return mod._world_bbox(obj)

walls = [o for o in bpy.data.objects if o.get("spike_kind") == "wall_solid"]
lod_meshes = [o for o in bpy.data.objects if o.get("spike_kind") == "furniture_lod"]
proxies = [o for o in bpy.data.objects if o.get("spike_kind") == "furniture_proxy"]

by_inst: dict[str, list] = {}
for mesh in lod_meshes:
    iid = str(mesh.get("spike_instance_id") or mesh.name)
    by_inst.setdefault(iid, []).append(mesh)

def inst_bbox(meshes):
    return mod._union_world_bbox(meshes)

hits = []
for iid, meshes in by_inst.items():
    lo, hi = inst_bbox(meshes)
    for wall in walls:
        wlo, whi = wb(wall)
        if mod._aabb_overlap(lo, hi, wlo, whi, gap=0.02):
            hits.append({"lod": iid, "vs": "wall", "wall": wall.name})
    for oid, omesh in by_inst.items():
        if oid == iid:
            continue
        olo, ohi = inst_bbox(omesh)
        if mod._aabb_overlap(lo, hi, olo, ohi, gap=0.02):
            hits.append({"lod": iid, "vs": "lod", "other": oid})

print("SPIKE_PENETRATION_DIAG", json.dumps({
    "lod_stats": lod_stats,
    "lod_count": len(by_inst),
    "proxy_count": len(proxies),
    "hits": hits,
}, ensure_ascii=False))
"""


def diagnose(job_path: Path) -> dict:
    from scripts.renderer_spike.blender_adapter import default_tools_blender_bin

    blender = default_tools_blender_bin()
    if blender is None:
        raise SystemExit("Blender not found")
    driver = _API / "scripts" / "renderer_spike" / "blender_driver.py"
    script_path = _API / "scripts" / "renderer_spike" / "_penetration_diag_inline.py"
    script_path.write_text(DIAG_SCRIPT, encoding="utf-8")
    proc = subprocess.run(
        [
            str(blender),
            "--background",
            "--factory-startup",
            "--python",
            str(script_path),
            "--",
            str(driver.resolve()),
            str(job_path.resolve()),
        ],
        cwd=str(_API),
        capture_output=True,
        text=True,
        timeout=120,
    )
    for line in (proc.stdout or "").splitlines():
        if line.startswith("SPIKE_PENETRATION_DIAG"):
            return json.loads(line.split("SPIKE_PENETRATION_DIAG", 1)[1].strip())
    err_tail = (proc.stderr or "")[-2000:]
    out_tail = (proc.stdout or "")[-2000:]
    raise SystemExit(f"diag failed rc={proc.returncode}\n{err_tail}\n{out_tail}")


if __name__ == "__main__":
    job = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if job is None:
        raise SystemExit("usage: penetration_diag.py <job.json>")
    print(json.dumps(diagnose(job), ensure_ascii=False, indent=2))
