import type {
  ThreeGeometry,
  ThreeMaterial,
  ThreeNamespace,
  ThreeObject,
  ThreeTexture,
} from "threejs-miniprogram";
import type { StructureLayout, StructureSnapshot } from "../../services/api";
import type { GeometryBounds, Point2D, Segment2D } from "./geometry";
import {
  buildGeometryBounds,
  expandBounds,
  pointInPolygon,
  toBounds,
  toSegments,
} from "./geometry";
import {
  getNumber,
  getRecord,
  getRecordList,
  getString,
  toOpeningHostIds,
  toOpeningKind as toCanonicalOpeningKind,
  toOpeningPoints,
  toOpeningVerticalRange,
  toRoomPoints,
  toStructureElementPoints,
  toWallPoints,
} from "./parse";
import { formatAreaText, isAcRoomName } from "./plan-view";

// ---------- 数据层类型 ----------

export type ThreeFloor = {
  areaText: string;
  color: number;
  id: string;
  name: string;
  points: Point2D[];
  roomId: string;
};

export type WallOpeningKind = "door" | "slide" | "window" | "balcony" | "bay" | "pass";

// 归属到墙上的洞口:t0/t1 为沿墙轴(自 p0 起)的距离,z 区间为洞的竖向范围,单位均 mm
export type ThreeWallOpening = {
  bottom: number;
  exterior: boolean; // 门:一侧户外(入户门,深色门扇)
  id: string;
  kind: WallOpeningKind;
  outwardSign: 1 | -1; // 飘窗凸出方向:相对墙轴左法线的正负
  t0: number;
  t1: number;
  top: number;
};

export type ThreeWall = {
  bottom: number;
  id: string;
  /** 结构快照原始墙 ID（不含段后缀），供 compiler 影子对账 */
  sourceId: string;
  openings: ThreeWallOpening[];
  p0: Point2D;
  p1: Point2D;
  thickness: number;
  top: number;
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
  walls: ThreeWall[];
};

export const THREE_CAMERA_WIDTH = 6.2;
export const THREE_CAMERA_HEIGHT = 4.8;
const THREE_FLOOR_THICKNESS = 0.035;
// 木纹贴图物理平铺尺寸:每 FLOOR_TILE_MM 重复一次,跨户型保持板材观感一致(见 repeat 计算)
const FLOOR_TILE_MM = 1150;

const DEFAULT_WALL_THICKNESS_MM = 240;
const DEFAULT_WALL_TOP_MM = 2800;
// 酷家乐 doorType=4 为推拉门、windowType=2 为飘窗(与 2D 视图同口径)
const SLIDE_DOOR_TYPE = 4;
const BAY_WINDOW_TYPE = 2;
const BAY_DEPTH_MM = 600;
const BAY_SILL_TOP_MM = 900;
// 洞口归属墙的几何容差
const HOST_MATCH_SLACK_MM = 80;
const MIN_WALL_CHUNK_MM = 40;

// ---------- 世界坐标语义判定(与 2D 视图同规则,坐标系为 mm) ----------

type WorldShape = Point2D[];

function shapeHit(point: Point2D, shapes: WorldShape[]): boolean {
  return shapes.some((shape) => pointInPolygon(point, shape));
}

function sideProbes(segment: Segment2D, offset: number): [Point2D, Point2D] | null {
  const deltaX = segment.p1.x - segment.p0.x;
  const deltaY = segment.p1.y - segment.p0.y;
  const length = Math.sqrt(deltaX * deltaX + deltaY * deltaY);

  if (length < 1) {
    return null;
  }

  const perpX = (-deltaY / length) * offset;
  const perpY = (deltaX / length) * offset;
  const midX = (segment.p0.x + segment.p1.x) / 2;
  const midY = (segment.p0.y + segment.p1.y) / 2;
  return [
    { x: midX + perpX, y: midY + perpY },
    { x: midX - perpX, y: midY - perpY },
  ];
}

// 空调机位围墙:一侧在 AC 空间内、另一侧不属于任何室内房间 → 机位整体不入模
function isAcEnclosureWall(
  segment: Segment2D,
  thickness: number,
  roomShapes: WorldShape[],
  acShapes: WorldShape[],
): boolean {
  if (acShapes.length === 0) {
    return false;
  }

  const probes = sideProbes(segment, thickness / 2 + 100);

  if (!probes) {
    return false;
  }

  const [plus, minus] = probes;
  const plusInAc = shapeHit(plus, acShapes);
  const minusInAc = shapeHit(minus, acShapes);
  const plusInRoom = shapeHit(plus, roomShapes);
  const minusInRoom = shapeHit(minus, roomShapes);
  return (plusInAc && !minusInRoom) || (minusInAc && !plusInRoom);
}

function isAcOpeningSpan(
  span: Segment2D,
  thickness: number,
  acShapes: WorldShape[],
): boolean {
  if (acShapes.length === 0) {
    return false;
  }

  const probes = sideProbes(span, thickness / 2 + 100);
  return probes !== null && (shapeHit(probes[0], acShapes) || shapeHit(probes[1], acShapes));
}

// 飘窗凸出方向:朝不在任何室内房间的一侧。返回符号相对墙轴(p0→p1)的世界左法线:
// +1 = 左法线侧,-1 = 右法线侧
function bayOutwardSignForWall(
  wall: { p0: Point2D; p1: Point2D },
  tMid: number,
  roomShapes: WorldShape[],
): 1 | -1 {
  const length = wallLength(wall);

  if (length < 1) {
    return 1;
  }

  const axisX = (wall.p1.x - wall.p0.x) / length;
  const axisY = (wall.p1.y - wall.p0.y) / length;
  const probe = BAY_DEPTH_MM * 0.6;
  const midX = wall.p0.x + axisX * tMid;
  const midY = wall.p0.y + axisY * tMid;
  const plus = { x: midX - axisY * probe, y: midY + axisX * probe };
  const minus = { x: midX + axisY * probe, y: midY - axisX * probe };
  return shapeHit(plus, roomShapes) && !shapeHit(minus, roomShapes) ? -1 : 1;
}

// ---------- 数据组装 ----------

function roomDisplayName(room: Record<string, unknown>): string {
  return getString(room.name) || getString(room.roomName);
}

// 地板底色:按空间名称归类,与 2D 视图色系呼应。
// 地板用不受光材质(所见即所得),避免顶光直射过曝洗白
function toFloorColor(name: string): number {
  if (/卧|儿童|榻榻米/.test(name)) {
    return 0xf0dfc8;
  }
  if (/卫|浴|洗手/.test(name)) {
    return 0xd6e6ee;
  }
  if (/厨/.test(name)) {
    return 0xf0dad5;
  }
  if (/阳台/.test(name)) {
    return 0xdeead2;
  }
  if (/书|办公/.test(name)) {
    return 0xdde1f0;
  }
  return 0xece1c8;
}

// 洞口平面跨度:取两两距离最远的点对(segmentInfos 立面轮廓的平面投影)
function toOpeningSpan(points: Point2D[]): Segment2D | null {
  let best: Segment2D | null = null;
  let bestDistance = 0;

  for (let i = 0; i < points.length; i += 1) {
    for (let j = i + 1; j < points.length; j += 1) {
      const deltaX = points[j].x - points[i].x;
      const deltaY = points[j].y - points[i].y;
      const distance = deltaX * deltaX + deltaY * deltaY;
      if (distance > bestDistance) {
        bestDistance = distance;
        best = { p0: points[i], p1: points[j] };
      }
    }
  }

  return bestDistance >= 80 * 80 ? best : null;
}

function toOpeningKind(opening: Record<string, unknown>): WallOpeningKind {
  const kind = toCanonicalOpeningKind(opening);
  if (kind === "door") {
    return getNumber(opening.doorType) === SLIDE_DOOR_TYPE ? "slide" : "door";
  }
  if (kind === "window") {
    return getNumber(opening.windowType) === BAY_WINDOW_TYPE ? "bay" : "window";
  }
  return "pass";
}

// 点到墙轴的投影参数与距离(mm)
function projectToWall(point: Point2D, wall: { p0: Point2D; p1: Point2D }): {
  distance: number;
  t: number;
} {
  const axisX = wall.p1.x - wall.p0.x;
  const axisY = wall.p1.y - wall.p0.y;
  const lengthSq = axisX * axisX + axisY * axisY;

  if (lengthSq < 1) {
    return { distance: Number.POSITIVE_INFINITY, t: 0 };
  }

  const relX = point.x - wall.p0.x;
  const relY = point.y - wall.p0.y;
  const t = (relX * axisX + relY * axisY) / lengthSq;
  const projX = wall.p0.x + axisX * t;
  const projY = wall.p0.y + axisY * t;
  const length = Math.sqrt(lengthSq);
  return {
    distance: Math.hypot(point.x - projX, point.y - projY),
    t: t * length,
  };
}

function wallLength(wall: { p0: Point2D; p1: Point2D }): number {
  return Math.hypot(wall.p1.x - wall.p0.x, wall.p1.y - wall.p0.y);
}

// 洞口归属:优先 host id 匹配,失败时按几何(中点贴近墙轴且投影落在墙段内)
function attachOpeningToWall(
  opening: Record<string, unknown>,
  span: Segment2D,
  walls: ThreeWall[],
  wallIndexById: Map<string, number>,
): ThreeWall | null {
  const hostId = toOpeningHostIds(opening)[0];
  const hosted = hostId ? walls[wallIndexById.get(hostId) ?? -1] : undefined;

  if (hosted) {
    return hosted;
  }

  const mid = { x: (span.p0.x + span.p1.x) / 2, y: (span.p0.y + span.p1.y) / 2 };
  let best: ThreeWall | null = null;
  let bestDistance = Number.POSITIVE_INFINITY;
  for (const wall of walls) {
    const { distance, t } = projectToWall(mid, wall);
    if (
      distance < wall.thickness / 2 + HOST_MATCH_SLACK_MM &&
      t > -HOST_MATCH_SLACK_MM &&
      t < wallLength(wall) + HOST_MATCH_SLACK_MM &&
      distance < bestDistance
    ) {
      bestDistance = distance;
      best = wall;
    }
  }
  return best;
}

export function toThreeSceneData(
  structureSnapshot: StructureSnapshot,
  focusRoomId?: string,
): ThreeSceneData | null {
  const sourceRooms = getRecordList(structureSnapshot.rooms);
  const sourceWalls = getRecordList(structureSnapshot.walls);
  const sourceOpenings = getRecordList(structureSnapshot.openings);
  const sourceElements = getRecordList(structureSnapshot.element_mesh_summary);

  // 聚焦单空间:只渲染该空间的地板/贴边墙体/家具(与 2D 聚焦视图同口径);
  // roomShapes 等分类集合始终用全量房间,保证门窗/阳台/AC 判定不失真
  let focusShape: WorldShape | null = null;
  if (focusRoomId) {
    for (const [index, room] of sourceRooms.entries()) {
      const id = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
      if (id === focusRoomId) {
        const points = toRoomPoints(room);
        focusShape = points.length >= 3 ? points : null;
        break;
      }
    }
  }

  const globalBounds = buildGeometryBounds([
    ...sourceRooms.map(toRoomPoints),
    ...sourceWalls.map(toWallPoints),
    ...sourceOpenings.map(toOpeningPoints),
    ...sourceElements.map(toStructureElementPoints),
  ]);

  if (!globalBounds) {
    return null;
  }

  const roomShapes: WorldShape[] = [];
  const acShapes: WorldShape[] = [];
  const balconyShapes: WorldShape[] = [];
  const floors: ThreeFloor[] = [];
  for (const [index, room] of sourceRooms.entries()) {
    const points = toRoomPoints(room);

    if (points.length < 3) {
      continue;
    }

    const name = roomDisplayName(room);
    if (isAcRoomName(name)) {
      acShapes.push(points);
      continue;
    }
    roomShapes.push(points);
    if (name.includes("阳台")) {
      balconyShapes.push(points);
    }

    const roomId = getString(room.roomId) || getString(room.id) || `room-${index + 1}`;
    if (focusShape && roomId !== focusRoomId) {
      continue;
    }
    floors.push({
      areaText: formatAreaText(
        getNumber(room.area) ??
          getNumber(room.areaSquareMeters) ??
          getNumber(room.area_square_meters),
      ),
      color: toFloorColor(name),
      id: `${roomId}-floor`,
      name: name || "未命名空间",
      points,
      roomId,
    });
  }

  const walls: ThreeWall[] = [];
  const wallIndexById = new Map<string, number>();
  const seenWallLocations = new Set<string>();
  for (const wall of sourceWalls) {
    const location = getRecord(wall.location);
    const locationKey = location ? JSON.stringify(location) : "";

    if (!location || seenWallLocations.has(locationKey)) {
      continue;
    }
    seenWallLocations.add(locationKey);

    const wallId = getString(wall.wallId) || getString(wall.id) || `wall-${walls.length + 1}`;
    const thickness = getNumber(wall.thickness) ?? DEFAULT_WALL_THICKNESS_MM;
    const interval = getRecord(wall.interval);
    const bottom = Math.max(0, getNumber(interval?.s) ?? 0);
    const rawTop = getNumber(interval?.e) ?? 0;
    const top = rawTop > bottom ? rawTop : DEFAULT_WALL_TOP_MM;
    for (const segment of toSegments(toWallPoints(wall))) {
      if (isAcEnclosureWall(segment, thickness, roomShapes, acShapes)) {
        continue;
      }

      // 聚焦单空间:只保留贴着该空间的墙(两侧探针至少一侧命中,与 2D 同口径)
      if (focusShape) {
        const probes = sideProbes(segment, thickness / 2 + 100);
        if (
          !probes ||
          (!shapeHit(probes[0], [focusShape]) && !shapeHit(probes[1], [focusShape]))
        ) {
          continue;
        }
      }

      wallIndexById.set(wallId, walls.length);
      walls.push({
        bottom,
        id: `${wallId}-${walls.length}`,
        sourceId: wallId,
        openings: [],
        p0: segment.p0,
        p1: segment.p1,
        thickness,
        top,
      });
    }
  }

  for (const opening of sourceOpenings) {
    const span = toOpeningSpan(toOpeningPoints(opening));

    if (!span) {
      continue;
    }

    let kind = toOpeningKind(opening);
    const thicknessGuess = DEFAULT_WALL_THICKNESS_MM;
    if (isAcOpeningSpan(span, thicknessGuess, acShapes)) {
      continue;
    }

    const wall = attachOpeningToWall(opening, span, walls, wallIndexById);

    if (!wall) {
      continue;
    }

    // 普通窗贴着阳台空间的一侧 → 阳台护栏窗(黑框大玻璃 + 密竖梃)
    if (kind === "window") {
      const probes = sideProbes(span, wall.thickness / 2 + 150);
      if (probes && (shapeHit(probes[0], balconyShapes) || shapeHit(probes[1], balconyShapes))) {
        kind = "balcony";
      }
    }

    // 入户门:洞口恰有一侧不属于任何室内空间
    let exterior = false;
    if (kind === "door" || kind === "slide") {
      const probes = sideProbes(span, wall.thickness / 2 + 150);
      if (probes) {
        exterior = shapeHit(probes[0], roomShapes) !== shapeHit(probes[1], roomShapes);
      }
    }

    const projected = [projectToWall(span.p0, wall).t, projectToWall(span.p1, wall).t];
    const length = wallLength(wall);
    const t0 = Math.max(0, Math.min(projected[0], projected[1]));
    const t1 = Math.min(length, Math.max(projected[0], projected[1]));

    if (t1 - t0 < 100) {
      continue;
    }

    const zRange = toOpeningVerticalRange(opening);
    wall.openings.push({
      bottom: Math.max(wall.bottom, zRange.bottom),
      exterior,
      id: getString(opening.holeId) || getString(opening.id) || `opening-${t0.toFixed(0)}`,
      kind,
      outwardSign: kind === "bay"
        ? bayOutwardSignForWall(wall, (t0 + t1) / 2, roomShapes)
        : 1,
      t0,
      t1,
      top: Math.min(wall.top, zRange.top),
    });
  }

  for (const wall of walls) {
    wall.openings.sort((left, right) => left.t0 - right.t0);
  }

  const elements = sourceElements
    .map((element, index): ThreeElement | null => {
      const points = toStructureElementPoints(element);

      if (points.length < 3) {
        return null;
      }

      // 聚焦单空间:结构件中心不在该空间内的不渲染(与 2D 同口径)
      if (focusShape) {
        const elementBounds = buildGeometryBounds([points]);
        const center = elementBounds
          ? {
              x: (elementBounds.minX + elementBounds.maxX) / 2,
              y: (elementBounds.minY + elementBounds.maxY) / 2,
            }
          : null;
        if (!center || !pointInPolygon(center, focusShape)) {
          return null;
        }
      }

      const interval = getRecord(element.interval);
      const bottom = Math.max(0, getNumber(interval?.s) ?? 0);
      const top = Math.max(bottom, getNumber(interval?.e) ?? 0);
      const kind = getString(element.type) || getString(element.elementType) ||
        getString(element.tp) || "element";
      return {
        bottom,
        id: getString(element.elementId) || getString(element.id) || `element-${index + 1}`,
        kind,
        points,
        top,
      };
    })
    .filter((element): element is ThreeElement => element !== null);

  // 聚焦时视野收拢到该空间(房间轮廓 + 贴边墙体),整屋时用全量几何
  const bounds = focusShape
    ? buildGeometryBounds([
        focusShape,
        ...walls.map((wall) => [wall.p0, wall.p1]),
        ...elements.map((element) => element.points),
      ]) ?? globalBounds
    : globalBounds;

  return {
    bounds: expandBounds(bounds),
    elements,
    floors,
    walls,
  };
}

// ---------- 几何构建 ----------

export type StructureModel = {
  geometries: ThreeGeometry[];
  materials: ThreeMaterial[];
  modelGroup: ThreeObject;
};

export function getThreeWorldScale(bounds: GeometryBounds): number {
  const width = Math.max(bounds.maxX - bounds.minX, 1);
  const height = Math.max(bounds.maxY - bounds.minY, 1);
  return 5.2 / Math.max(width, height);
}

export function toThreePoint(point: Point2D, bounds: GeometryBounds, scale: number): { x: number; z: number } {
  const centerX = (bounds.minX + bounds.maxX) / 2;
  const centerY = (bounds.minY + bounds.maxY) / 2;
  // 世界 y 向北、three.js z 朝向相机:取反使俯视朝向与 2D 户型图(北朝上)一致
  return {
    x: (point.x - centerX) * scale,
    z: (centerY - point.y) * scale,
  };
}

export type BuildStructureOptions = {
  // 木纹地板贴图:传入则按世界尺度平铺;缺省退回纯色不受光地板
  floorTexture?: ThreeTexture | null;
};

// 构建 3D 结构模型组,返回创建的全部 geometry/material 供调用方统一 dispose
export function buildStructureModelGroup(
  THREE: ThreeNamespace,
  sceneData: ThreeSceneData,
  options?: BuildStructureOptions,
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
  const scale = getThreeWorldScale(sceneData.bounds);
  const mm = (value: number): number => value * scale;

  // 材质:白墙 + 顶面剖切灰;木色门;深灰窗框;半透明玻璃
  const wallSide = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xf5f4f0 }));
  // 顶面剖切灰:不受光,保证与白墙侧面的对比稳定
  const wallTop = trackMaterial(new THREE.MeshBasicMaterial({ color: 0xd4d6d0 }));
  const wallFaces = [wallSide, wallSide, wallTop, wallSide, wallSide, wallSide];
  const doorFrame = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x8a6f4e }));
  const doorLeaf = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xb08d5e }));
  // 入户门:深色门扇(参考主流 3D 户型的入户门表达)
  const exteriorDoorFrame = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x3c3e40 }));
  const exteriorDoorLeaf = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x54575a }));
  const windowFrame = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x4a504b }));
  // 阳台护栏窗:近黑框架,与普通窗区分
  const balconyFrame = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x2f3335 }));
  const glass = trackMaterial(new THREE.MeshBasicMaterial({
    color: 0xaed2e6,
    opacity: 0.42,
    side: THREE.DoubleSide,
    transparent: true,
  }));
  const balconyGlass = trackMaterial(new THREE.MeshBasicMaterial({
    color: 0xc8dfeb,
    opacity: 0.28,
    side: THREE.DoubleSide,
    transparent: true,
  }));
  const elementSolid = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x9ba09a }));
  const beam = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xd8c3a4 }));
  const floorHole = trackMaterial(new THREE.MeshBasicMaterial({
    color: 0xffffff,
    opacity: 0.54,
    transparent: true,
  }));
  // 木纹地板:所有房间共用一张按物理尺寸平铺的受光材质。
  // 二期:卫浴/厨房换瓷砖贴图、按房间语义选材(现阶段全屋木地板,客厅试金石够用)
  const floorTexture = options?.floorTexture ?? null;
  if (floorTexture) {
    const tiles = 1 / (scale * FLOOR_TILE_MM);
    floorTexture.repeat.set(tiles, tiles);
    floorTexture.needsUpdate = true;
  }
  let woodFloorMaterial: ThreeMaterial | null = null;
  const floorMaterialByColor = new Map<number, ThreeMaterial>();
  const floorMaterial = (color: number): ThreeMaterial => {
    if (floorTexture) {
      if (!woodFloorMaterial) {
        woodFloorMaterial = trackMaterial(new THREE.MeshStandardMaterial({
          color: 0xffffff,
          map: floorTexture,
          metalness: 0,
          roughness: 0.82,
          side: THREE.DoubleSide,
        }));
      }
      return woodFloorMaterial;
    }
    let material = floorMaterialByColor.get(color);
    if (!material) {
      material = trackMaterial(new THREE.MeshBasicMaterial({
        color,
        side: THREE.DoubleSide,
      }));
      floorMaterialByColor.set(color, material);
    }
    return material;
  };

  // 沿墙轴放置盒子:t 为沿轴中心(mm)、offset 为法向偏移(mm)
  type WallFrame = {
    axisX: number;
    axisZ: number;
    origin: { x: number; z: number };
    perpX: number;
    perpZ: number;
  };
  const toWallFrame = (wall: ThreeWall): WallFrame | null => {
    const start = toThreePoint(wall.p0, sceneData.bounds, scale);
    const end = toThreePoint(wall.p1, sceneData.bounds, scale);
    const deltaX = end.x - start.x;
    const deltaZ = end.z - start.z;
    const length = Math.sqrt(deltaX * deltaX + deltaZ * deltaZ);

    if (length < 0.001) {
      return null;
    }

    return {
      axisX: deltaX / length,
      axisZ: deltaZ / length,
      origin: start,
      perpX: -deltaZ / length,
      perpZ: deltaX / length,
    };
  };

  const addWallBox = (
    frame: WallFrame,
    material: ThreeMaterial | ThreeMaterial[],
    tCenter: number,
    length: number,
    zBottom: number,
    zTop: number,
    thickness: number,
    offset = 0,
  ) => {
    if (length < MIN_WALL_CHUNK_MM || zTop - zBottom < MIN_WALL_CHUNK_MM) {
      return;
    }

    const geometry = trackGeometry(
      new THREE.BoxGeometry(mm(length), mm(zTop - zBottom), mm(thickness)),
    );
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set(
      frame.origin.x + frame.axisX * mm(tCenter) + frame.perpX * mm(offset),
      mm(zBottom + (zTop - zBottom) / 2),
      frame.origin.z + frame.axisZ * mm(tCenter) + frame.perpZ * mm(offset),
    );
    mesh.rotation.set(0, -Math.atan2(frame.axisZ, frame.axisX), 0);
    // 玻璃不投影(透明),其余墙体/门框/构件投影并接收
    const isGlass = material === glass || material === balconyGlass;
    mesh.castShadow = !isGlass;
    mesh.receiveShadow = true;
    modelGroup.add(mesh);
  };

  // 门:门框三边 + 居中门扇(入户门用深色)
  const addDoorFill = (frame: WallFrame, wall: ThreeWall, hole: ThreeWallOpening) => {
    const width = hole.t1 - hole.t0;
    const center = (hole.t0 + hole.t1) / 2;
    const jamb = 55;
    const frameDepth = Math.min(wall.thickness, 200);
    const frameMaterial = hole.exterior ? exteriorDoorFrame : doorFrame;
    const leafMaterial = hole.exterior ? exteriorDoorLeaf : doorLeaf;
    addWallBox(frame, frameMaterial, hole.t0 + jamb / 2, jamb, hole.bottom, hole.top, frameDepth);
    addWallBox(frame, frameMaterial, hole.t1 - jamb / 2, jamb, hole.bottom, hole.top, frameDepth);
    addWallBox(frame, frameMaterial, center, width, hole.top - jamb, hole.top, frameDepth);
    addWallBox(
      frame,
      leafMaterial,
      center,
      width - jamb * 2,
      hole.bottom,
      hole.top - jamb,
      45,
    );
  };

  // 推拉门(阳台玻璃移门):每扇近黑边框 + 大面玻璃,两扇前后错位、各占一半略带搭接
  const addSlideFill = (frame: WallFrame, wall: ThreeWall, hole: ThreeWallOpening) => {
    const width = hole.t1 - hole.t0;
    const leaf = width * 0.54;
    const bar = 50;
    const addLeaf = (tCenter: number, offset: number) => {
      const left = tCenter - leaf / 2;
      const right = tCenter + leaf / 2;
      addWallBox(frame, balconyFrame, tCenter, leaf, hole.bottom, hole.bottom + bar, 40, offset);
      addWallBox(frame, balconyFrame, tCenter, leaf, hole.top - bar, hole.top, 40, offset);
      addWallBox(frame, balconyFrame, left + bar / 2, bar, hole.bottom, hole.top, 40, offset);
      addWallBox(frame, balconyFrame, right - bar / 2, bar, hole.bottom, hole.top, 40, offset);
      addWallBox(
        frame,
        balconyGlass,
        tCenter,
        leaf - bar * 2,
        hole.bottom + bar,
        hole.top - bar,
        14,
        offset,
      );
    };
    addLeaf(hole.t0 + leaf / 2, 40);
    addLeaf(hole.t1 - leaf / 2, -40);
  };

  // 阳台护栏窗:近黑框 + 密集竖梃 + 通透玻璃(参考图的阳台格栅观感)
  const addBalconyFill = (frame: WallFrame, wall: ThreeWall, hole: ThreeWallOpening) => {
    const width = hole.t1 - hole.t0;
    const center = (hole.t0 + hole.t1) / 2;
    const bar = 55;
    const frameDepth = Math.min(wall.thickness * 0.7, 140);
    addWallBox(frame, balconyFrame, center, width, hole.bottom, hole.bottom + bar, frameDepth);
    addWallBox(frame, balconyFrame, center, width, hole.top - bar, hole.top, frameDepth);
    addWallBox(frame, balconyFrame, hole.t0 + bar / 2, bar, hole.bottom, hole.top, frameDepth);
    addWallBox(frame, balconyFrame, hole.t1 - bar / 2, bar, hole.bottom, hole.top, frameDepth);
    // 竖梃:约每 550mm 一根
    const bays = Math.max(1, Math.round(width / 550));
    for (let index = 1; index < bays; index += 1) {
      addWallBox(
        frame,
        balconyFrame,
        hole.t0 + (width * index) / bays,
        40,
        hole.bottom,
        hole.top,
        frameDepth,
      );
    }
    addWallBox(frame, balconyGlass, center, width - bar * 2, hole.bottom + bar, hole.top - bar, 14);
  };

  // 窗:四边框 + 玻璃;宽窗加一根中梃
  const addWindowFill = (frame: WallFrame, wall: ThreeWall, hole: ThreeWallOpening) => {
    const width = hole.t1 - hole.t0;
    const center = (hole.t0 + hole.t1) / 2;
    const bar = 50;
    const frameDepth = Math.min(wall.thickness * 0.7, 160);
    addWallBox(frame, windowFrame, hole.t0 + bar / 2, bar, hole.bottom, hole.top, frameDepth);
    addWallBox(frame, windowFrame, hole.t1 - bar / 2, bar, hole.bottom, hole.top, frameDepth);
    addWallBox(frame, windowFrame, center, width, hole.bottom, hole.bottom + bar, frameDepth);
    addWallBox(frame, windowFrame, center, width, hole.top - bar, hole.top, frameDepth);
    if (width > 1400) {
      addWallBox(frame, windowFrame, center, bar, hole.bottom, hole.top, frameDepth);
    }
    addWallBox(frame, glass, center, width - bar * 2, hole.bottom + bar, hole.top - bar, 18);
  };

  // 飘窗:实心窗台凸台(顶面即台面)+ 外缘窗框与玻璃
  const addBayFill = (frame: WallFrame, wall: ThreeWall, hole: ThreeWallOpening) => {
    const width = hole.t1 - hole.t0;
    const center = (hole.t0 + hole.t1) / 2;
    // 世界左法线与 three 左法线因 y 轴翻转互为相反,使用时取反
    const sign = -hole.outwardSign;
    const depth = BAY_DEPTH_MM;
    const sillTop = Math.max(hole.bottom, BAY_SILL_TOP_MM);
    const half = wall.thickness / 2;
    const bar = 50;
    const outerOffset = sign * (half + depth - 40);

    // 实心台体:从墙外皮凸出,顶面(剖切灰)即窗台面
    addWallBox(frame, wallFaces, center, width, 0, sillTop, depth, sign * (half + depth / 2));
    // 外缘窗:上下框 + 左右框 + 玻璃
    addWallBox(frame, balconyFrame, center, width, sillTop, sillTop + bar, 60, outerOffset);
    addWallBox(frame, balconyFrame, center, width, hole.top - bar, hole.top, 60, outerOffset);
    addWallBox(
      frame,
      balconyFrame,
      hole.t0 + bar / 2,
      bar,
      sillTop,
      hole.top,
      60,
      outerOffset,
    );
    addWallBox(
      frame,
      balconyFrame,
      hole.t1 - bar / 2,
      bar,
      sillTop,
      hole.top,
      60,
      outerOffset,
    );
    addWallBox(
      frame,
      glass,
      center,
      width - bar * 2,
      sillTop + bar,
      hole.top - bar,
      16,
      outerOffset,
    );
  };

  // 地板
  for (const floor of sceneData.floors) {
    const firstPoint = floor.points[0];

    if (!firstPoint) {
      continue;
    }

    // ShapeGeometry 画在 XY 平面,绕 X 轴 -90° 后 shape 的 y 会映射到 -z,
    // 这里预先取反,使地板与墙体(toThreePoint)朝向一致
    const firstWorldPoint = toThreePoint(firstPoint, sceneData.bounds, scale);
    const shape = new THREE.Shape();
    shape.moveTo(firstWorldPoint.x, -firstWorldPoint.z);
    for (const point of floor.points.slice(1)) {
      const worldPoint = toThreePoint(point, sceneData.bounds, scale);
      shape.lineTo(worldPoint.x, -worldPoint.z);
    }
    shape.lineTo(firstWorldPoint.x, -firstWorldPoint.z);

    const geometry = trackGeometry(new THREE.ShapeGeometry(shape));
    const floorMesh = new THREE.Mesh(geometry, floorMaterial(floor.color));
    floorMesh.rotation.set(-Math.PI / 2, 0, 0);
    floorMesh.position.set(0, THREE_FLOOR_THICKNESS, 0);
    floorMesh.userData = { roomId: floor.roomId };
    floorMesh.receiveShadow = true; // 家具/墙体阴影落到地板
    modelGroup.add(floorMesh);
  }

  // 墙体:按洞口切分为实体段 + 洞上过梁 + 窗下矮墙,洞内按类型放构件
  for (const wall of sceneData.walls) {
    const frame = toWallFrame(wall);

    if (!frame) {
      continue;
    }

    const length = wallLength(wall);
    const extend = wall.thickness / 2; // 端头延伸半厚,转角咬合
    let cursor = -extend;
    for (const hole of wall.openings) {
      addWallBox(
        frame,
        wallFaces,
        (cursor + hole.t0) / 2,
        hole.t0 - cursor,
        wall.bottom,
        wall.top,
        wall.thickness,
      );
      const holeCenter = (hole.t0 + hole.t1) / 2;
      const holeWidth = hole.t1 - hole.t0;
      // 洞上过梁与窗下矮墙
      addWallBox(frame, wallFaces, holeCenter, holeWidth, hole.top, wall.top, wall.thickness);
      if (hole.kind !== "bay" && hole.bottom > wall.bottom) {
        addWallBox(
          frame,
          wallFaces,
          holeCenter,
          holeWidth,
          wall.bottom,
          hole.bottom,
          wall.thickness,
        );
      }

      if (hole.kind === "door") {
        addDoorFill(frame, wall, hole);
      } else if (hole.kind === "slide") {
        addSlideFill(frame, wall, hole);
      } else if (hole.kind === "window") {
        addWindowFill(frame, wall, hole);
      } else if (hole.kind === "balcony") {
        addBalconyFill(frame, wall, hole);
      } else if (hole.kind === "bay") {
        addBayFill(frame, wall, hole);
      }
      cursor = hole.t1;
    }
    addWallBox(
      frame,
      wallFaces,
      (cursor + length + extend) / 2,
      length + extend - cursor,
      wall.bottom,
      wall.top,
      wall.thickness,
    );
  }

  // 结构件(梁/柱/烟道/楼板洞)
  for (const element of sceneData.elements) {
    const rawBounds = toBounds(element.points);

    if (!rawBounds) {
      continue;
    }

    const min = toThreePoint({ x: rawBounds.minX, y: rawBounds.minY }, sceneData.bounds, scale);
    const max = toThreePoint({ x: rawBounds.maxX, y: rawBounds.maxY }, sceneData.bounds, scale);
    const width = Math.max(Math.abs(max.x - min.x), 0.06);
    const depth = Math.max(Math.abs(max.z - min.z), 0.06);
    const isFloorHole = element.kind === "floorHole";
    const rawTop = element.top > element.bottom ? element.top : DEFAULT_WALL_TOP_MM;
    const height = isFloorHole ? THREE_FLOOR_THICKNESS : Math.max(mm(rawTop - element.bottom), 0.12);
    const geometry = trackGeometry(new THREE.BoxGeometry(width, height, depth));
    const material = isFloorHole
      ? floorHole
      : element.kind === "beam"
        ? beam
        : elementSolid;
    const mesh = new THREE.Mesh(geometry, material);
    const bottom = isFloorHole ? THREE_FLOOR_THICKNESS * 1.6 : mm(element.bottom);
    mesh.position.set(
      (min.x + max.x) / 2,
      bottom + height / 2,
      (min.z + max.z) / 2,
    );
    mesh.castShadow = !isFloorHole;
    mesh.receiveShadow = true;
    modelGroup.add(mesh);
  }

  return { geometries, materials, modelGroup };
}

// ---------- 家具体块(渲染前 3D 预览) ----------

export type ThreeFurnitureItem = {
  depthMm: number;
  heightMm: number;
  name: string;
  orientationDeg: number; // 正面法向,世界坐标 0=+x 逆时针(与布局求解器一致)
  slotId?: string;
  widthMm: number;
  worldX: number; // 家具中心,世界 mm(origin_world + 房间局部)
  worldY: number;
};

// 布局(含用户覆盖)→ 家具体块输入:房间局部坐标叠加 origin_world,AC 机位剔除
export function toThreeFurnitureItems(
  layout: StructureLayout,
  focusRoomId?: string,
): ThreeFurnitureItem[] {
  const items: ThreeFurnitureItem[] = [];

  for (const room of layout.rooms) {
    if (isAcRoomName(room.room_label)) {
      continue;
    }
    // 聚焦单空间:只渲染该空间的家具(与 2D 同口径)
    if (focusRoomId && room.room_id !== focusRoomId) {
      continue;
    }
    for (const item of room.items) {
      items.push({
        depthMm: item.depth_mm,
        heightMm: item.height_mm,
        name: item.name,
        orientationDeg: item.orientation_deg,
        slotId: item.slot_id,
        widthMm: item.width_mm,
        worldX: room.origin_world_x + item.x_mm,
        worldY: room.origin_world_y + item.y_mm,
      });
    }
  }

  return items;
}

// 参数化简模家具:每件在自身局部坐标拼 1~5 个盒子(+x=正面朝向、z=面宽向),
// 组整体平移到世界位置、绕 Y 轴转 orientationDeg。已映射家具走 glTF 真实模型,
// 本函数承担未映射家具与模型加载失败时的回退——调色与细节(枕头/靠垫/踢脚/顶板)
// 按"缩略图可直接展示"的标准打磨,不再只是灰色体量块。
export function buildFurnitureModelGroup(
  THREE: ThreeNamespace,
  sceneData: ThreeSceneData,
  items: ThreeFurnitureItem[],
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
  const scale = getThreeWorldScale(sceneData.bounds);
  const mm = (value: number): number => value * scale;

  // 暖色居家调色板:浅原木 + 暖米灰面料 + 陶土点缀(呼应品牌暖橙的柔和版)
  const wood = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xd6b98e }));
  const woodDark = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xa5825c }));
  const fabric = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xc7beb0 }));
  const cushion = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xded7c9 }));
  const accent = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xd99f7e }));
  const bedding = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xefe9de }));
  const pillowWhite = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xf7f3ea }));
  const ceramic = trackMaterial(new THREE.MeshLambertMaterial({ color: 0xf4f5f2 }));
  const appliance = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x9aa1a7 }));
  const showerFrame = trackMaterial(new THREE.MeshLambertMaterial({ color: 0x9ca7aa }));
  const showerGlass = trackMaterial(new THREE.MeshBasicMaterial({
    color: 0xc9e4eb,
    depthWrite: false,
    opacity: 0.22,
    side: THREE.DoubleSide,
    transparent: true,
  }));

  for (const item of items) {
    const center = toThreePoint({ x: item.worldX, y: item.worldY }, sceneData.bounds, scale);
    const itemGroup = new THREE.Group();
    itemGroup.position.set(center.x, 0, center.z);
    itemGroup.rotation.set(0, (item.orientationDeg * Math.PI) / 180, 0);

    // 局部坐标拼盒:尺寸/中心均 mm,front=+x(进深向)、up=y、side=z(面宽向)
    const addBox = (
      material: ThreeMaterial,
      sizeFront: number, sizeUp: number, sizeSide: number,
      centerFront: number, centerUp: number, centerSide: number,
    ): void => {
      const geometry = trackGeometry(new THREE.BoxGeometry(
        Math.max(mm(sizeFront), 0.02),
        Math.max(mm(sizeUp), 0.02),
        Math.max(mm(sizeSide), 0.02),
      ));
      const mesh = new THREE.Mesh(geometry, material);
      mesh.position.set(mm(centerFront), mm(centerUp), mm(centerSide));
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      itemGroup.add(mesh);
    };

    const depth = item.depthMm;
    const width = item.widthMm;
    const height = item.heightMm;
    const name = item.name;

    if (name.includes("床") && !name.includes("床头柜")) {
      // 床:床架 + 床垫 + 床头板 + 双枕 + 床尾毯(点缀色)
      const baseH = height * 0.22;
      const mattressH = height * 0.42;
      const mattressTop = baseH + mattressH;
      addBox(woodDark, depth, baseH, width, 0, baseH / 2, 0);
      addBox(bedding, depth - 100, mattressH, width - 60, 50, baseH + mattressH / 2, 0);
      addBox(woodDark, 90, height, width, -(depth - 90) / 2, height / 2, 0);
      // 双枕:贴床头板平放在床垫上,中间留缝
      const pillowSide = Math.max((width - 220) / 2, 200);
      const pillowFront = -(depth - 90) / 2 + 45 + 190;
      addBox(pillowWhite, 380, 120, pillowSide, pillowFront, mattressTop + 60, (pillowSide + 60) / 2);
      addBox(pillowWhite, 380, 120, pillowSide, pillowFront, mattressTop + 60, -(pillowSide + 60) / 2);
      // 床尾毯:略宽出床垫两侧,压床尾一段
      const throwDepth = depth * 0.3;
      addBox(accent, throwDepth, 40, width - 20, depth / 2 - throwDepth / 2 - 60, mattressTop + 20, 0);
    } else if (name.includes("沙发")) {
      // 沙发:底座 + 双座垫(留缝) + 靠背 + 双扶手 + 双靠枕(点缀色)
      const armWidth = Math.min(width * 0.12, 200);
      const baseH = height * 0.32;
      const cushionH = height * 0.18;
      const seatTop = baseH + cushionH;
      const cushionSide = Math.max((width - armWidth * 2 - 30) / 2, 120);
      addBox(fabric, depth, baseH, width, 0, baseH / 2, 0);
      addBox(cushion, depth * 0.62, cushionH, cushionSide, depth * 0.14, baseH + cushionH / 2, (cushionSide + 30) / 2);
      addBox(cushion, depth * 0.62, cushionH, cushionSide, depth * 0.14, baseH + cushionH / 2, -(cushionSide + 30) / 2);
      addBox(fabric, depth * 0.26, height, width, -(depth * 0.37), height / 2, 0);
      addBox(fabric, depth, height * 0.72, armWidth, 0, (height * 0.72) / 2, (width - armWidth) / 2);
      addBox(fabric, depth, height * 0.72, armWidth, 0, (height * 0.72) / 2, -(width - armWidth) / 2);
      // 靠枕:立在座垫上、贴靠背前面
      const throwPillowSide = Math.min(cushionSide * 0.72, 420);
      const throwPillowFront = -(depth * 0.37) + depth * 0.13 + 70;
      addBox(accent, 140, height * 0.32, throwPillowSide, throwPillowFront, seatTop + (height * 0.32) / 2, (cushionSide + 30) / 2);
      addBox(accent, 140, height * 0.32, throwPillowSide, throwPillowFront, seatTop + (height * 0.32) / 2, -(cushionSide + 30) / 2);
    } else if (name.includes("桌") || name.includes("茶几")) {
      // 桌几:面板 + 四腿
      const legSize = Math.min(80, Math.max(depth * 0.12, 40));
      const legInset = legSize;
      const legHeight = Math.max(height - 60, 40);
      const legFront = depth / 2 - legInset;
      const legSide = width / 2 - legInset;
      addBox(wood, depth, 60, width, 0, height - 30, 0);
      addBox(woodDark, legSize, legHeight, legSize, legFront, legHeight / 2, legSide);
      addBox(woodDark, legSize, legHeight, legSize, legFront, legHeight / 2, -legSide);
      addBox(woodDark, legSize, legHeight, legSize, -legFront, legHeight / 2, legSide);
      addBox(woodDark, legSize, legHeight, legSize, -legFront, legHeight / 2, -legSide);
    } else if (name.includes("椅")) {
      // 椅:座框 + 软坐垫 + 背侧靠背
      addBox(wood, depth, height * 0.42, width, 0, (height * 0.42) / 2, 0);
      addBox(cushion, depth * 0.84, height * 0.08, width * 0.84, 0, height * 0.46, 0);
      addBox(woodDark, Math.min(60, depth * 0.2), height, width, -(depth / 2 - 30), height / 2, 0);
    } else if (name.includes("马桶")) {
      // 马桶:座体 + 背侧水箱
      addBox(ceramic, depth - 120, height * 0.6, width * 0.75, 60, (height * 0.6) / 2, 0);
      addBox(ceramic, 120, height, width, -(depth - 120) / 2, height / 2, 0);
    } else if (name.includes("淋浴")) {
      // 淋浴加载失败回退：薄底盘 + 透明玻璃 + 细框，禁止用2米高实心块遮挡其他卫浴。
      const trayHeight = Math.min(Math.max(height * 0.035, 40), 80);
      const glassHeight = Math.max(height - trayHeight, 900);
      const glassCenterUp = trayHeight + glassHeight / 2;
      const glassThickness = 18;
      const frameSize = 24;
      addBox(ceramic, depth, trayHeight, width, 0, trayHeight / 2, 0);
      addBox(
        showerGlass,
        glassThickness,
        glassHeight,
        width,
        -(depth - glassThickness) / 2,
        glassCenterUp,
        0,
      );
      addBox(
        showerGlass,
        depth,
        glassHeight,
        glassThickness,
        0,
        glassCenterUp,
        (width - glassThickness) / 2,
      );
      for (const front of [-(depth - frameSize) / 2, (depth - frameSize) / 2]) {
        for (const side of [-(width - frameSize) / 2, (width - frameSize) / 2]) {
          addBox(
            showerFrame,
            frameSize,
            glassHeight,
            frameSize,
            front,
            glassCenterUp,
            side,
          );
        }
      }
    } else if (
      name.includes("洗手台") || name.includes("水槽")
      || name.includes("浴缸")
    ) {
      addBox(ceramic, depth, height, width, 0, height / 2, 0);
    } else if (name.includes("灶") || name.includes("洗衣机") || name.includes("冰箱")) {
      addBox(appliance, depth, height, width, 0, height / 2, 0);
    } else {
      // 柜类与其余:高件 = 内收踢脚 + 主体 + 外挑顶板(体块也有完成感);矮件保持整块
      if (height >= 300) {
        addBox(woodDark, depth - 60, 80, width - 60, 0, 40, 0);
        addBox(wood, depth, height - 100, width, 0, 80 + (height - 100) / 2, 0);
        addBox(woodDark, depth + 40, 40, width + 40, 0, height - 20, 0);
      } else {
        addBox(wood, depth, height, width, 0, height / 2, 0);
      }
    }

    modelGroup.add(itemGroup);
  }

  return { geometries, materials, modelGroup };
}
