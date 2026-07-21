
import importlib.util
import json
import sys
from pathlib import Path

import bpy

job_path = Path(sys.argv[-1])
driver_path = Path(sys.argv[-2])
job = json.loads(job_path.read_text(encoding="utf-8"))

spec = importlib.util.spec_from_file_location("blender_driver", str(driver_path))
if spec is None or spec.loader is None:
    raise RuntimeError(f"cannot load blender driver: {driver_path}")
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

print(
    "SPIKE_PENETRATION_DIAG",
    json.dumps(
        {
            "lod_stats": lod_stats,
            "lod_count": len(by_inst),
            "proxy_count": len(proxies),
            "hits": hits,
        },
        ensure_ascii=False,
    ),
)
