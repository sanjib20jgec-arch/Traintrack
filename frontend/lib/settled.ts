/** Settle a named group of requests and report per-source failures.
 *
 * The dashboard polls several endpoints at once. `Promise.all` rejects on the
 * first failure and throws away every other result, so one 429 (or one slow
 * endpoint) used to blank the whole refresh. This keeps everything that
 * arrived and names what did not.
 */
export async function settleAll<T extends Record<string, Promise<unknown>>>(
  named: T,
): Promise<{ values: { [K in keyof T]?: Awaited<T[K]> }; failed: (keyof T)[] }> {
  const keys = Object.keys(named) as (keyof T)[];
  const results = await Promise.allSettled(keys.map((key) => named[key]));
  const values: { [K in keyof T]?: Awaited<T[K]> } = {};
  const failed: (keyof T)[] = [];
  results.forEach((result, i) => {
    const key = keys[i];
    if (result.status === "fulfilled") {
      values[key] = result.value as Awaited<T[keyof T]>;
    } else {
      failed.push(key);
    }
  });
  return { values, failed };
}
