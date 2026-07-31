// Node 25 暴露的实验性 localStorage 会覆盖 jsdom 实现，但未配置
// --localstorage-file 时其值为 undefined。测试统一安装一个最小 Storage，
// 避免认证用例依赖执行机的 Node 启动参数。
if (typeof window !== "undefined" && !window.localStorage) {
  const values = new Map<string, string>();
  const storage: Storage = {
    get length() {
      return values.size;
    },
    clear() {
      values.clear();
    },
    getItem(key) {
      return values.get(key) ?? null;
    },
    key(index) {
      return [...values.keys()][index] ?? null;
    },
    removeItem(key) {
      values.delete(key);
    },
    setItem(key, value) {
      values.set(key, String(value));
    },
  };
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: storage,
  });
}
