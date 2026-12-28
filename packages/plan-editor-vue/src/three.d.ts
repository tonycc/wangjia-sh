declare module "three" {
  export const DoubleSide: number;
  export const PCFShadowMap: number;
  export const SRGBColorSpace: string;
  export const ACESFilmicToneMapping: number;
  export const RepeatWrapping: number;

  export class Vector2 {
    x: number;
    y: number;
    constructor(x?: number, y?: number);
    set(x: number, y: number): this;
  }
  export class Vector3 {
    x: number;
    y: number;
    z: number;
    constructor(x?: number, y?: number, z?: number);
    set(x: number, y: number, z: number): this;
    clone(): Vector3;
    copy(v: Vector3): this;
    addScaledVector(v: Vector3, scalar: number): this;
    project(camera: PerspectiveCamera): this;
    add(v: Vector3): this;
    sub(v: Vector3): this;
    subVectors(a: Vector3, b: Vector3): this;
    addVectors(a: Vector3, b: Vector3): this;
    multiplyScalar(scalar: number): this;
    divideScalar(scalar: number): this;
    lerp(v: Vector3, alpha: number): this;
    normalize(): this;
    length(): number;
    distanceTo(v: Vector3): number;
  }
  export class Quaternion {
    x: number;
    y: number;
    z: number;
    w: number;
    constructor(x?: number, y?: number, z?: number, w?: number);
    setFromUnitVectors(vFrom: Vector3, vTo: Vector3): this;
  }
  export class Matrix4 {
    multiplyMatrices(a: Matrix4, b: Matrix4): this;
  }
  export class Frustum {
    setFromProjectionMatrix(m: Matrix4): this;
    intersectsBox(box: Box3): boolean;
  }
  export class Color {
    constructor(color?: number | string);
    multiplyScalar(scalar: number): this;
    lerp(color: Color, alpha: number): this;
    getHexString(): string;
  }
  export class Box3 {
    min: Vector3;
    max: Vector3;
    setFromObject(object: Object3D): this;
    getSize(target: Vector3): Vector3;
    getCenter(target: Vector3): Vector3;
  }
  export class Object3D {
    name: string;
    visible: boolean;
    getObjectByName(name: string): Object3D | undefined;
    parent: Object3D | null;
    children: Object3D[];
    position: Vector3;
    rotation: { x: number; y: number; z: number; order: string; set(x: number, y: number, z: number, order?: string): void };
    matrixWorld: Matrix4;
    quaternion: Quaternion;
    scale: Vector3;
    userData: Record<string, unknown>;
    castShadow: boolean;
    receiveShadow: boolean;
    add(...objects: Object3D[]): this;
    remove(...objects: Object3D[]): this;
    traverse(callback: (object: Object3D) => void): void;
    clone(recursive?: boolean): this;
    getWorldPosition(target: Vector3): Vector3;
    updateMatrixWorld(force?: boolean): void;
  }
  export class Group extends Object3D {}
  export class Scene extends Object3D {
    background: Color | null;
    environment: unknown;
  }
  export class Texture {
    wrapS: number;
    wrapT: number;
    colorSpace: string;
    anisotropy: number;
    repeat: Vector2;
    needsUpdate: boolean;
    dispose(): void;
  }
  export class CanvasTexture extends Texture {
    constructor(canvas: HTMLCanvasElement);
  }
  export class PMREMGenerator {
    constructor(renderer: WebGLRenderer);
    fromScene(scene: Scene, sigma?: number): { texture: Texture; dispose(): void };
    dispose(): void;
  }
  export class BufferAttribute {
    constructor(array: Float32Array, itemSize: number);
  }
  export class BufferGeometry {
    index: BufferAttribute | null;
    attributes: Record<string, BufferAttribute>;
    deleteAttribute(name: string): this;
    toNonIndexed(): BufferGeometry;
    applyMatrix4(matrix: Matrix4): this;
    rotateX(angle: number): this;
    rotateY(angle: number): this;
    translate(x: number, y: number, z: number): this;
    setAttribute(name: string, attribute: BufferAttribute): this;
    setIndex(index: number[]): this;
    dispose(): void;
    clone(): this;
    setFromPoints(points: Vector3[]): this;
  }
  export class BoxGeometry extends BufferGeometry {
    constructor(width?: number, height?: number, depth?: number);
  }
  export class CylinderGeometry extends BufferGeometry {
    constructor(
      radiusTop?: number,
      radiusBottom?: number,
      height?: number,
      radialSegments?: number,
    );
  }
  export class ConeGeometry extends BufferGeometry {
    constructor(radius?: number, height?: number, radialSegments?: number);
  }
  export class SphereGeometry extends BufferGeometry {
    constructor(
      radius?: number,
      widthSegments?: number,
      heightSegments?: number,
      phiStart?: number,
      phiLength?: number,
      thetaStart?: number,
      thetaLength?: number,
    );
  }
  export class CircleGeometry extends BufferGeometry {
    constructor(radius?: number, segments?: number);
  }
  export class TorusGeometry extends BufferGeometry {
    constructor(
      radius?: number,
      tube?: number,
      radialSegments?: number,
      tubularSegments?: number,
      arc?: number,
    );
  }
  export class LatheGeometry extends BufferGeometry {
    constructor(points?: Vector2[], segments?: number, phiStart?: number, phiLength?: number);
  }
  export class CatmullRomCurve3 {
    constructor(points?: Vector3[], closed?: boolean, curveType?: string, tension?: number);
  }
  export class TubeGeometry extends BufferGeometry {
    constructor(
      path?: CatmullRomCurve3,
      tubularSegments?: number,
      radius?: number,
      radialSegments?: number,
      closed?: boolean,
    );
  }
  export class PlaneGeometry extends BufferGeometry {
    constructor(width?: number, height?: number);
  }
  export class Path {
    constructor(points?: Vector2[]);
    moveTo(x: number, y: number): this;
    lineTo(x: number, y: number): this;
    quadraticCurveTo(cpX: number, cpY: number, x: number, y: number): this;
  }
  export class Shape extends Path {
    holes: Path[];
  }
  export class ShapeGeometry extends BufferGeometry {
    constructor(shapes: Shape | Shape[]);
  }
  export class ExtrudeGeometry extends BufferGeometry {
    constructor(
      shapes: Shape | Shape[],
      options?: {
        depth?: number;
        bevelEnabled?: boolean;
        bevelThickness?: number;
        bevelSize?: number;
        bevelSegments?: number;
        curveSegments?: number;
      },
    );
    groups: { start: number; count: number; materialIndex?: number }[];
    clearGroups(): void;
    addGroup(start: number, count: number, materialIndex?: number): void;
  }
  export class EdgesGeometry extends BufferGeometry {
    constructor(geometry?: BufferGeometry);
  }
  export class Material {
    transparent: boolean;
    opacity: number;
    dispose(): void;
    clone(): this;
  }
  export class MeshStandardMaterial extends Material {
    constructor(params?: Record<string, unknown>);
  }
  export class MeshPhysicalMaterial extends Material {
    constructor(params?: Record<string, unknown>);
  }
  export class MeshBasicMaterial extends Material {
    constructor(params?: Record<string, unknown>);
  }
  export class ShadowMaterial extends Material {
    constructor(params?: Record<string, unknown>);
  }
  export class LineBasicMaterial extends Material {
    constructor(params?: Record<string, unknown>);
  }
  export class Mesh extends Object3D {
    geometry: BufferGeometry;
    material: Material | Material[];
    constructor(geometry?: BufferGeometry, material?: Material | Material[]);
  }
  export class LineSegments extends Object3D {
    geometry: BufferGeometry;
    material: Material | Material[];
    constructor(geometry?: BufferGeometry, material?: Material | Material[]);
  }
  export class Line extends Object3D {
    geometry: BufferGeometry;
    material: Material | Material[];
    constructor(geometry?: BufferGeometry, material?: Material | Material[]);
  }
  export class AmbientLight extends Object3D {
    constructor(color?: number, intensity?: number);
  }
  export class PerspectiveCamera extends Object3D {
    fov: number;
    lookAt(x: number, y: number, z: number): void;
    aspect: number;
    near: number;
    projectionMatrix: Matrix4;
    matrixWorldInverse: Matrix4;
    constructor(fov?: number, aspect?: number, near?: number, far?: number);
    updateProjectionMatrix(): void;
    getWorldDirection(target: Vector3): Vector3;
  }
  export class HemisphereLight extends Object3D {
    constructor(skyColor?: number, groundColor?: number, intensity?: number);
  }
  export class DirectionalLight extends Object3D {
    target: Object3D;
    shadow: {
      mapSize: Vector2;
      bias: number;
      normalBias: number;
      radius: number;
      camera: {
        left: number;
        right: number;
        top: number;
        bottom: number;
        near: number;
        far: number;
        updateProjectionMatrix(): void;
      };
    };
    constructor(color?: number, intensity?: number);
    dispose(): void;
  }
  export class GridHelper extends Object3D {
    constructor(size?: number, divisions?: number, color1?: number, color2?: number);
  }
  export class Raycaster {
    near: number;
    far: number;
    ray: { origin: Vector3; direction: Vector3 };
    set(origin: Vector3, direction: Vector3): void;
    setFromCamera(coords: Vector2, camera: PerspectiveCamera): void;
    intersectObjects(objects: Object3D[], recursive?: boolean): { object: Object3D; distance: number }[];
  }
  export class WebGLRenderer {
    domElement: HTMLCanvasElement;
    shadowMap: { enabled: boolean; type: number };
    outputColorSpace: string;
    toneMapping: number;
    toneMappingExposure: number;
    constructor(params?: Record<string, unknown>);
    setPixelRatio(value: number): void;
    getPixelRatio(): number;
    setSize(width: number, height: number): void;
    getSize(target: Vector2): Vector2;
    render(scene: Scene, camera: PerspectiveCamera): void;
    dispose(): void;
  }
}

declare module "three/examples/jsm/controls/OrbitControls.js" {
  import type { PerspectiveCamera, Vector3 } from "three";
  export class OrbitControls {
    target: Vector3;
    enabled: boolean;
    enableDamping: boolean;
    dampingFactor: number;
    maxPolarAngle: number;
    minDistance: number;
    maxDistance: number;
    constructor(camera: PerspectiveCamera, domElement: HTMLElement);
    update(): void;
    dispose(): void;
  }
}

declare module "three/examples/jsm/environments/RoomEnvironment.js" {
  import type { Scene } from "three";
  export class RoomEnvironment extends Scene {
    constructor();
    dispose(): void;
  }
}

declare module "three/examples/jsm/postprocessing/EffectComposer.js" {
  import type { WebGLRenderer } from "three";
  export class EffectComposer {
    constructor(renderer: WebGLRenderer);
    addPass(pass: unknown): void;
    setSize(width: number, height: number): void;
    setPixelRatio(ratio: number): void;
    render(): void;
    dispose(): void;
  }
}

declare module "three/examples/jsm/postprocessing/RenderPass.js" {
  import type { PerspectiveCamera, Scene } from "three";
  export class RenderPass {
    constructor(scene: Scene, camera: PerspectiveCamera);
  }
}

declare module "three/examples/jsm/postprocessing/GTAOPass.js" {
  import type { PerspectiveCamera, Scene } from "three";
  export class GTAOPass {
    output: number;
    blendIntensity: number;
    constructor(scene: Scene, camera: PerspectiveCamera, width?: number, height?: number);
    updateGtaoMaterial(params: Record<string, unknown>): void;
    updatePdMaterial(params: Record<string, unknown>): void;
    setSize(width: number, height: number): void;
    dispose(): void;
  }
}

declare module "three/examples/jsm/postprocessing/OutputPass.js" {
  export class OutputPass {
    constructor();
  }
}

declare module "three/examples/jsm/loaders/GLTFLoader.js" {
  import type { Group } from "three";
  export class GLTFLoader {
    load(
      url: string,
      onLoad: (gltf: { scene: Group }) => void,
      onProgress?: (event: ProgressEvent) => void,
      onError?: (err: unknown) => void,
    ): void;
  }
}

declare module "three/examples/jsm/geometries/RoundedBoxGeometry.js" {
  import type { BufferGeometry } from "three";
  export class RoundedBoxGeometry extends BufferGeometry {
    constructor(width?: number, height?: number, depth?: number, segments?: number, radius?: number);
  }
}

declare module "three/examples/jsm/utils/BufferGeometryUtils.js" {
  import type { BufferGeometry } from "three";
  export function mergeGeometries(geometries: BufferGeometry[], useGroups?: boolean): BufferGeometry | null;
}
