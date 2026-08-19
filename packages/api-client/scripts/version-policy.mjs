// 契约包版本递增策略（纯函数，无副作用，供 check-version-bump.mjs 与单元测试共用）。
//
// 规则（与 packages/api-client/README.md 一致）：
// - 0.x 版本线（开发期）：破坏性契约变更递增 minor；
// - >=1.0.0 稳定版：破坏性契约变更必须递增 major；
// - patch 不承载任何契约变更。

export function parseSemver(version) {
  const match = /^(\d+)\.(\d+)\.(\d+)$/.exec(version);
  if (!match) {
    throw new Error(`版本号 ${version} 不是合法的 SemVer（x.y.z）`);
  }
  return { major: Number(match[1]), minor: Number(match[2]), patch: Number(match[3]) };
}

export function compareSemver(a, b) {
  for (const key of ["major", "minor", "patch"]) {
    if (a[key] !== b[key]) {
      return a[key] > b[key] ? 1 : -1;
    }
  }
  return 0;
}

// 破坏性契约变更时，版本递增是否符合策略。
export function hasValidBreakingBump(base, current) {
  if (current.major > base.major) {
    return true;
  }
  return base.major === 0 && current.major === 0 && current.minor > base.minor;
}
