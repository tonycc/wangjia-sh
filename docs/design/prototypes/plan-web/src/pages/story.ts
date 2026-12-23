/**
 * 首页的主线：同一个家随滚动从户型图长成房子，再拆墙、换款式，最后凑近看。
 * 只控制画面，用户不能操作。每一幕先「进场」（画面滚进来），再「停留」（内容不动，房子变化）。
 */
import * as THREE from "three";
import { buildPlanScene3DData, type PlanScene3DData } from "@plan-editor-vue/planScene3d";
import { mergeFurnitureMeshes } from "@plan-editor-vue/planScene3dFurniture";
import { openDraft, type PlanDraft } from "../draft";
import { sampleHome, snapshotOf } from "../server";

export const ACTS = ["hero", "find", "place", "wall", "swap", "look"] as const;

/* ---------- 房子的几个状态 ---------- */
const KITCHEN_WALL = { x: 8.1, from: 3.9, to: 6.6 };
const NEW_WALL = { y: 7.9, from: 6.9, to: 8.1 };

function states(): PlanScene3DData[] {
  const draft = sampleHome();
  const living = () => Object.keys(draft.document.rooms).find((id) => draft.document.rooms[id].type === "living_dining")!;
  const find = (category: string) => Object.keys(draft.document.furniture).find((id) => draft.document.furniture[id].categoryId === category);
  const take = (current: PlanDraft) => buildPlanScene3DData(openDraft(snapshotOf("sz-sunshine-2"), current.document).document);
  const swap = (category: string, presetId: string, width: number, depth: number, height: number) => {
    const id = find(category);
    if (id) draft.kernel.replace(id, { categoryId: category, presetId, width, depth, height });
  };
  const list: PlanScene3DData[] = [];
  draft.kernel.setRoomWall(living(), null);
  list.push(take(draft));

  const { nodes, walls } = draft.document;
  const kitchen = Object.keys(walls).find((id) => {
    const [a, b] = [nodes[walls[id].a], nodes[walls[id].b]];
    return a.x === 8100 && b.x === 8100 && Math.min(a.y, b.y) === 3900 && Math.max(a.y, b.y) === 6600;
  })!;
  draft.kernel.removeWall(kitchen);
  list.push(take(draft));
  draft.kernel.addWall({ x: 8100, y: 7900 }, { x: 6900, y: 7900 }, { structure: "partition", thickness: 120 });
  list.push(take(draft));

  draft.kernel.setRoomWall(living(), "wall-wood-1");
  swap("sofa", "sofa-1", 2400, 950, 820);
  swap("plant", "plant-1", 500, 500, 1000);
  list.push(take(draft));

  draft.kernel.setRoomWall(living(), "wall-paint-beige");
  swap("sofa", "style:sofa-corner", 2800, 1700, 820);
  swap("plant", "style:plant-large", 700, 700, 1580);
  list.push(take(draft));
  return list;
}

/* ---------- 镜头 ---------- */
interface Pose {
  /** 绕房子的角度、与竖直方向的夹角、距离（米）。 */
  turn: number;
  tilt: number;
  far: number;
  /** 看向的点：东、高、北（米）。 */
  to: [number, number, number];
  /** 画面整体右移、下移的比例。 */
  right: number;
  down: number;
  fov: number;
  /** 只留下这个范围（西、东、南、北，米），像剖面模型；缺省为整套房子。 */
  keep?: [number, number, number, number];
}
const WHOLE: NonNullable<Pose["keep"]> = [-1, 13, -3, 11.5];
/** 客厅和餐厅，去掉东墙和北侧，从东北方向能直接看进去。 */
const LIVING: NonNullable<Pose["keep"]> = [3.83, 8.03, -0.12, 6.42];
const INSIDE: NonNullable<Pose["keep"]> = [3.83, 8.3, -1.75, 5.8];
const HOUSE: [number, number, number] = [5.7, 0.25, 4.1];

function poses(aspect: number): Pose[] {
  if (aspect < 1.1) {
    const fit = Math.max(45, 21 / aspect);
    return [
      { turn: 0.5, tilt: 0.55, far: fit * 1.2, to: HOUSE, right: 0, down: 0.165, fov: 32 },
      { turn: 0, tilt: 0.001, far: fit * 1.16, to: HOUSE, right: 0, down: 0.17, fov: 32 },
      { turn: 0.62, tilt: 0.6, far: fit * 1.06, to: HOUSE, right: 0, down: 0.15, fov: 32 },
      { turn: -0.95, tilt: 0.62, far: fit * 1.08, to: [6.2, 0.4, 4.4], right: 0, down: 0.13, fov: 32 },
      { turn: -3.71, tilt: 0.86, far: 26, to: [5.9, 0.9, 3.3], right: 0, down: 0.13, fov: 32, keep: LIVING },
      { turn: -3.62, tilt: 1.45, far: 6.2, to: [5.3, 1.4, 1.2], right: 0, down: 0.06, fov: 62, keep: INSIDE },
    ];
  }
  const fit = Math.max(30, 50 / aspect);
  return [
    { turn: 0.5, tilt: 0.55, far: fit, to: HOUSE, right: 0.215, down: 0.02, fov: 32 },
    { turn: 0, tilt: 0.001, far: fit * 1.02, to: HOUSE, right: 0.17, down: 0, fov: 32 },
    { turn: 0.62, tilt: 0.6, far: fit, to: HOUSE, right: -0.19, down: 0.03, fov: 32 },
    { turn: -0.95, tilt: 0.64, far: fit * 0.97, to: [6.6, 0.4, 4.6], right: 0.24, down: 0.02, fov: 32 },
    { turn: -3.71, tilt: 0.88, far: 17.5, to: [5.9, 0.9, 3.3], right: -0.17, down: 0.02, fov: 32, keep: LIVING },
    { turn: -3.66, tilt: 1.47, far: 6.4 * Math.max(1, 1.6 / aspect), to: [5.2, 1.5, 1.2], right: 0.24, down: 0.08, fov: 56, keep: INSIDE },
  ];
}

const clamp = (value: number) => Math.min(1, Math.max(0, value));
const smooth = (value: number) => { const t = clamp(value); return t * t * (3 - 2 * t); };
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
const between = (value: number, from: number, to: number) => clamp((value - from) / (to - from));

/** 每一幕的进度，0 到 1。 */
export interface Beat {
  enter: number;
  stay: number;
}

const FALL = 460;
const STEP = 34;

/* eslint-disable @typescript-eslint/no-explicit-any -- 仓库里的 three 类型声明不全。 */
const { Box3, Group, Plane, Vector3 } = THREE as any;

/** 房子的一个状态：墙体门窗整组切换，家具按编号切换。 */
interface Stage {
  shell: any;
  ground: any;
  /** 要单独沉下或长出的墙。 */
  moving: any[];
  pieces: Map<string, any>;
  heights: Map<string, number>;
}

/** 门窗由许多小零件拼成，同色的合成一个再画。 */
function light(item: any) {
  if (!item.isGroup) {
    if (Array.isArray(item.material) && item.material.every((one: any) => one === item.material[0])) item.material = item.material[0];
    return item;
  }
  const same = new Map<string, any>();
  item.traverse((part: any) => {
    if (!part.isMesh) return;
    const { type, color, opacity, roughness, metalness } = part.material;
    const key = [type, color.getHex(), opacity, roughness, metalness, part.castShadow].join();
    part.material = same.get(key) ?? same.set(key, part.material).get(key);
  });
  return mergeFurnitureMeshes(item);
}

export function createStory(still: boolean) {
  const list = states();
  const center = list[0].bounds.center;
  const rank = new Map(
    list[0].furniture
      .map(({ id, position }) => ({ id, far: Math.hypot(position.x - center.x, position.z - center.z) }))
      .sort((a, b) => a.far - b.far)
      .map(({ id }, index) => [id, index]),
  );
  const total = rank.size;
  let view: Record<"camera" | "controls" | "scene" | "renderer", any> | null = null;
  const stages: Stage[] = [];
  /** 刚出现或换了款式的家具，从高处落下的开始时间。 */
  const drops = new Map<string, number>();
  let current = 0;
  let shown = "";
  const cuts = [[1, 0], [-1, 0], [0, -1], [0, 1]].map(([x, z]) => new Plane(new Vector3(x, 0, z)));

  function stateOf(beats: Beat[]): number {
    const [, , , wall, swap] = beats;
    if (swap.stay > 0.62) return 4;
    if (swap.stay > 0.2) return 3;
    if (wall.stay > 0.5 || swap.enter > 0) return 2;
    return wall.stay > 0.44 ? 1 : 0;
  }

  return {
    list,
    attach(ready: NonNullable<typeof view>) {
      view = ready;
      view.scene.background = null;
      view.renderer.clippingPlanes = cuts;
      view.renderer.shadowMap.autoUpdate = false;
      view.controls.enabled = false;
      view.controls.enableDamping = false;
    },
    /** 开场前把所有状态都搭好并各画一次，之后滚动时只切换显示，不再现搭。 */
    async prepare(show: (index: number) => Promise<void>) {
      if (!view) return;
      const { scene, camera, renderer } = view;
      const [structure, furniture] = scene.children.filter((item: any) => item.isGroup);
      const pieces = new Group();
      scene.add(pieces);
      let before = new Set<string>();
      for (const [index, { furniture: items }] of list.entries()) {
        await show(index);
        const shell = new Group();
        const stage: Stage = { shell, ground: null, moving: [], pieces: new Map(stages.at(-1)?.pieces), heights: new Map(items.map(({ id, position }) => [id, position.y])) };
        const marks = new Map<string, any>();
        for (const raw of [...structure.children]) {
          structure.remove(raw);
          const item = light(raw);
          shell.add(item);
          if (item.material?.type === "ShadowMaterial") {
            stage.ground = item;
            continue;
          }
          const box = new Box3().setFromObject(item);
          const span = [box.min.x, box.max.x, -box.max.z, -box.min.z];
          item.userData.span = span;
          item.userData.restY = item.position.y;
          marks.set([...span, box.min.y, box.max.y].map((value) => value.toFixed(2)).join(), item);
        }
        const inKitchen = ([x0, x1, n0, n1]: number[]) => x1 - x0 < 0.6 && Math.abs((x0 + x1) / 2 - KITCHEN_WALL.x) < 0.2 && n0 > KITCHEN_WALL.from - 0.2 && n1 < KITCHEN_WALL.to + 0.2;
        const inNew = ([x0, x1, n0, n1]: number[]) => n1 - n0 < 0.4 && Math.abs((n0 + n1) / 2 - NEW_WALL.y) < 0.15 && x0 > NEW_WALL.from - 0.2 && x1 < NEW_WALL.to + 0.2;
        // 拆掉的墙是下一个状态里没有的，新画的墙是上一个状态里没有的；墙角等保留的部分不动。
        if (index === 1) stages[0].moving = stages[0].shell.children.filter((item: any) => item.userData.span && inKitchen(item.userData.span) && !marks.has(item.userData.mark));
        if (index === 2) stage.moving = [...marks].filter(([mark, item]) => inNew(item.userData.span) && !before.has(mark)).map(([, item]) => item);
        for (const [mark, item] of marks) item.userData.mark = mark;
        before = new Set(marks.keys());
        // 只有换了款式的家具会重新搭，其余沿用上一个状态的。
        for (const node of [...furniture.children]) {
          pieces.add(node);
          stage.pieces.set(node.userData.furnitureId, node);
        }
        scene.add(shell);
        stages.push(stage);
      }
      renderer.shadowMap.needsUpdate = true;
      camera.position.set(center.x, 40, center.z + 20);
      camera.lookAt(center.x, 0, center.z);
      for (const cut of cuts) cut.constant = 100;
      renderer.render(scene, camera);
    },
    /** 开场：家具从客厅往外逐件落进空房子。 */
    begin(now: number) {
      if (!still) for (const [id, index] of rank) drops.set(id, now + index * STEP);
    },
    draw(beats: Beat[], now: number, size: { width: number; height: number }) {
      if (!view || !stages.length) return;
      const next = stateOf(beats);
      if (next !== current) {
        // 换款式时让变化的家具重新落下。
        if (!still) for (const [id, node] of stages[next].pieces) if (stages[current].pieces.get(id) !== node) drops.set(id, now);
        current = next;
      }
      const { camera, controls, scene, renderer } = view;
      const aspect = size.width / size.height;
      const stops = poses(aspect);
      let pose = stops[0];
      beats.slice(1).forEach(({ enter }, index) => {
        const to = stops[index + 1];
        const t = smooth(enter);
        if (!t) return;
        const one = (key: "turn" | "tilt" | "far" | "right" | "down" | "fov") => mix(pose[key], to[key], t);
        pose = { turn: one("turn"), tilt: one("tilt"), far: one("far"), right: one("right"), down: one("down"), fov: one("fov"), keep: (pose.keep ?? WHOLE).map((value, side) => mix(value, (to.keep ?? WHOLE)[side], t)) as Pose["keep"], to: pose.to.map((value, axis) => mix(value, to.to[axis], t)) as Pose["to"] };
      });
      const [, find, place, wall, swap, look] = beats;
      const sway = still ? 0 : 0.12 * Math.sin(now / 2600) * (1 - smooth(find.enter));
      // 停留时镜头也慢慢推进，画面不会静止。
      const turn = pose.turn + sway + (wall.stay - swap.enter) * 0.16 * Number(swap.enter < 1) + (swap.stay * 0.14 - look.enter * 0.14) + look.stay * 0.15;
      const far = pose.far * (1 - 0.1 * wall.stay * (1 - swap.enter));
      const [x, y, north] = pose.to;
      controls.target.set(x, y, -north);
      camera.position.set(x + far * Math.sin(pose.tilt) * Math.sin(turn), y + far * Math.cos(pose.tilt), -north + far * Math.sin(pose.tilt) * Math.cos(turn));
      camera.fov = pose.fov;
      camera.near = far > 12 ? 1 : 0.1;
      camera.setViewOffset(1000 * aspect, 1000, -pose.right * 1000 * aspect, -pose.down * 1000, 1000 * aspect, 1000);
      controls.update();
      const [west, east, south, top] = pose.keep ?? WHOLE;
      cuts[0].constant = -west;
      cuts[1].constant = east;
      cuts[2].constant = -south;
      cuts[3].constant = top;

      let changed = false;
      const put = (item: any, visible: boolean, y: number, scale = 1) => {
        if (item.visible === visible && (!visible || (item.position.y === y && item.scale.y === scale))) return;
        item.visible = visible;
        item.position.y = y;
        item.scale.y = scale;
        changed = true;
      };
      const stage = stages[current];
      for (const one of stages) put(one.shell, one === stage, 0, one === stage ? Math.min(1, Math.max(0.03, 1 - smooth(between(find.enter, 0.25, 0.95)) + smooth(between(place.enter, 0.25, 1)))) : 1);
      stage.ground.position.y = -0.004 / stage.shell.scale.y;
      // 拆掉的墙沉入地面，新画的墙从地面长出来。
      const gone = smooth(between(wall.stay, 0.04, 0.44));
      const grown = swap.enter > 0 ? 1 : smooth(between(wall.stay, 0.52, 0.86));
      for (const item of stage.shell.children) {
        const { span, restY } = item.userData;
        if (!span) continue;
        // 切掉的部分不只是看不见，也不该再投影子。
        const inside = span[1] > west + 0.05 && span[0] < east - 0.15 && span[3] > south && span[2] < top - 0.1;
        const down = !stage.moving.includes(item) ? 0 : current === 0 ? gone : 1 - grown;
        put(item, inside && down < 1, restY - down * 2.86);
      }
      const used = new Set(stage.pieces.values());
      for (const one of stages) for (const node of one.pieces.values()) if (!used.has(node)) put(node, false, 0);
      for (const [id, node] of stage.pieces) {
        const order = rank.get(id) ?? 0;
        // 收起时外圈先走，摆放时从客厅开始。
        const away = clamp(find.enter * 2.2 - (1 - order / total));
        const placed = place.stay > 0 || wall.enter > 0 ? clamp((place.stay * 1.18 * (total + 9) - order) / 9) : 0;
        const byScroll = place.enter > 0 ? 1 - placed : away;
        const started = drops.get(id);
        const byTime = started === undefined ? 0 : 1 - clamp((now - started) / FALL);
        if (started !== undefined && !byTime) drops.delete(id);
        const lift = Math.max(byScroll ** 2 * 5, byTime ** 3 * 1.8);
        const { x: nodeX, z: nodeZ } = node.position;
        const inside = nodeX > west && nodeX < east && -nodeZ > south && -nodeZ < top;
        put(node, inside && byScroll < 0.98 && !(started !== undefined && now < started), (stage.heights.get(id) ?? 0) + lift);
      }

      // 只有房子变了才重算影子，只有画面变了才重画。
      const { width, height } = renderer.domElement;
      const key = [turn, far, x, y, north, pose.tilt, pose.right, pose.down, pose.fov, west, east, south, top, width, height].join();
      if (!changed && key === shown) return;
      shown = key;
      if (changed) renderer.shadowMap.needsUpdate = true;
      renderer.render(scene, camera);
    },
    dispose() {
      for (const { shell, pieces } of stages) {
        for (const root of [shell, ...pieces.values()]) {
          root.traverse((item: any) => {
            item.geometry?.dispose();
            for (const one of [item.material ?? []].flat()) one.dispose();
          });
        }
      }
      stages.length = 0;
    },
  };
}
