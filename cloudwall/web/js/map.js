import { offset, clamp } from "./util.js";

const RAD = Math.PI / 180;

export let map = null;
export async function loadMap(icao) {
  let found = null;
  try {
    const m = await (await fetch(`maps/${String(icao).toLowerCase()}.json`)).json();
    if (m && (m.water || m.runways)) found = m;
  } catch (e) { /* none for this airport */ }
  map = found;
}

const lon2x = (lon, z) => ((lon + 180) / 360) * 2 ** z;
const lat2y = (lat, z) => ((1 - Math.log(Math.tan(lat * RAD) + 1 / Math.cos(lat * RAD)) / Math.PI) / 2) * 2 ** z;
const x2lon = (x, z) => (x / 2 ** z) * 360 - 180;
const y2lat = (y, z) => Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / 2 ** z))) / RAD;

// x, y: nm east and north of home. layer: one of state.charts (null: the radar's map).
// served: where the server serves tiles around, when that isn't home.
export function tileLayout(home, radiusNm, screenPxPerNm, layer = null, served = null) {
  const [zmin, zmax] = layer && layer.zooms ? [Math.max(layer.zooms[0], 6), layer.zooms[1]] : [8, 15];
  const prefix = layer && layer.layer && layer.layer !== "map" ? `tiles/${layer.layer}` : "tiles";
  const z = clamp(Math.round(Math.log2((40075016.686 * Math.cos(home.lat * RAD) * screenPxPerNm) / (256 * 1852))), zmin, zmax);
  const dLat = radiusNm / 60, dLon = radiusNm / (60 * Math.cos(home.lat * RAD));
  const x0 = Math.floor(lon2x(home.lon - dLon, z)), x1 = Math.floor(lon2x(home.lon + dLon, z));
  const y0 = Math.floor(lat2y(home.lat + dLat, z)), y1 = Math.floor(lat2y(home.lat - dLat, z));
  const tiles = [], reach = layer && layer.reach_nm, lons = [], lats = [];
  for (let x = x0; x <= x1 + 1; x++) lons.push(x2lon(x, z));
  for (let y = y0; y <= y1 + 1; y++) lats.push(y2lat(y, z));
  for (let x = x0; x <= x1; x++) for (let y = y0; y <= y1; y++) {
    const n = lats[y - y0], s = lats[y - y0 + 1], w = lons[x - x0], e = lons[x - x0 + 1];
    const nw = offset(home, { lat: n, lon: w }), se = offset(home, { lat: s, lon: e });
    // the server refuses tiles wholly beyond reach_nm
    const [a, b] = served ? [offset(served, { lat: n, lon: w }), offset(served, { lat: s, lon: e })] : [nw, se];
    if (reach && Math.hypot(Math.max(a.x, 0, -b.x), Math.max(b.y, 0, -a.y)) > reach + 0.1) continue;    // margin: the server measures on the sphere
    tiles.push({ url: `${prefix}/${z}/${x}/${y}`, x0: nw.x, y0: nw.y, x1: se.x, y1: se.y });
  }
  return { z, tiles };
}

// the server's runway table, else the hand-drawn map's: [{ name: "10R/28L", ends: [[lat, lon], [lat, lon]] }]
export function runwaysFor(state) {
  const r = state && state.airport && state.airport.runways;
  return r && r.length ? r : (map && map.runways) || [];
}
