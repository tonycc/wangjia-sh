export interface ShowcaseRoom {
  roomName: string;
  shortName: string;
  image: string;
}

export interface ShowcaseCase {
  id: string;
  title: string;
  style: string;
  area: string;
  likes: number;
  price: string;
  cover: string;
  floorplanImage: string;
  rooms: ShowcaseRoom[];
}

const MODERN = "/assets/images/interior-modern.jpg";
const NATURAL = "/assets/images/interior-natural.jpg";
const URBAN = "/assets/images/interior-urban.jpg";
const BEDROOM = "/assets/images/interior-bedroom.jpg";
const KITCHEN = "/assets/images/interior-kitchen.jpg";
const BATHROOM = "/assets/images/interior-bathroom.jpg";

export const SHOWCASE_CASES: ShowcaseCase[] = [
  {
    id: "case-1",
    title: "现代简约三居室",
    style: "现代简约",
    area: "120㎡",
    likes: 128,
    price: "¥12.8万起",
    cover: MODERN,
    floorplanImage: "/assets/images/floorplan-a2.png",
    rooms: [
      { roomName: "客厅", shortName: "厅", image: MODERN },
      { roomName: "主卧", shortName: "卧", image: BEDROOM },
      { roomName: "次卧", shortName: "卧", image: URBAN },
      { roomName: "厨房", shortName: "厨", image: KITCHEN },
      { roomName: "卫生间", shortName: "卫", image: BATHROOM },
    ],
  },
  {
    id: "case-2",
    title: "原木北欧两居",
    style: "北欧",
    area: "89㎡",
    likes: 96,
    price: "¥9.6万起",
    cover: NATURAL,
    floorplanImage: "/assets/images/floorplan-b1.png",
    rooms: [
      { roomName: "客厅", shortName: "厅", image: NATURAL },
      { roomName: "主卧", shortName: "卧", image: BEDROOM },
      { roomName: "厨房", shortName: "厨", image: KITCHEN },
      { roomName: "卫生间", shortName: "卫", image: BATHROOM },
    ],
  },
];

export function findShowcaseCase(id: string): ShowcaseCase | undefined {
  return SHOWCASE_CASES.find((item) => item.id === id);
}
