declare module "threejs-miniprogram" {
  type ThreeVector = {
    set(x: number, y: number, z: number): void;
    x: number;
    y: number;
    z: number;
  };

  export type ThreeObject = {
    add(object: ThreeObject): void;
    position: ThreeVector;
    remove(object: ThreeObject): void;
    rotation: ThreeVector;
    userData: Record<string, unknown>;
  };

  export type ThreeCamera = ThreeObject & {
    fov: number;
    lookAt(x: number, y: number, z: number): void;
    updateProjectionMatrix(): void;
    zoom: number;
  };

  export type ThreeRenderer = {
    dispose(): void;
    render(scene: ThreeObject, camera: ThreeCamera): void;
    setClearColor(color: number, alpha?: number): void;
    setPixelRatio(pixelRatio: number): void;
    setSize(width: number, height: number): void;
  };

  export type ThreeGeometry = {
    computeBoundingBox?(): void;
    dispose(): void;
  };

  export type ThreeMaterial = {
    dispose(): void;
  };

  type ThreeShape = {
    lineTo(x: number, y: number): void;
    moveTo(x: number, y: number): void;
  };

  type ThreeMaterialOptions = {
    color?: number;
    opacity?: number;
    side?: number;
    transparent?: boolean;
  };

  export type ThreeNamespace = {
    AmbientLight: new (color: number, intensity?: number) => ThreeObject;
    BoxGeometry: new (width: number, height: number, depth: number) => ThreeGeometry;
    DirectionalLight: new (color: number, intensity?: number) => ThreeObject;
    DoubleSide: number;
    EdgesGeometry: new (geometry: ThreeGeometry) => ThreeGeometry;
    Group: new () => ThreeObject;
    LineBasicMaterial: new (options?: ThreeMaterialOptions) => ThreeMaterial;
    LineSegments: new (geometry: ThreeGeometry, material: ThreeMaterial) => ThreeObject;
    Mesh: new (
      geometry: ThreeGeometry,
      material: ThreeMaterial | ThreeMaterial[],
    ) => ThreeObject;
    MeshBasicMaterial: new (options?: ThreeMaterialOptions) => ThreeMaterial;
    MeshLambertMaterial: new (options?: ThreeMaterialOptions) => ThreeMaterial;
    OrthographicCamera: new (
      left: number,
      right: number,
      top: number,
      bottom: number,
      near: number,
      far: number,
    ) => ThreeCamera;
    PerspectiveCamera: new (
      fov: number,
      aspect: number,
      near: number,
      far: number,
    ) => ThreeCamera;
    Scene: new () => ThreeObject;
    Shape: new () => ThreeShape;
    ShapeGeometry: new (shape: ThreeShape) => ThreeGeometry;
    WebGLRenderer: new (options: {
      alpha?: boolean;
      antialias?: boolean;
      canvas: unknown;
      preserveDrawingBuffer?: boolean;
    }) => ThreeRenderer;
  };

  export function createScopedThreejs(canvas: unknown): ThreeNamespace;
}
