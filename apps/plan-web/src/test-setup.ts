// jsdom 没有 matchMedia。
window.matchMedia ??= ((query: string) => ({
  matches: false,
  media: query,
  addEventListener() {},
  removeEventListener() {},
})) as unknown as typeof window.matchMedia;
HTMLImageElement.prototype.decode ??= async () => {};
// 新版 Node 自带的 localStorage 未配置时为空，会盖住 jsdom 的实现。
if (!window.localStorage) {
  const items = new Map<string, string>();
  Object.defineProperty(window, "localStorage", {
    value: {
      getItem: (key: string) => items.get(key) ?? null,
      setItem: (key: string, value: string) => void items.set(key, value),
      removeItem: (key: string) => void items.delete(key),
      clear: () => items.clear(),
    },
  });
}
