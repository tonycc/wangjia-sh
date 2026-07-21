"""Scene renderer adapter factory."""

from __future__ import annotations

from app.core.config import Settings
from app.integrations.scene_renderer.blender import BlenderSceneRendererAdapter
from app.integrations.scene_renderer.fake import FakeSceneRendererAdapter


def build_scene_renderer(settings: Settings):
    mode = getattr(settings, "scene_renderer_mode", "blender")
    if mode == "fake":
        return FakeSceneRendererAdapter()
    return BlenderSceneRendererAdapter(
        blender_path=getattr(settings, "scene_renderer_blender_path", "") or "",
        driver_path=getattr(settings, "scene_renderer_blender_driver_path", None),
    )
