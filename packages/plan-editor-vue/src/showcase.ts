/** 首页等展示场景用的 3D 部件。单独入口：会引入 three，使用方应按需加载。 */
export { default as PlanScene3D, type SceneView } from "./PlanScene3D.vue";
export { buildPlanScene3DData, type PlanScene3DData } from "./planScene3d";
export { mergeFurnitureMeshes } from "./planScene3dFurniture";
