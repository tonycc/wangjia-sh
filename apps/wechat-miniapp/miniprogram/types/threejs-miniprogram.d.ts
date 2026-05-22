declare module "threejs-miniprogram" {
  type ThreeVector = {
    set(x: number, y: number, z: number): void;
    x: number;
    y: number;
    z: number;
  };

  type ThreeObject = {
    add(object: ThreeObject): void;
    position: ThreeVector;
    rotation: ThreeVector;
    userData: Record<string, unknown>;
  };

  type ThreeCamera = ThreeObject & {
    lookAt(x: number, y: number, z: number): void;
    updateProjectionMatrix(): void;
    zoom: number;
  };

  type ThreeRenderer = {
    render(scene: ThreeObject, camera: ThreeCamera): void;
    setClearColor(color: number, alpha?: number): void;
    setPixelRatio(pixelRatio: number): void;
    setSize(width: number, height: number): void;
  };

  type ThreeGeometry = {
    computeBoundingBox?(): void;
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

  type ThreeNamespace = {
    AmbientLight: new (color: number, intensity?: number) => ThreeObject;
    BoxGeometry: new (width: number, height: number, depth: number) => ThreeGeometry;
    DirectionalLight: new (color: number, intensity?: number) => ThreeObject;
    DoubleSide: number;
    EdgesGeometry: new (geometry: ThreeGeometry) => ThreeGeometry;
    Group: new () => ThreeObject;
    LineBasicMaterial: new (options?: ThreeMaterialOptions) => unknown;
    LineSegments: new (geometry: ThreeGeometry, material: unknown) => ThreeObject;
    Mesh: new (geometry: ThreeGeometry, material: unknown) => ThreeObject;
    MeshBasicMaterial: new (options?: ThreeMaterialOptions) => unknown;
    MeshLambertMaterial: new (options?: ThreeMaterialOptions) => unknown;
    OrthographicCamera: new (
      left: number,
      right: number,
      top: number,
      bottom: number,
      near: number,
      far: number,
    ) => ThreeCamera;
    Scene: new () => ThreeObject;
    Shape: new () => ThreeShape;
    ShapeGeometry: new (shape: ThreeShape) => ThreeGeometry;
    WebGLRenderer: new (options: { alpha?: boolean; antialias?: boolean; canvas: unknown }) => ThreeRenderer;
  };

  export function createScopedThreejs(canvas: unknown): ThreeNamespace;
}
