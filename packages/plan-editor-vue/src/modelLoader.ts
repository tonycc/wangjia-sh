/**
 * 按模型键缓存下载结果，地址更换后不重复下载。
 * 下载失败时换一个新地址重试一次；仍失败则抛出，下次使用时重新下载。
 */
export function createModelLoader<T>(
  download: (url: string) => Promise<T>,
  modelUrl: (key: string, failedUrl?: string) => Promise<string | undefined>,
) {
  const cache = new Map<string, Promise<T>>();

  async function load(key: string, fallbackUrl: string): Promise<T> {
    const url = (await modelUrl(key)) ?? fallbackUrl;
    try {
      return await download(url);
    } catch (error) {
      const retryUrl = await modelUrl(key, url);
      if (!retryUrl) throw error;
      return download(retryUrl);
    }
  }

  return (key: string, fallbackUrl: string): Promise<T> => {
    const existing = cache.get(key);
    if (existing) return existing;
    const promise = load(key, fallbackUrl).catch((error: unknown) => {
      cache.delete(key);
      throw error;
    });
    cache.set(key, promise);
    return promise;
  };
}
