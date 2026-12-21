import { api } from "./util.js";

const kept = {};

// what was kept is another place's
export const forgetKept = () => { for (const k of Object.keys(kept)) delete kept[k]; };
export const latest = (path) => (kept[path] ? kept[path].data : null);

export function refresh(path, maxAge = 60000) {
  const k = kept[path] || (kept[path] = { data: null, tried: 0, asking: null });
  if (k.asking) return k.asking;
  if (Date.now() - k.tried < maxAge) return Promise.resolve(k.data);
  k.tried = Date.now();
  k.asking = api(path).then((r) => r.json()).then((d) => { k.data = d; return d; }, () => k.data)
    .finally(() => { k.asking = null; });
  return k.asking;
}
