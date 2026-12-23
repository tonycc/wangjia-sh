import type { Community } from "./api/client";

export interface City {
  id: number;
  name: string;
}

const CITY_KEY = "plan-web:city";
const COMMUNITY_KEY = "plan-web:communities";
const MAX_COMMUNITIES = 5;

function read<T>(key: string, valid: (value: unknown) => value is T): T | null {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) ?? "null");
    return valid(value) ? value : null;
  } catch {
    return null;
  }
}
function write(key: string, value: unknown) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // 无痕模式等环境不能写入，不影响使用。
  }
}

export const lastCity = () => read(CITY_KEY, (value): value is City => typeof (value as City | null)?.id === "number" && typeof (value as City).name === "string");
export const rememberCity = (city: City) => write(CITY_KEY, city);

export const recentCommunities = () => read(COMMUNITY_KEY, (value): value is Community[] => Array.isArray(value)) ?? [];
export const rememberCommunity = (community: Community) =>
  write(COMMUNITY_KEY, [community, ...recentCommunities().filter(({ community_id: id }) => id !== community.community_id)].slice(0, MAX_COMMUNITIES));
