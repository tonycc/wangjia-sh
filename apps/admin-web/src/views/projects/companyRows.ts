export interface CompanyLink {
  id: string;
  parentId: string | null;
}

export interface NamedCompanyLink extends CompanyLink {
  name: string;
}

export interface CountedCompanyLink extends CompanyLink {
  projectCount: number;
}

function childrenByParent<T extends CompanyLink>(rows: T[]): Map<string, T[]> {
  const children = new Map<string, T[]>();
  for (const row of rows) {
    if (!row.parentId) continue;
    const list = children.get(row.parentId) ?? [];
    list.push(row);
    children.set(row.parentId, list);
  }
  return children;
}

export function filterCompanyRows<T extends NamedCompanyLink>(rows: T[], keyword: string): T[] {
  const query = keyword.trim().toLocaleLowerCase();
  if (!query) return rows;
  const byId = new Map(rows.map((row) => [row.id, row]));
  const nameHits = rows.filter((row) => row.name.toLocaleLowerCase().includes(query));
  const matched = new Set<string>();
  for (const row of nameHits) {
    matched.add(row.id);
    let parentId = row.parentId;
    const seen = new Set<string>([row.id]);
    while (parentId && !seen.has(parentId) && byId.has(parentId)) {
      seen.add(parentId);
      matched.add(parentId);
      parentId = byId.get(parentId)?.parentId ?? null;
    }
  }
  const children = childrenByParent(rows);
  const stack = nameHits.map((row) => row.id);
  const expanded = new Set(stack);
  while (stack.length > 0) {
    const id = stack.pop();
    if (!id) continue;
    for (const child of children.get(id) ?? []) {
      if (expanded.has(child.id)) continue;
      expanded.add(child.id);
      matched.add(child.id);
      stack.push(child.id);
    }
  }
  return rows.filter((row) => matched.has(row.id));
}

export function rollupProjectCounts<T extends CountedCompanyLink>(rows: T[]): T[] {
  const children = childrenByParent(rows);
  const memo = new Map<string, number>();
  const visiting = new Set<string>();
  const total = (row: T): number => {
    const cached = memo.get(row.id);
    if (cached !== undefined) return cached;
    if (visiting.has(row.id)) return row.projectCount;
    visiting.add(row.id);
    let sum = row.projectCount;
    for (const child of children.get(row.id) ?? []) sum += total(child);
    visiting.delete(row.id);
    memo.set(row.id, sum);
    return sum;
  };
  return rows.map((row) => ({ ...row, projectCount: total(row) }));
}

export function subtreeIds(rootId: string, rows: CompanyLink[]): Set<string> {
  const children = childrenByParent(rows);
  const ids = new Set<string>();
  const stack = [rootId];
  while (stack.length > 0) {
    const id = stack.pop();
    if (!id || ids.has(id)) continue;
    ids.add(id);
    for (const child of children.get(id) ?? []) stack.push(child.id);
  }
  return ids;
}
