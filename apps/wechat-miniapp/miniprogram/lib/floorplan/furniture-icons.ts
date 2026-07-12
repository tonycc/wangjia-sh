// 家具名 -> 俯视图标路径(生成物,勿手改;改 scripts/gen_furniture_icons.py 后重新生成)。
// 图标正面朝下(+y),渲染按 orientation 旋转;缺图回退色块。
export const FURNITURE_ICONS: Record<string, string> = {
  "沙发": "/assets/furniture-icons/sofa.svg",
  "茶几": "/assets/furniture-icons/coffee-table.svg",
  "电视柜": "/assets/furniture-icons/tv-cabinet.svg",
  "床": "/assets/furniture-icons/bed.svg",
  "床头柜": "/assets/furniture-icons/nightstand.svg",
  "衣柜": "/assets/furniture-icons/wardrobe.svg",
  "儿童床": "/assets/furniture-icons/kids-bed.svg",
  "书桌": "/assets/furniture-icons/desk.svg",
  "书架": "/assets/furniture-icons/bookshelf.svg",
  "座椅": "/assets/furniture-icons/chair.svg",
  "餐桌": "/assets/furniture-icons/dining-table.svg",
  "餐椅": "/assets/furniture-icons/dining-chair.svg",
  "餐边柜": "/assets/furniture-icons/sideboard.svg",
  "橱柜": "/assets/furniture-icons/kitchen-cabinet.svg",
  "灶台": "/assets/furniture-icons/stove.svg",
  "水槽": "/assets/furniture-icons/sink.svg",
  "马桶": "/assets/furniture-icons/toilet.svg",
  "洗手台": "/assets/furniture-icons/washbasin.svg",
  "淋浴": "/assets/furniture-icons/shower.svg",
  "休闲椅": "/assets/furniture-icons/lounge-chair.svg",
  "洗衣机": "/assets/furniture-icons/washing-machine.svg",
  "鞋柜": "/assets/furniture-icons/shoe-cabinet.svg",
  "挂衣架": "/assets/furniture-icons/coat-rack.svg",
  "储物柜": "/assets/furniture-icons/storage-cabinet.svg",
};

// 家具名 -> 照片级俯视贴图(COS 公读静态素材,离线 AI 生成一次性入库)。
// 仅收录真俯视合格的软装/卫浴类;柜体类按彩平惯例继续用 SVG 简图。
// 加载失败由渲染层回退 FURNITURE_ICONS 的本地 SVG。
const FURNITURE_PHOTO_BASE =
  "https://wj-control-pic-1255807932.cos.ap-guangzhou.myqcloud.com/assets/furniture-photos/v2";

export const FURNITURE_PHOTOS: Record<string, string> = {
  "床": `${FURNITURE_PHOTO_BASE}/bed.png`,
  "儿童床": `${FURNITURE_PHOTO_BASE}/kids-bed.png`,
  "床头柜": `${FURNITURE_PHOTO_BASE}/nightstand.png`,
  "沙发": `${FURNITURE_PHOTO_BASE}/sofa.png`,
  "茶几": `${FURNITURE_PHOTO_BASE}/coffee-table.png`,
  "书桌": `${FURNITURE_PHOTO_BASE}/desk.png`,
  "餐桌": `${FURNITURE_PHOTO_BASE}/dining-table.png`,
  "餐椅": `${FURNITURE_PHOTO_BASE}/dining-chair.png`,
  "座椅": `${FURNITURE_PHOTO_BASE}/chair.png`,
  "休闲椅": `${FURNITURE_PHOTO_BASE}/lounge-chair.png`,
  "淋浴": `${FURNITURE_PHOTO_BASE}/shower.png`,
  "水槽": `${FURNITURE_PHOTO_BASE}/sink.png`,
  "灶台": `${FURNITURE_PHOTO_BASE}/stove.png`,
  "马桶": `${FURNITURE_PHOTO_BASE}/toilet.png`,
  "洗手台": `${FURNITURE_PHOTO_BASE}/washbasin.png`,
};
