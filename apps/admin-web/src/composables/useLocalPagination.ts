import { computed, ref, watch, type ComputedRef, type Ref, type WatchSource } from "vue";

type CollectionRef<T> = Ref<readonly T[]> | ComputedRef<readonly T[]>;

export function useLocalPagination<T>(
  items: CollectionRef<T>,
  resetSources: WatchSource[] = [],
  initialPageSize = 20,
) {
  const currentPage = ref(1);
  const pageSize = ref(initialPageSize);
  const total = computed(() => items.value.length);
  const pagedItems = computed(() => {
    const start = (currentPage.value - 1) * pageSize.value;
    return items.value.slice(start, start + pageSize.value);
  });

  watch(pageSize, () => {
    currentPage.value = 1;
  });
  for (const source of resetSources) {
    watch(source, () => {
      currentPage.value = 1;
    });
  }
  watch(total, (nextTotal) => {
    const maxPage = Math.max(1, Math.ceil(nextTotal / pageSize.value));
    if (currentPage.value > maxPage) currentPage.value = maxPage;
  });

  return { currentPage, pageSize, total, pagedItems };
}
