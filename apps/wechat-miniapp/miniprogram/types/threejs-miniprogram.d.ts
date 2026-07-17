declare module "threejs-miniprogram" {
  type ThreeVector = {
    fromArray(array: ArrayLike<number>): ThreeVector;
    set(x: number, y: number, z: number): void;
    x: number;
    y: number;
    z: number;
  };

  export type ThreeObject = {
    add(object: ThreeObject): void;
    castShadow?: boolean;
    clone(): ThreeObject;
    position: ThreeVector;
    quaternion: ThreeQuaternion;
    receiveShadow?: boolean;
    remove(object: ThreeObject): void;
    rotation: ThreeVector;
    scale: ThreeVector;
    traverse(callback: (object: ThreeObject) => void): void;
    updateMatrixWorld(force?: boolean): void;
    userData: Record<string, unknown>;
  };

  type ThreeVector2 = { set(x: number, y: number): void; x: number; y: number };

  export type ThreeQuaternion = { fromArray(array: ArrayLike<number>): ThreeQuaternion };

  export type ThreeMatrix4 = {
    compose(position: ThreeVector, quaternion: ThreeQuaternion, scale: ThreeVector): ThreeMatrix4;
    decompose(position: ThreeVector, quaternion: ThreeQuaternion, scale: ThreeVector): void;
    fromArray(array: ArrayLike<number>): ThreeMatrix4;
    multiplyMatrices(a: ThreeMatrix4, b: ThreeMatrix4): ThreeMatrix4;
  };

  export type ThreeBufferAttribute = { readonly isBufferAttribute: true };

  export type ThreeBox3 = {
    getCenter(target: ThreeVector): ThreeVector;
    getSize(target: ThreeVector): ThreeVector;
    max: ThreeVector;
    min: ThreeVector;
    setFromObject(object: ThreeObject): ThreeBox3;
  };

  export type ThreeBufferGeometry = ThreeGeometry & {
    addAttribute?(name: string, attribute: ThreeBufferAttribute): void;
    setAttribute?(name: string, attribute: ThreeBufferAttribute): void;
    setIndex(attribute: ThreeBufferAttribute): void;
  };

  export type ThreeTexture = {
    dispose(): void;
    encoding: number;
    flipY: boolean;
    needsUpdate: boolean;
    repeat: ThreeVector2;
    wrapS: number;
    wrapT: number;
  };

  export type ThreeTextureLoader = {
    load(
      url: string,
      onLoad?: (texture: ThreeTexture) => void,
      onProgress?: () => void,
      onError?: (error: unknown) => void,
    ): ThreeTexture;
  };

  export type ThreeColor = { setRGB(r: number, g: number, b: number): void };

  export type ThreeStandardMaterial = ThreeMaterial & {
    color: ThreeColor;
    map: ThreeTexture | null;
    metalness: number;
    metalnessMap: ThreeTexture | null;
    needsUpdate: boolean;
    normalMap: ThreeTexture | null;
    opacity: number;
    roughness: number;
    roughnessMap: ThreeTexture | null;
    transparent: boolean;
  };

  type ThreeShadowCamera = {
    bottom: number;
    far: number;
    left: number;
    near: number;
    right: number;
    top: number;
    updateProjectionMatrix(): void;
  };

  type ThreeLightShadow = {
    bias: number;
    camera: ThreeShadowCamera;
    mapSize: { height: number; width: number };
    radius: number;
  };

  export type ThreeDirectionalLight = ThreeObject & {
    castShadow: boolean;
    shadow: ThreeLightShadow;
  };

  export type ThreeCamera = ThreeObject & {
    fov: number;
    lookAt(x: number, y: number, z: number): void;
    updateProjectionMatrix(): void;
    zoom: number;
  };

  export type ThreeRenderer = {
    dispose(): void;
    outputEncoding: number;
    render(scene: ThreeObject, camera: ThreeCamera): void;
    setClearColor(color: number, alpha?: number): void;
    setPixelRatio(pixelRatio: number): void;
    setSize(width: number, height: number, updateStyle?: boolean): void;
    shadowMap: { enabled: boolean; type: number };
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
    depthWrite?: boolean;
    emissive?: number;
    map?: ThreeTexture;
    metalness?: number;
    opacity?: number;
    roughness?: number;
    side?: number;
    transparent?: boolean;
  };

  export type ThreeNamespace = {
    AmbientLight: new (color: number, intensity?: number) => ThreeObject;
    BoxGeometry: new (width: number, height: number, depth: number) => ThreeGeometry;
    Box3: new () => ThreeBox3;
    BufferAttribute: new (array: ArrayLike<number>, itemSize: number) => ThreeBufferAttribute;
    BufferGeometry: new () => ThreeBufferGeometry;
    CanvasTexture: new (canvas: unknown) => ThreeTexture;
    DirectionalLight: new (color: number, intensity?: number) => ThreeDirectionalLight;
    DoubleSide: number;
    EdgesGeometry: new (geometry: ThreeGeometry) => ThreeGeometry;
    FrontSide: number;
    Group: new () => ThreeObject;
    HemisphereLight: new (
      skyColor: number,
      groundColor: number,
      intensity?: number,
    ) => ThreeObject;
    LineBasicMaterial: new (options?: ThreeMaterialOptions) => ThreeMaterial;
    LineSegments: new (geometry: ThreeGeometry, material: ThreeMaterial) => ThreeObject;
    Mesh: new (
      geometry: ThreeGeometry,
      material: ThreeMaterial | ThreeMaterial[],
    ) => ThreeObject;
    Matrix4: new () => ThreeMatrix4;
    MeshBasicMaterial: new (options?: ThreeMaterialOptions) => ThreeMaterial;
    MeshLambertMaterial: new (options?: ThreeMaterialOptions) => ThreeMaterial;
    MeshStandardMaterial: new (options?: ThreeMaterialOptions) => ThreeStandardMaterial;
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
    PCFSoftShadowMap: number;
    Quaternion: new () => ThreeQuaternion;
    RepeatWrapping: number;
    Scene: new () => ThreeObject;
    Shape: new () => ThreeShape;
    ShapeGeometry: new (shape: ThreeShape) => ThreeGeometry;
    sRGBEncoding: number;
    TextureLoader: new () => ThreeTextureLoader;
    Vector3: new () => ThreeVector;
    WebGLRenderer: new (options: {
      alpha?: boolean;
      antialias?: boolean;
      canvas: unknown;
      preserveDrawingBuffer?: boolean;
    }) => ThreeRenderer;
  };

  export function createScopedThreejs(canvas: unknown): ThreeNamespace;
}
