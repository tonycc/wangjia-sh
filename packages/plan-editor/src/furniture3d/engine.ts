/**
 * 家具建模用到的 three 接口，由使用方传入引擎实现。
 * 管理端与小程序的 three 版本不同，小程序还按画布创建独立的引擎，因此本包不引用 three。
 */
export interface Vector2 {
  x: number;
  y: number;
}

export interface Vector3 {
  x: number;
  y: number;
  z: number;
  set(x: number, y: number, z: number): unknown;
  sub(v: Vector3): this;
  subVectors(a: Vector3, b: Vector3): this;
  addVectors(a: Vector3, b: Vector3): this;
  multiplyScalar(scalar: number): this;
  normalize(): this;
  length(): number;
  distanceTo(v: Vector3): number;
}

export interface Object3D {
  name: string;
  children: Object3D[];
  position: Vector3;
  rotation: { x: number; y: number; z: number; set(x: number, y: number, z: number, order?: string): unknown };
  quaternion: { setFromUnitVectors(from: Vector3, to: Vector3): unknown };
  scale: Vector3;
  userData: Record<string, unknown>;
  add(...objects: Object3D[]): unknown;
  getObjectByName(name: string): Object3D | undefined;
  updateMatrixWorld(force?: boolean): void;
}

export type Group = Object3D;

export interface BufferGeometry {
  rotateX(angle: number): unknown;
  rotateY(angle: number): unknown;
  translate(x: number, y: number, z: number): unknown;
}

export interface Material {
  transparent: boolean;
}

export type MeshStandardMaterial = Material;

/** 环境反射贴图，只原样传给材质。 */
export type Texture = object;

export interface Mesh extends Object3D {
  geometry: BufferGeometry;
  material: Material | Material[];
}

export interface Shape {
  holes: Shape[];
  moveTo(x: number, y: number): unknown;
  lineTo(x: number, y: number): unknown;
  quadraticCurveTo(cpX: number, cpY: number, x: number, y: number): unknown;
}

interface Box3 {
  min: Vector3;
  max: Vector3;
  setFromObject(object: Object3D): this;
}

/** 参数与 three 的同名类一致；小程序可在此降低分段数或换用更轻的材质。 */
export interface FurnitureEngine<G extends Group = Group> {
  DoubleSide: number;
  Box3: new () => Box3;
  Vector2: new (x: number, y: number) => Vector2;
  Vector3: new (x?: number, y?: number, z?: number) => Vector3;
  CatmullRomCurve3: new (points: Vector3[], closed: boolean, curveType: string) => object;
  Shape: new () => Shape;
  Group: new () => G;
  Mesh: new (geometry: BufferGeometry, material: Material) => Mesh;
  MeshStandardMaterial: new (params: Record<string, unknown>) => MeshStandardMaterial;
  MeshPhysicalMaterial: new (params: Record<string, unknown>) => Material;
  BoxGeometry: new (width: number, height: number, depth: number) => BufferGeometry;
  RoundedBoxGeometry: new (width: number, height: number, depth: number, segments: number, radius: number) => BufferGeometry;
  CylinderGeometry: new (radiusTop: number, radiusBottom: number, height: number, radialSegments?: number) => BufferGeometry;
  SphereGeometry: new (
    radius: number,
    widthSegments: number,
    heightSegments: number,
    phiStart?: number,
    phiLength?: number,
    thetaStart?: number,
    thetaLength?: number,
  ) => BufferGeometry;
  CircleGeometry: new (radius: number, segments: number) => BufferGeometry;
  TorusGeometry: new (radius: number, tube: number, radialSegments: number, tubularSegments: number) => BufferGeometry;
  LatheGeometry: new (points: Vector2[], segments: number) => BufferGeometry;
  TubeGeometry: new (path: object, tubularSegments: number, radius: number, radialSegments: number) => BufferGeometry;
  ExtrudeGeometry: new (shapes: Shape, options: Record<string, unknown>) => BufferGeometry;
}
