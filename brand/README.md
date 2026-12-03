# CloudWall's mark

The mark is the corner marks every CloudWall panel wears, framing one aircraft and its track, in
the chart magenta the wall keeps for the aircraft overhead. Beside it, the name is set in B612 Mono
Bold, spaced out like the labels on an aeronautical chart, over a nautical-mile scale bar as wide as
the name.

## Files

Here, for anything outside the app (a README, a slide, a sticker):

- `logo.svg`, `logo-night.svg`: the mark and the name, for light and dark grounds. The lettering is
  outlined, so they need no font.
- `mark.svg`, `mark-night.svg`: the mark alone.
- `icon.svg`: the app icon, the mark on a navy tile.

In the app, in `cloudwall/web/`:

- `favicon.svg`: the browser tab's icon, the 16 px cut, which turns light when the browser is dark.
  `favicon-32.png` stands in for it where a browser won't take an SVG.
- `apple-touch-icon.png`: the home-screen icon on an iPhone or iPad, 180 px square (iOS rounds the
  corners).
- The wall's header and the control board's rail draw the 32 px cut inline, coloured by the page:
  see `.brand-mark` in `css/base.css` and `.brand svg` in `admin.css`.

## Cuts

The mark is drawn on a 48-unit grid in three cuts, each heavier than the one before so it holds up
smaller:

- **Full**, for 64 px and up: the aircraft with its engines and three dots of track.
- **32 px**: heavier corner marks, the aircraft without engines, one dot of track.
- **16 px**: the heaviest corner marks and the aircraft alone, centred.

## Colours

| | Day | Night | On the navy tile |
|---|---|---|---|
| Corner marks and name | `#17273a` | `#dce3ea` | `#fafaf6` |
| Aircraft and track | `#b0306e` | `#de80ae` | `#ec8fbc` |
| Tile | | | `#17273a` |

The aircraft stays magenta: on the wall, magenta means the aircraft that matters, and nothing else.
Leave clear space round the mark at least as wide as one corner mark's arm.

The lettering is B612 Mono, designed by Airbus for cockpit displays and released under the SIL Open
Font License (see `cloudwall/web/fonts/LICENSE-B612.txt`).
