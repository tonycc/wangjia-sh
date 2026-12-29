import type * as THREE from "./engine";
import { diningSeats } from "../internal/dining";
import {
  CATALOG_BY_KEY,
  resolveProceduralModelKey,
  type Furniture3DItem,
  type ProceduralFurnitureCatalogItem,
  type ProceduralFurnitureOptions,
  type ProceduralModelKey,
} from "./catalog";
import type { FurnitureEngine } from "./engine";
import { createFloorplan3dModels, WALL_PARTS, type Floorplan3dModelSpec, type Floorplan3dModelType } from "./models";

interface DiningSetLayout {
  tableW: number;
  tableD: number;
  chairs: { x: number; z: number; rotationY: number; width: number; depth: number }[];
}

export type Furniture3DBuilder<G extends THREE.Group = THREE.Group> = (
  item: Furniture3DItem,
  options?: ProceduralFurnitureOptions,
) => G;

/** 用传入的引擎构建家具，返回未合并的部件组。 */
export function createFurniture3DBuilder<G extends THREE.Group>(THREE: FurnitureEngine<G>): Furniture3DBuilder<G> {
  const buildFloorplan3dModel = createFloorplan3dModels(THREE);

  // ============================================================================
  // 参考模型的尺寸适配
  // ============================================================================

  const MODEL_BACK_TO_PLUS_Z = Math.PI;

  function seedOf(item: Furniture3DItem): number {
    let seed = Math.round(item.width * 7000 + item.depth * 13000);
    for (const char of item.id) seed = (Math.imul(seed, 31) + char.charCodeAt(0)) | 0;
    return seed;
  }

  /**
   * 参考模型背面朝 -z，项目家具背面朝 +z；以底面为基准按比例调整高度。
   * 挂墙部件保持原大小，只随台面高度 baseHeight 的变化平移。
   */
  function addModel(
    parent: THREE.Group,
    type: Floorplan3dModelType,
    spec: Floorplan3dModelSpec,
    scaleY = 1,
    { z = 0, baseHeight = 0 }: { z?: number; baseHeight?: number } = {},
  ): THREE.Group {
    const model = buildFloorplan3dModel(type, spec);
    model.rotation.y = MODEL_BACK_TO_PLUS_Z;
    model.scale.set(1, scaleY, 1);
    model.position.z = z;
    const wallParts = model.getObjectByName(WALL_PARTS);
    if (wallParts) {
      wallParts.scale.y = 1 / scaleY;
      wallParts.position.y = (baseHeight * (scaleY - 1)) / scaleY;
    }
    parent.add(model);
    return model;
  }

  /** 按包围盒把模型落到 0 高度，并调整到指定总高。 */
  function fitModelHeight(model: THREE.Group, height: number) {
    model.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(model);
    const scale = height / Math.max(0.01, box.max.y - box.min.y);
    model.scale.set(1, scale, 1);
    model.position.y = -box.min.y * scale;
  }

  function buildDresser(group: THREE.Group, h: number, spec: Floorplan3dModelSpec) {
    // h 不超过 0.8m 时是台面高度，镜子按参考模型加在上方；达到 tall 后镜子计入总高。
    // 中间平滑过渡：tall 略高于 0.8m 台面加镜子的总高，保证总高不随 h 增加而下降。
    const mirrorTop = 0.038;
    const fullRadius = Math.min(0.34, spec.width * 0.3);
    const lowTotal = 0.8 + mirrorTop + fullRadius * 2;
    const tall = lowTotal + 0.02;
    const t = Math.min(1, Math.max(0, (h - 0.8) / (tall - 0.8)));
    const total = h >= tall ? h : lowTotal + 0.02 * t;
    const tableH = h <= 0.8 ? h : 0.8 + (Math.max(tall, h) * 0.68 - 0.8) * t;
    const mirrorRadius = h <= 0.8 ? fullRadius : Math.min(fullRadius, (total - tableH - mirrorTop) / 2);
    addModel(group, "dresser", { ...spec, height: tableH, mirrorRadius });
  }

  function buildDiningSet(group: THREE.Group, w: number, h: number, d: number, spec: Floorplan3dModelSpec) {
    const { tableW, tableD, chairs } = layoutDiningSet(w, d);
    const table = addModel(group, "table", { ...spec, width: tableW, depth: tableD, color: catalogColor("dining-table") });
    table.userData.diningTable = true;
    for (const chair of chairs) {
      const holder = new THREE.Group();
      addModel(holder, "chair", { ...spec, width: chair.width, depth: chair.depth, color: catalogColor("dining-chair") }, h / 0.86);
      holder.position.set(chair.x, 0, chair.z);
      holder.rotation.y = chair.rotationY;
      group.add(holder);
    }
  }

  const COUNTER_HEIGHT = 0.86;
  /** 超过参考高度这个倍数时，不再按比例拉高。 */
  const MAX_STRETCH = 1.4;

  /** 带挂墙部件的台面类家具：高度明显超过台面时视为含挂墙部件的总高，台面保持参考高度。 */
  function baseScale(height: number, referenceHeight: number): number {
    const scale = height / referenceHeight;
    return scale > MAX_STRETCH ? 1 : scale;
  }

  /** 灶具与水槽在参考项目中嵌在橱柜台面上；这里是独立家具，因此连同下方橱柜一起画。 */
  function buildCounterUnit(group: THREE.Group, type: "stove" | "ksink", h: number, spec: Floorplan3dModelSpec) {
    const scaleY = baseScale(h, COUNTER_HEIGHT);
    addModel(
      group,
      "counter",
      { ...spec, color: catalogColor("kitchen-counter"), bare: true, hood: type === "stove" },
      scaleY,
      { baseHeight: COUNTER_HEIGHT },
    );
    const depth = Math.min(0.45, spec.depth - 0.06);
    const back = 0.06;
    const wallGap = spec.depth / 2 - depth / 2 - back < 0 ? 0 : back;
    addModel(
      group,
      type,
      { ...spec, width: Math.min(spec.width - 0.04, type === "stove" ? 0.75 : 0.8), depth, wallGap },
      scaleY,
      { z: spec.depth / 2 - depth / 2 - wallGap, baseHeight: COUNTER_HEIGHT },
    );
  }

  /** 参考热水器从地面到机身顶部的高度 (m)，落地的旧家具按它缩放。 */
  const WATER_HEATER_FLOOR_HEIGHT = 2.18;

  function buildReferenceModel(
    group: THREE.Group,
    item: Furniture3DItem,
    entry: ProceduralFurnitureCatalogItem,
    options?: ProceduralFurnitureOptions,
  ) {
    const w = Math.max(0.2, item.width);
    const d = Math.max(0.05, item.depth);
    const h = Math.max(0.02, item.height);
    const spec: Floorplan3dModelSpec = {
      width: w,
      depth: d,
      color: entry.color,
      seed: seedOf(item),
      envMap: options?.envMap,
      keepWallClear: options?.keepWallClear,
      double: entry.key === "vanity-double" || entry.key === "fridge-french",
    };
    const referenceHeight = entry.heightMm / 1000;
    const scaleY = h / referenceHeight;

    switch (entry.model) {
      case "bed":
        if (h >= 0.6) addModel(group, "bed", spec, scaleY);
        else fitModelHeight(addModel(group, "bed", { ...spec, low: true }), h);
        break;
      case "dresser":
        buildDresser(group, h, spec);
        break;
      case "wardrobe":
      case "bookshelf":
        addModel(group, entry.model, { ...spec, height: h });
        break;
      case "cabinet":
      case "shoecab":
      case "counter":
        // 参考项目的矮柜只有约 1m 高，高柜改用同系列的通高柜门，避免拉长变形
        if (scaleY > MAX_STRETCH) addModel(group, "wardrobe", { ...spec, height: h });
        else addModel(group, entry.model, spec, scaleY, { baseHeight: referenceHeight });
        break;
      case "vanity":
        addModel(group, "vanity", spec, baseScale(h, referenceHeight), { baseHeight: referenceHeight });
        break;
      case "tvstand":
        // 柜体高到挡住电视时不再画电视
        addModel(group, "tvstand", { ...spec, keepWallClear: spec.keepWallClear || h > 1.2 }, scaleY, { baseHeight: referenceHeight });
        break;
      case "stove":
      case "ksink":
        buildCounterUnit(group, entry.model, h, spec);
        break;
      case "toilet": {
        // 品类尺寸含使用空间，洁具本身按参考尺寸靠墙摆放
        const depth = Math.min(d, 0.7);
        addModel(group, "toilet", { ...spec, width: Math.min(w, 0.4), depth }, scaleY, { z: (d - depth) / 2 });
        break;
      }
      case "roundtable":
        addModel(group, "roundtable", spec, scaleY).scale.z = d / w;
        break;
      case "plant":
        fitModelHeight(addModel(group, "plant", { ...spec, height: Math.max(0.4, h) }), h);
        break;
      case "crib":
      case "beanbag":
      case "treadmill":
      case "acwall":
      case "tv":
        fitModelHeight(addModel(group, entry.model, spec), h);
        break;
      case "officechair":
        if (h >= 1.2) addModel(group, "officechair", spec, scaleY);
        else fitModelHeight(addModel(group, "officechair", { ...spec, low: true }), h);
        break;
      case "waterheater":
        // 参考模型按挂墙标高绘制；挂墙或高度只是机身尺寸时落到家具自身范围内，与选中框一致
        if (item.isWallMounted) fitModelHeight(addModel(group, "waterheater", { ...spec, low: true }), h);
        else if (h >= 1.2) addModel(group, "waterheater", spec, h / WATER_HEATER_FLOOR_HEIGHT);
        else fitModelHeight(addModel(group, "waterheater", { ...spec, low: h < 0.6 }), h);
        break;
      case "baycushion":
        // 参考模型的长边沿深度方向；飘窗垫横放时转 90°，靠枕落在左右两端
        if (w > d) addModel(group, "baycushion", { ...spec, width: d, depth: w }, scaleY).rotation.y += Math.PI / 2;
        else addModel(group, "baycushion", spec, scaleY);
        break;
      case "rug":
        addModel(group, "rug", spec);
        break;
      default:
        addModel(group, entry.model, spec, scaleY);
    }
  }

  function catalogColor(key: ProceduralModelKey): string {
    return CATALOG_BY_KEY.get(key)?.color ?? "#e2cfb4";
  }

  /** 座位数与桌椅位置同 2D 图例（plan-editor 的 diningSet）：餐椅分列桌子前后两侧，略插入桌下。 */
  function layoutDiningSet(w: number, d: number): DiningSetLayout {
    const perSide = diningSeats({ width: Math.round(w * 1000) }) / 2;
    const tableW = w - 2 * Math.min(0.08, w * 0.05);
    const tableD = Math.min(0.9, d * 0.5);
    const depth = Math.min(0.5, (d - tableD) / 2 + 0.1, d / 2);
    const width = Math.min(0.45, tableW / perSide - 0.1);
    const chairs: DiningSetLayout["chairs"] = [];
    for (let i = 0; i < perSide; i += 1) {
      const x = (tableW * (i + 0.5)) / perSide - tableW / 2;
      for (const side of [-1, 1]) {
        chairs.push({ x, z: (side * (d - depth)) / 2, rotationY: side === 1 ? 0 : Math.PI, width, depth });
      }
    }
    return { tableW, tableD, chairs };
  }

  // ============================================================================
  // 参考项目没有的品类：窗帘、衣帽架、未命名软装与挂墙装饰
  // ============================================================================

  function mat(
    color: number,
    roughness = 0.72,
    metalness = 0.03,
    extra: Record<string, unknown> = {},
  ): THREE.MeshStandardMaterial {
    return new THREE.MeshStandardMaterial({ color, roughness, metalness, ...extra });
  }

  function rbox(
    parent: THREE.Object3D,
    w: number,
    h: number,
    d: number,
    x: number,
    y: number,
    z: number,
    material: THREE.Material,
    radius = 0.014,
    segments = 3,
  ): THREE.Mesh {
    const safeW = Math.max(0.006, w);
    const safeH = Math.max(0.006, h);
    const safeD = Math.max(0.006, d);
    const maxR = Math.min(safeW, safeH, safeD) * 0.45;
    const r = Math.max(0.002, Math.min(radius, maxR));
    const mesh = new THREE.Mesh(
      new THREE.RoundedBoxGeometry(safeW, safeH, safeD, segments, r),
      material,
    );
    mesh.position.set(x, y, z);
    parent.add(mesh);
    return mesh;
  }

  function cyl(
    parent: THREE.Object3D,
    rTop: number,
    rBot: number,
    h: number,
    x: number,
    y: number,
    z: number,
    material: THREE.Material,
    radialSegments = 16,
  ): THREE.Mesh {
    const mesh = new THREE.Mesh(
      new THREE.CylinderGeometry(Math.max(0.003, rTop), Math.max(0.003, rBot), Math.max(0.004, h), radialSegments),
      material,
    );
    mesh.position.set(x, y, z);
    parent.add(mesh);
    return mesh;
  }

  function sphere(
    parent: THREE.Object3D,
    r: number,
    x: number,
    y: number,
    z: number,
    material: THREE.Material,
    sx = 1,
    sy = 1,
    sz = 1,
  ): THREE.Mesh {
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(Math.max(0.005, r), 16, 12), material);
    mesh.position.set(x, y, z);
    mesh.scale.set(sx, sy, sz);
    parent.add(mesh);
    return mesh;
  }

  function rod(
    parent: THREE.Object3D,
    from: [number, number, number],
    to: [number, number, number],
    radius: number,
    material: THREE.Material,
    radialSegments = 10,
  ): THREE.Mesh {
    const a = new THREE.Vector3(from[0], from[1], from[2]);
    const b = new THREE.Vector3(to[0], to[1], to[2]);
    const dir = new THREE.Vector3().subVectors(b, a);
    const len = Math.max(0.005, dir.length());
    const mesh = new THREE.Mesh(
      new THREE.CylinderGeometry(radius, radius, len, radialSegments),
      material,
    );
    const mid = new THREE.Vector3().addVectors(a, b).multiplyScalar(0.5);
    mesh.position.set(mid.x, mid.y, mid.z);
    mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
    parent.add(mesh);
    return mesh;
  }

  /** 未说明具体物品的软装：按实际尺寸绘制的中性摆件。 */
  function buildSoftDecor(group: THREE.Group, w: number, h: number, d: number, color: number) {
    const baseMat = mat(0xc9bfb0, 0.8, 0.02);
    const baseH = Math.min(0.04, h * 0.12);
    rbox(group, w, baseH, d, 0, baseH / 2, 0, baseMat, 0.01);
    rbox(group, w * 0.96, h - baseH, d * 0.96, 0, baseH + (h - baseH) / 2, 0, mat(color || 0x9cb39e, 0.86, 0.0), 0.03);
  }

  function buildCurtain(group: THREE.Group, w: number, h: number, d: number, style?: "drape" | "sheer") {
    const isDrape = style !== "sheer";
    const rodMat = mat(0x7a7e85, 0.38, 0.45);
    cyl(group, 0.012, 0.012, w + 0.06, 0, h + 0.012, 0, rodMat, 12).rotation.z = Math.PI / 2;

    const sheerMat = mat(0xfbf8f2, 0.92, 0.0, {
      transparent: true,
      opacity: isDrape ? 0.34 : 0.48,
      depthWrite: false,
    });
    rbox(group, w * 0.96, h, 0.014, 0, h / 2, d * 0.25, sheerMat, 0.004, 1);

    if (isDrape) {
      const panelW = Math.min(0.44, Math.max(0.2, w * 0.24));
      const pleats = 6;
      const pleatStep = panelW / pleats;
      const pleatR = pleatStep * 0.62;
      const drapeZ = -d * 0.16;
      const lightFabric = mat(0xd2c6b4, 0.94, 0.0);
      const deepFabric = mat(0xc2b49f, 0.95, 0.0);

      for (const dirX of [-1, 1] as const) {
        const outerEdgeX = dirX * (w / 2);
        for (let i = 0; i < pleats; i += 1) {
          const px = outerEdgeX - dirX * (pleatStep * (i + 0.5));
          const waveOffset = (i % 2 === 0 ? 1 : -1) * 0.014;
          const pleatMesh = cyl(
            group,
            pleatR,
            pleatR * 1.08,
            h,
            px,
            h / 2,
            drapeZ + waveOffset,
            i % 2 === 0 ? lightFabric : deepFabric,
            10,
          );
          pleatMesh.scale.set(0.92, 1, 1.15);
        }
      }
    }
  }

  function buildCoatRack(group: THREE.Group, w: number, h: number, d: number) {
    const r = Math.min(w, d) / 2;
    const wood = mat(0xa88762, 0.66, 0.02);
    const marble = mat(0xe9e5de, 0.38, 0.05);

    cyl(group, r * 0.72, r * 0.78, 0.036, 0, 0.018, 0, marble, 20);
    cyl(group, 0.02, 0.028, h - 0.06, 0, (h - 0.06) / 2 + 0.036, 0, wood, 12);
    for (let i = 0; i < 6; i += 1) {
      const ang = (i * Math.PI * 2) / 6;
      const hy = h - 0.12 - (i % 2) * 0.14;
      rod(group, [0, hy, 0], [Math.cos(ang) * r * 0.65, hy + 0.12, Math.sin(ang) * r * 0.65], 0.01, wood, 8);
    }
  }

  function buildWallDecor(group: THREE.Group, w: number, h: number, d: number, key: ProceduralModelKey, color: number) {
    if (key === "wall-art" || key === "wall-mirror") {
      const border = Math.min(0.03, w * 0.14, h * 0.14);
      rbox(group, w, h, Math.max(0.018, d * 0.85), 0, h / 2, d * 0.05, mat(color || 0x8f7355, 0.68, 0.05), 0.008, 2);
      if (key === "wall-mirror") {
        rbox(group, w - border * 2, h - border * 2, 0.008, 0, h / 2, -d * 0.42, mat(0xdfeaee, 0.1, 0.45), 0.004, 1);
      } else {
        rbox(group, w - border * 2, h - border * 2, 0.008, 0, h / 2, -d * 0.42, mat(0xf3ece0, 0.9, 0.0), 0.004, 1);
        rbox(group, w * 0.48, h * 0.48, 0.006, 0, h / 2, -d * 0.48, mat(0x9fb0a3, 0.92, 0.0), 0.004, 1);
      }
      return;
    }
    if (key === "wall-lamp") {
      rbox(group, w * 0.48, h * 0.48, Math.max(0.018, d * 0.22), 0, h / 2, d * 0.36, mat(0xb89a6a, 0.4, 0.6), 0.008);
      const shadeR = Math.min(w, d * 0.8) / 2;
      cyl(
        group,
        shadeR * 0.76,
        shadeR,
        h,
        0,
        h / 2,
        -d / 2 + shadeR,
        mat(color || 0xf3e3c3, 0.68, 0.0, { emissive: 0xffe2ad, emissiveIntensity: 0.45 }),
        18,
      );
      return;
    }
    // wall-shelf
    const shelfMat = mat(color || 0xb58f67, 0.68, 0.02);
    rbox(group, w, Math.max(0.028, h), d, 0, Math.max(0.028, h) / 2, 0, shelfMat, 0.008);
    // 置物架上点缀两本小书与小摆件
    rbox(group, 0.03, 0.16, d * 0.65, -w * 0.22, h + 0.08, 0, mat(0x6d7f6a, 0.82, 0.02), 0.004, 1);
    rbox(group, 0.026, 0.14, d * 0.62, -w * 0.18, h + 0.07, 0, mat(0xb9856c, 0.82, 0.02), 0.004, 1);
    sphere(group, 0.045, w * 0.2, h + 0.045, 0, mat(0xece4d8, 0.45, 0.05));
  }

  /** 构建程序化 3D 家具模型：60 款参考模型，加上项目独有的品类。 */
  return function buildFurniture3D(
    item: Furniture3DItem,
    options?: ProceduralFurnitureOptions,
  ): G {
    const group = new THREE.Group();
    const w = Math.max(0.05, item.width);
    const h = Math.max(0.02, item.height);
    const d = Math.max(0.02, item.depth);
    const key = resolveProceduralModelKey(item);
    group.userData.proceduralModelKey = key;

    const entry = CATALOG_BY_KEY.get(key);
    if (entry) {
      buildReferenceModel(group, item, entry, options);
    } else {
      switch (key) {
        case "open_shower": {
          const showerEntry = CATALOG_BY_KEY.get("shower");
          if (showerEntry) buildReferenceModel(group, item, { ...showerEntry, key: "open_shower", model: "open_shower" }, options);
          break;
        }
        case "dining-set":
          buildDiningSet(group, w, h, d, { width: w, depth: d, color: "", seed: seedOf(item), envMap: options?.envMap });
          break;
        case "curtain":
          buildCurtain(group, w, h, d, item.curtainStyle);
          break;
        case "coat-rack":
          buildCoatRack(group, w, h, d);
          break;
        case "soft-decor":
          buildSoftDecor(group, w, h, d, item.color);
          break;
        default:
          buildWallDecor(group, w, h, d, key, item.color);
      }
    }

    return group;
  }
}
