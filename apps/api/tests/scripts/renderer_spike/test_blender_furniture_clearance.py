"""Pure-math tests for furniture clearance helpers (no Blender runtime)."""

from __future__ import annotations

from dataclasses import dataclass

from scripts.renderer_spike import blender_driver as bd


@dataclass
class V:
    x: float
    y: float
    z: float

    def __add__(self, other: V) -> V:
        return V(self.x + other.x, self.y + other.y, self.z + other.z)

    def __sub__(self, other: V) -> V:
        return V(self.x - other.x, self.y - other.y, self.z - other.z)

    def __mul__(self, scalar: float) -> V:
        return V(self.x * scalar, self.y * scalar, self.z * scalar)

    def __rmul__(self, scalar: float) -> V:
        return self * scalar

    def __getitem__(self, idx: int) -> float:
        return (self.x, self.y, self.z)[idx]


def test_aabb_overlap_respects_gap() -> None:
    a_lo, a_hi = V(0, 0, 0), V(1, 1, 1)
    b_lo, b_hi = V(1.09, 0, 0), V(2, 1, 1)
    assert not bd._aabb_overlap(a_lo, a_hi, b_lo, b_hi, gap=0.04)
    touch_lo, touch_hi = V(0.5, 0, 0), V(1.5, 1, 1)
    assert bd._aabb_overlap(a_lo, a_hi, touch_lo, touch_hi, gap=0.0)


def test_clip_aabb_from_wall_keeps_room_side() -> None:
    # Proxy slot overlaps thin wall on -X; furniture center is in room (+X).
    lo, hi = V(-0.2, 0, 0), V(2.0, 1.0, 1.0)
    center = V(0.9, 0.5, 0.5)
    wlo, whi = V(-0.15, 0, 0), V(0.0, 2.8, 0.12)
    out_lo, out_hi = bd._clip_aabb_from_wall(lo, hi, center, wlo, whi, gap=0.04)
    assert out_lo.x >= whi.x + 0.04 - 1e-6
    assert out_hi.x > out_lo.x


def test_clip_aabb_away_from_neighbor() -> None:
    lo, hi = V(0, 0, 0), V(1.2, 0.5, 1.0)
    center = V(0.6, 0.25, 0.5)
    olo, ohi = V(0.4, 0, 0.2), V(1.4, 0.9, 0.8)
    ocenter = (olo + ohi) * 0.5
    out_lo, out_hi = bd._clip_aabb_away_from(
        lo, hi, center, olo, ohi, ocenter, gap=0.04
    )
    assert not bd._aabb_overlap(out_lo, out_hi, olo, ohi, gap=0.04)


def test_aabb_hits_obstacles() -> None:
    lo, hi = V(0, 0, 0), V(1, 1, 1)
    obstacles = [(V(0.5, 0, 0), V(1.5, 1, 1))]
    assert bd._aabb_hits_obstacles(lo, hi, obstacles, gap=0.02)
