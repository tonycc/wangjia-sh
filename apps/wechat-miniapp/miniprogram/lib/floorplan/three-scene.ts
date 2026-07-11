import type { ThreeGeometry, ThreeMaterial, ThreeNamespace, ThreeObject } from "threejs-miniprogram";
import type { StructureSnapshot } from "../../services/api";
import type { GeometryBounds, Point2D } from "./geometry";
import { buildGeometryBounds, expandBounds, toBounds, toSegments } from "./geometry";
import {
  getNumber,
  getRecord,
  getRecordList,
  getString,
  toInterval,
  toOpeningPoints,
  toRoomPoints,
  toStructureElementPoints,
  toWallPoints,
} from "./parse";
import { formatAreaText } from "./plan-view";

export type ThreeFloor = {
  areaText: string;
  id: string;
  name: string;
  points: Point2D[];
  roomId: string;
};

export type ThreeWall = {
  bottom: number;
  id: string;
  p0: Point2D;
  p1: Point2D;
  top: number;
};

export type ThreeOpening = ThreeWall & {
  kind: string;
};

export type ThreeElement = {
  bottom: number;
  id: string;
  kind: string;
  points: Point2D[];
  top: number;
};

export type ThreeSceneData = {
  bounds: GeometryBounds;
  elements: ThreeElement[];
  floors: ThreeFloor[];
  openings: ThreeOpening[];
  walls: ThreeWall[];
};

export type StructureModel = {
  geometries: ThreeGeometry[];
  materials: ThreeMaterial[];
  modelGroup: ThreeObject;
};

export const THREE_CAMERA_WIDTH = 6.8;
export const THREE_CAMERA_HEIGHT = 5.2;
const THREE_FLOOR_THICKNESS = 0.035;
const THREE_WALL_THICKNESS = 0.07;

export function toThreeSceneData(structureSnapshot: StructureSnapshot): ThreeSceneData | null {
  const sourceRooms = getRecordList(structureSnapshot.rooms);
  const sourceWalls = getRecordList(structureSnapshot.walls);
  const sourceOpenings = getRecordList(structureSnapshot.openings);
  const sourceElements = getRecordList(structureSnapshot.element_mesh_summary);
  const bounds = buildGeometryBounds([
    ...sourceRooms.map(toRoomPoints),
    ...sourceWalls.map(toWallPoints),
    ...sourceOpenings.map(toOpeningPoints),
    ...sourceElements.map(toStructureElementPoints),
  ]);

  if (!bounds) {
    return null;
  }

  const floors = sourceRooms
    .map((room, index): ThreeFloor | null => {
      const points = toRoomPoints(room);

      if (points.length < 3) {
        return null;
      }

      const roomId = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
      return {
        areaText: formatAreaText(
          getNumber(room.area) ??
            getNumber(room.areaSquareMeters) ??
            getNumber(room.area_square_meters),
        ),
        id: `${roomId}-floor`,
        name: getString(room.name) || getString(room.roomName) || "未命名空间",
        points,
        roomId,
      };
    })
    .filter((floor): floor is ThreeFloor => floor !== null);

  const walls: ThreeWall[] = [];
  const seenWallLocations = new Set<string>();
  for (const wall of sourceWalls) {
    const location = getRecord(wall.location);
    const locationKey = location ? JSON.stringify(location) : "";

    if (!location || seenWallLocations.has(locationKey)) {
      continue;
    }
    seenWallLocations.add(locationKey);

    const interval = toInterval(wall);
    const wallId = getString(wall.wallId) || getString(wall.id) || `wall-${walls.length + 1}`;
    for (const [index, segment] of toSegments(toWallPoints(wall)).entries()) {
      walls.push({
        bottom: interval.bottom,
        id: `${wallId}-${index}`,
        p0: segment.p0,
        p1: segment.p1,
        top: interval.top,
      });
    }
  }

  const openings: ThreeOpening[] = [];
  for (const opening of sourceOpenings) {
    const openingId = getString(opening.holeId) || getString(opening.id) ||
      `opening-${openings.length + 1}`;
    const kind = getString(opening.type) || getString(opening.tp) || "opening";
    const interval = toInterval(opening);
    for (const [index, segment] of toSegments(toOpeningPoints(opening)).entries()) {
      openings.push({
        bottom: interval.bottom,
        id: `${openingId}-${index}`,
        kind,
        p0: segment.p0,
        p1: segment.p1,
        top: interval.top,
      });
    }
  }

  const elements = sourceElements
    .map((element, index): ThreeElement | null => {
      const points = toStructureElementPoints(element);

      if (points.length < 3) {
        return null;
      }

      const interval = toInterval(element);
      const kind = getString(element.type) || getString(element.elementType) ||
        getString(element.tp) || "element";
      return {
        bottom: interval.bottom,
        id: getString(element.elementId) || getString(element.id) || `element-${index + 1}`,
        kind,
        points,
        top: interval.top,
      };
    })
    .filter((element): element is ThreeElement => element !== null);

  return {
    bounds: expandBounds(bounds),
    elements,
    floors,
    openings,
    walls,
  };
}

function getThreeWorldScale(bounds: GeometryBounds): number {
  const width = Math.max(bounds.maxX - bounds.minX, 1);
  const height = Math.max(bounds.maxY - bounds.minY, 1);
  return 5.2 / Math.max(width, height);
}

function getThreeDefaultTop(bounds: GeometryBounds): number {
  const width = Math.max(bounds.maxX - bounds.minX, 1);
  const height = Math.max(bounds.maxY - bounds.minY, 1);
  return Math.max(width, height) * 0.28;
}

function toThreePoint(point: Point2D, bounds: GeometryBounds, scale: number): { x: number; z: number } {
  const centerX = (bounds.minX + bounds.maxX) / 2;
  const centerY = (bounds.minY + bounds.maxY) / 2;
  // 世界 y 向北、three.js z 朝向相机:取反使俯视朝向与 2D 户型图(北朝上)一致
  return {
    x: (point.x - centerX) * scale,
    z: (centerY - point.y) * scale,
  };
}

function toThreeHeight(value: number, scale: number): number {
  return Math.max(0, value * scale);
}

function toThreeElementBox(points: Point2D[], bounds: GeometryBounds, scale: number): GeometryBounds | null {
  const rawBounds = toBounds(points);

  if (!rawBounds) {
    return null;
  }

  const min = toThreePoint({ x: rawBounds.minX, y: rawBounds.minY }, bounds, scale);
  const max = toThreePoint({ x: rawBounds.maxX, y: rawBounds.maxY }, bounds, scale);
  return {
    maxX: Math.max(min.x, max.x),
    maxY: Math.max(min.z, max.z),
    minX: Math.min(min.x, max.x),
    minY: Math.min(min.z, max.z),
  };
}

// 构建 3D 结构模型组，并返回其中创建的全部 geometry/material，供调用方在重建或销毁时统一 dispose。
export function buildStructureModelGroup(
  THREE: ThreeNamespace,
  sceneData: ThreeSceneData,
): StructureModel {
  const geometries: ThreeGeometry[] = [];
  const materials: ThreeMaterial[] = [];
  const trackGeometry = (geometry: ThreeGeometry): ThreeGeometry => {
    geometries.push(geometry);
    return geometry;
  };
  const trackMaterial = (material: ThreeMaterial): ThreeMaterial => {
    materials.push(material);
    return material;
  };

  const modelGroup = new THREE.Group();
  const worldScale = getThreeWorldScale(sceneData.bounds);
  const defaultTop = getThreeDefaultTop(sceneData.bounds);
  const floorMaterial = trackMaterial(new THREE.MeshLambertMaterial({
    color: 0xfffbf2,
    side: THREE.DoubleSide,
  }));
  const wallMaterial = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x58605a }));
  const edgeMaterial = trackMaterial(new THREE.LineBasicMaterial({ color: 0x323833 }));
  const doorMaterial = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xe6aa58 }));
  const windowMaterial = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x75bde8 }));
  const elementMaterial = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x7f8980 }));
  const beamMaterial = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xd8923f }));
  const floorHoleMaterial = trackMaterial(new THREE.MeshBasicMaterial({
    color: 0xffffff,
    opacity: 0.54,
    transparent: true,
  }));

  const addEdges = (geometry: ThreeGeometry, target: ThreeObject) => {
    const edges = new THREE.LineSegments(
      trackGeometry(new THREE.EdgesGeometry(geometry)),
      edgeMaterial,
    );
    edges.position.set(target.position.x, target.position.y, target.position.z);
    edges.rotation.set(target.rotation.x, target.rotation.y, target.rotation.z);
    modelGroup.add(edges);
  };

  const addSegmentBox = (
    segment: ThreeWall,
    material: ThreeMaterial,
    thickness: number,
    fallbackTop: number,
  ) => {
    const start = toThreePoint(segment.p0, sceneData.bounds, worldScale);
    const end = toThreePoint(segment.p1, sceneData.bounds, worldScale);
    const deltaX = end.x - start.x;
    const deltaZ = end.z - start.z;
    const length = Math.max(Math.sqrt(deltaX * deltaX + deltaZ * deltaZ), 0.02);
    const rawTop = segment.top > segment.bottom ? segment.top : fallbackTop;
    const bottom = toThreeHeight(segment.bottom, worldScale);
    const height = Math.max(toThreeHeight(rawTop - segment.bottom, worldScale), 0.08);
    const geometry = trackGeometry(new THREE.BoxGeometry(length, height, thickness));
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set((start.x + end.x) / 2, bottom + height / 2, (start.z + end.z) / 2);
    mesh.rotation.set(0, -Math.atan2(deltaZ, deltaX), 0);
    modelGroup.add(mesh);
    addEdges(geometry, mesh);
  };

  for (const floor of sceneData.floors) {
    const firstPoint = floor.points[0];

    if (!firstPoint) {
      continue;
    }

    const firstWorldPoint = toThreePoint(firstPoint, sceneData.bounds, worldScale);
    const shape = new THREE.Shape();
    shape.moveTo(firstWorldPoint.x, firstWorldPoint.z);
    for (const point of floor.points.slice(1)) {
      const worldPoint = toThreePoint(point, sceneData.bounds, worldScale);
      shape.lineTo(worldPoint.x, worldPoint.z);
    }
    shape.lineTo(firstWorldPoint.x, firstWorldPoint.z);

    const geometry = trackGeometry(new THREE.ShapeGeometry(shape));
    const floorMesh = new THREE.Mesh(geometry, floorMaterial);
    floorMesh.rotation.set(-Math.PI / 2, 0, 0);
    floorMesh.position.set(0, THREE_FLOOR_THICKNESS, 0);
    floorMesh.userData = { roomId: floor.roomId };
    modelGroup.add(floorMesh);
  }

  for (const wall of sceneData.walls) {
    addSegmentBox(wall, wallMaterial, THREE_WALL_THICKNESS, defaultTop);
  }

  for (const opening of sceneData.openings) {
    addSegmentBox(
      opening,
      opening.kind === "window" ? windowMaterial : doorMaterial,
      THREE_WALL_THICKNESS * 1.4,
      defaultTop * 0.78,
    );
  }

  for (const element of sceneData.elements) {
    const box = toThreeElementBox(element.points, sceneData.bounds, worldScale);

    if (!box) {
      continue;
    }

    const width = Math.max(box.maxX - box.minX, 0.06);
    const depth = Math.max(box.maxY - box.minY, 0.06);
    const isFloorHole = element.kind === "floorHole";
    const rawTop = element.top > element.bottom ? element.top : defaultTop;
    const height = isFloorHole
      ? THREE_FLOOR_THICKNESS
      : Math.max(toThreeHeight(rawTop - element.bottom, worldScale), 0.12);
    const geometry = trackGeometry(new THREE.BoxGeometry(width, height, depth));
    const material = isFloorHole
      ? floorHoleMaterial
      : element.kind === "beam"
        ? beamMaterial
        : elementMaterial;
    const mesh = new THREE.Mesh(geometry, material);
    const bottom = isFloorHole ? THREE_FLOOR_THICKNESS * 1.6 : toThreeHeight(element.bottom, worldScale);
    mesh.position.set((box.minX + box.maxX) / 2, bottom + height / 2, (box.minY + box.maxY) / 2);
    modelGroup.add(mesh);
    addEdges(geometry, mesh);
  }

  return { geometries, materials, modelGroup };
}
