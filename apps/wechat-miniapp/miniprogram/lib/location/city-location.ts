// 模糊位置 → 城市匹配。
// 仅在端内使用城市中心点做近邻判断，不上传或持久化用户经纬度。
// 中心点用于城市级近似匹配，不代表行政区边界；距离过远时返回 null，交回手动选城。

export interface LocationCity {
  name: string;
}

export interface LocationProvince {
  cities?: LocationCity[];
}

export interface CatalogCityMatch {
  cityIndex: number;
  cityName: string;
  distanceKm: number;
  provinceIndex: number;
}

type CityCenter = readonly [longitude: number, latitude: number];

const CITY_CENTERS: Record<string, CityCenter> = {
  北京: [116.4074, 39.9042],
  上海: [121.4737, 31.2304],
  天津: [117.2009, 39.0842],
  重庆: [106.5516, 29.563],
  广州: [113.2644, 23.1291],
  深圳: [114.0579, 22.5431],
  东莞: [113.7518, 23.0207],
  佛山: [113.1214, 23.0215],
  珠海: [113.5767, 22.2707],
  惠州: [114.4162, 23.1115],
  中山: [113.3928, 22.5176],
  江门: [113.0819, 22.5787],
  汕头: [116.6822, 23.3535],
  湛江: [110.3594, 21.2707],
  南宁: [108.3669, 22.817],
  桂林: [110.29, 25.2736],
  海口: [110.1983, 20.044],
  三亚: [109.5121, 18.2528],
  福州: [119.2965, 26.0745],
  厦门: [118.0894, 24.4798],
  泉州: [118.6757, 24.8741],
  杭州: [120.1551, 30.2741],
  宁波: [121.5503, 29.8746],
  温州: [120.6994, 27.9943],
  嘉兴: [120.7555, 30.7461],
  绍兴: [120.5802, 30.0303],
  金华: [119.6474, 29.0792],
  台州: [121.4208, 28.6564],
  南京: [118.7969, 32.0603],
  苏州: [120.5853, 31.2989],
  无锡: [120.3119, 31.4912],
  常州: [119.9741, 31.8112],
  南通: [120.8943, 31.9802],
  扬州: [119.4128, 32.3942],
  徐州: [117.2841, 34.2058],
  合肥: [117.2272, 31.8206],
  芜湖: [118.4331, 31.3529],
  济南: [117.1201, 36.6512],
  青岛: [120.3826, 36.0671],
  烟台: [121.4479, 37.4638],
  潍坊: [119.1618, 36.7069],
  临沂: [118.3564, 35.1047],
  郑州: [113.6254, 34.7466],
  洛阳: [112.454, 34.6197],
  武汉: [114.3054, 30.5931],
  宜昌: [111.2865, 30.6919],
  长沙: [112.9388, 28.2282],
  株洲: [113.1339, 27.8274],
  南昌: [115.8582, 28.6829],
  赣州: [114.935, 25.8318],
  成都: [104.0665, 30.5723],
  绵阳: [104.6796, 31.4675],
  贵阳: [106.6302, 26.6477],
  昆明: [102.8329, 24.8801],
  大理: [100.2676, 25.6065],
  拉萨: [91.1409, 29.6456],
  西安: [108.9398, 34.3416],
  兰州: [103.8343, 36.0611],
  西宁: [101.7782, 36.6171],
  银川: [106.2309, 38.4872],
  乌鲁木齐: [87.6168, 43.8256],
  呼和浩特: [111.7492, 40.8426],
  太原: [112.5489, 37.8706],
  石家庄: [114.5149, 38.0428],
  唐山: [118.1802, 39.6309],
  秦皇岛: [119.6005, 39.9354],
  保定: [115.4646, 38.874],
  沈阳: [123.4315, 41.8057],
  大连: [121.6147, 38.914],
  长春: [125.3235, 43.8171],
  哈尔滨: [126.5349, 45.8038],
  香港: [114.1694, 22.3193],
  澳门: [113.5439, 22.1987],
};

const EARTH_RADIUS_KM = 6371;

export function normalizeCityName(name: string): string {
  return name
    .trim()
    .replace(
      /(特别行政区|维吾尔自治区|壮族自治区|回族自治区|自治区|自治州|地区|盟|市)$/u,
      "",
    );
}

function toRadians(degrees: number): number {
  return (degrees * Math.PI) / 180;
}

export function locationDistanceKm(
  latitudeA: number,
  longitudeA: number,
  latitudeB: number,
  longitudeB: number,
): number {
  const latitudeDelta = toRadians(latitudeB - latitudeA);
  const longitudeDelta = toRadians(longitudeB - longitudeA);
  const latitudeARad = toRadians(latitudeA);
  const latitudeBRad = toRadians(latitudeB);
  const haversine =
    Math.sin(latitudeDelta / 2) ** 2 +
    Math.cos(latitudeARad) *
      Math.cos(latitudeBRad) *
      Math.sin(longitudeDelta / 2) ** 2;
  return 2 * EARTH_RADIUS_KM * Math.asin(Math.sqrt(haversine));
}

export function findNearestCatalogCity(
  provinces: LocationProvince[],
  latitude: number,
  longitude: number,
  maxDistanceKm = 80,
): CatalogCityMatch | null {
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) {
    return null;
  }

  let nearest: CatalogCityMatch | null = null;
  for (let provinceIndex = 0; provinceIndex < provinces.length; provinceIndex += 1) {
    const cities = provinces[provinceIndex].cities ?? [];
    for (let cityIndex = 0; cityIndex < cities.length; cityIndex += 1) {
      const city = cities[cityIndex];
      const center = CITY_CENTERS[normalizeCityName(city.name)];
      if (!center) {
        continue;
      }
      const distanceKm = locationDistanceKm(
        latitude,
        longitude,
        center[1],
        center[0],
      );
      if (!nearest || distanceKm < nearest.distanceKm) {
        nearest = {
          cityIndex,
          cityName: city.name,
          distanceKm,
          provinceIndex,
        };
      }
    }
  }

  return nearest && nearest.distanceKm <= maxDistanceKm ? nearest : null;
}
