// Radar & maps page: what every screen draws. The map under the radar and the chart under the ATC
// radar as pictures of the house's own area, the layers on the radar as switches, and the flight card's
// route map and logos.
import { S, sky, value, title } from "../core.js";
import { icon } from "../icons.js";
import { tileAt } from "../map.js";
import { head, pageTroubles } from "../parts.js";
import { pictures, toggle, slider, stepper, text, secret, group } from "../controls.js";

const STYLES = [
  ["dark", "Dark streets", "dark", 11], ["light", "Light streets", "light", 11], ["satellite", "Satellite", "sat", 11], ["streets", "Streets", "streets", 11],
  ["osm", "OpenStreetMap", "osm", 11], ["sectional", "VFR sectional", "sectional", 10], ["terminal", "VFR terminal", "terminal", 11],
  ["ifr-low", "IFR low", "ifr-low", 9], ["ifr-high", "IFR high", "ifr-high", 8], ["off", "No map", null, 0],
];

function art(layer, z, home) {
  if (!layer || home?.lat == null) return `<span class="no-map">${icon("positions")}</span>`;
  return `<img src="${tileAt(layer, home.lat, home.lon, z)}" alt="" loading="lazy" decoding="async"><svg class="pic-rings" viewBox="0 0 100 100"><circle cx="50" cy="50" r="40"/><circle cx="50" cy="50" r="20"/></svg>`;
}

export default {
  id: "maps", async draw(page) {
    const home = (S.sky || await sky())?.home;
    page.append(head(title("maps"), "What every screen draws: the map under the radar, the layers on it, and the flight card's route map and logos."));
    const t = pageTroubles("maps");
    if (t) page.append(t);

    const opacityShow = (v) => page.querySelector(".styles")?.style.setProperty("--map-strength", v);
    page.append(group("Radar map", "Under the chart-style radar", [
      pictures("map", "style", { cls: "styles", options: STYLES.map(([v, label, layer, z]) => ({ value: v, label, art: art(layer, z, home) })),
        says: (v) => ["sectional", "terminal", "ifr-low", "ifr-high"].includes(v) ? "An FAA chart: airspace, airways and airports." : v === "off" ? "The radar alone: rings and aircraft." : "" }),
      slider("map", "opacity", { min: 10, max: 100, step: 5, scale: 100, format: (v) => `${v}%`, preview: opacityShow, says: (v) => v < 0.35 ? "Faint: the aircraft stand out." : v > 0.7 ? "Strong: the map competes with the aircraft." : "" }),
      secret("map", "url", { unsetLabel: "None: the maps above", add: "Use one", placeholder: "https://…/{z}/{x}/{y}.png" }),
      text("map", "attribution", { empty: "None" }),
    ]));
    opacityShow(value("map", "opacity"));

    page.append(group("ATC radar", "Under the ATC-style radar", [
      pictures("map", "atc", { cls: "styles small", options: STYLES.filter(([v]) => ["off", "ifr-low", "ifr-high", "sectional", "terminal"].includes(v)).map(([v, label, layer, z]) => ({ value: v, label: v === "off" ? "None" : label, art: art(layer, z, home) })),
        says: () => "None is how a controller's screen looks." }),
    ]));

    page.append(group("Radar layers", "Free data, fetched only while a screen is open", [
      toggle("extras", "military", { on: "Military jets that send their altitude but no position, listed beside the radar.", off: "Not shown." }),
      toggle("extras", "tfr", { on: "The FAA's temporary flight restrictions, on the radar and the weather.", off: "Not shown." }),
      toggle("extras", "contrails", { on: "Whether aircraft overhead will leave contrails, from upper-air temperature and humidity.", off: "Not shown." }),
      stepper("extras", "military_radius_nm", { step: 5, min: 5, max: 250 }),
      stepper("extras", "tfr_radius_nm", { step: 5, min: 5, max: 250 }),
      text("extras", "military_url", { mono: true }),
    ]));

    page.append(group("Flight card", "", [
      pictures("map", "route", { cls: "styles small", options: STYLES.filter(([v]) => ["satellite", "light", "dark", "streets", "osm", "off"].includes(v)).map(([v, label, layer]) => ({ value: v, label, art: art(layer, 6, home) })),
        says: () => "Behind the route on the flight card." }),
      toggle("logos", "enabled", { on: "Shown on the flight card, downloaded once per airline.", off: "Not shown." }),
      text("logos", "url", { mono: true }),
    ]));
  },
};
