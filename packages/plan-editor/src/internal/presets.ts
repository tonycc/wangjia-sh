import { OPEN_SHOWER_PRESET } from "./shower";
import { catalog } from "./layout-candidates";
export function presets(category: string) {
  if (!catalog.categories[category]) return [];
  if(category==="shower")return [{id:"shower-1",label:"独立淋浴房",color:0xcad1c8},{id:"shower-2",label:"独立淋浴房（深色）",color:0xa88e73},{id:OPEN_SHOWER_PRESET,label:"开放式淋浴区",color:0xdceaf4}];
  return [{ id: `${category}-1`, label: "自然浅色", color: 0xcad1c8 }, { id: `${category}-2`, label: "暖木深色", color: 0xa88e73 }];
}
export const presetColor = (category: string, id: string) => presets(category).find(p => p.id === id)?.color;
