/** Small, dependency-free fuzzy matcher for train and station search.
 * It accepts contiguous matches first and subsequence matches second, while
 * remaining deterministic for large roster lists.
 */
export function fuzzyMatch(query: string, text: string): boolean {
  const q = query.trim().toLowerCase();
  const value = text.toLowerCase();
  if (!q) return true;
  if (value.includes(q)) return true;
  let index = 0;
  for (const character of value) {
    if (character === q[index]) index += 1;
    if (index === q.length) return true;
  }
  return false;
}

export function searchScore(query: string, text: string): number {
  const q = query.trim().toLowerCase();
  const value = text.toLowerCase();
  if (!q) return 0;
  const exact = value.indexOf(q);
  if (exact === 0) return 0;
  if (exact > 0) return 1 + exact / Math.max(1, value.length);
  return fuzzyMatch(q, value) ? 2 : Number.POSITIVE_INFINITY;
}
