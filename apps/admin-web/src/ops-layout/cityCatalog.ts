/** 热门城市（与示例图一致）；仅展示目录里实际存在的项。 */
export const POPULAR_CITY_NAMES = [
  "北京",
  "上海",
  "广州",
  "深圳",
  "成都",
  "重庆",
  "杭州",
  "武汉",
  "西安",
  "天津",
  "苏州",
  "南京",
  "郑州",
  "长沙",
  "东莞",
  "沈阳",
  "青岛",
  "合肥",
  "佛山",
] as const;

/** 常见城市拼音首字母，用于 A–Z 索引；未收录的城市归入「其他」。 */
const CITY_INITIAL: Record<string, string> = {
  北京: "B",
  上海: "S",
  天津: "T",
  重庆: "C",
  广州: "G",
  深圳: "S",
  东莞: "D",
  佛山: "F",
  珠海: "Z",
  中山: "Z",
  惠州: "H",
  江门: "J",
  湛江: "Z",
  茂名: "M",
  肇庆: "Z",
  梅州: "M",
  汕头: "S",
  潮州: "C",
  揭阳: "J",
  清远: "Q",
  韶关: "S",
  河源: "H",
  阳江: "Y",
  云浮: "Y",
  杭州: "H",
  宁波: "N",
  温州: "W",
  嘉兴: "J",
  湖州: "H",
  绍兴: "S",
  金华: "J",
  衢州: "Q",
  舟山: "Z",
  台州: "T",
  丽水: "L",
  南京: "N",
  苏州: "S",
  无锡: "W",
  常州: "C",
  南通: "N",
  扬州: "Y",
  镇江: "Z",
  徐州: "X",
  盐城: "Y",
  淮安: "H",
  连云港: "L",
  泰州: "T",
  宿迁: "S",
  合肥: "H",
  芜湖: "W",
  蚌埠: "B",
  淮南: "H",
  马鞍山: "M",
  淮北: "H",
  铜陵: "T",
  安庆: "A",
  黄山: "H",
  滁州: "C",
  阜阳: "F",
  宿州: "S",
  六安: "L",
  亳州: "B",
  池州: "C",
  宣城: "X",
  成都: "C",
  武汉: "W",
  西安: "X",
  郑州: "Z",
  长沙: "C",
  沈阳: "S",
  青岛: "Q",
  大连: "D",
  厦门: "X",
  福州: "F",
  济南: "J",
  昆明: "K",
  贵阳: "G",
  南宁: "N",
  海口: "H",
  三亚: "S",
  石家庄: "S",
  太原: "T",
  呼和浩特: "H",
  哈尔滨: "H",
  长春: "C",
  南昌: "N",
  兰州: "L",
  西宁: "X",
  银川: "Y",
  乌鲁木齐: "W",
  拉萨: "L",
};

export interface CatalogCity {
  id: number;
  name: string;
  provinceId: number;
  provinceName: string;
}

export function stripCitySuffix(name: string): string {
  return name.replace(/(市|地区|盟|自治州|特别行政区)$/u, "");
}

export function cityInitial(name: string): string {
  const bare = stripCitySuffix(name);
  return CITY_INITIAL[bare] ?? CITY_INITIAL[name] ?? "#";
}

export function matchesPopular(name: string): boolean {
  const bare = stripCitySuffix(name);
  return POPULAR_CITY_NAMES.some((item) => item === bare || item === name || name.startsWith(item));
}

export const LETTERS = [
  ..."ABCDEFGHIJKLMNOPQRSTUVWXYZ".split(""),
  "港澳台",
] as const;
