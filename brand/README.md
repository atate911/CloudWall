# CloudWall's mark

Corner marks framing one aircraft and its track (aircraft in chart magenta); beside it the name in
B612 Mono Bold, letter-spaced, over a nautical-mile scale bar as wide as the name.

## Files

Here (for use outside the app):

- `logo.svg`, `logo-night.svg`: mark and name, light/dark grounds; lettering outlined (no font needed).
- `mark.svg`, `mark-night.svg`: mark alone.
- `icon.svg`: app icon, mark on a navy tile.

In `cloudwall/web/`:

- `favicon.svg`: 16 px cut, turns light when the browser is dark; `favicon-32.png` where SVG isn't taken.
- `apple-touch-icon.png`: 180 px square (iOS rounds corners).
- The wall header and board rail draw the 32 px cut inline: `.brand-mark` in `css/base.css`,
  `.brand svg` in `admin.css`.

## Cuts

48-unit grid; each smaller cut heavier:

- **Full** (64 px and up): aircraft with engines, three track dots.
- **32 px**: heavier corner marks, no engines, one dot.
- **16 px**: heaviest corner marks, aircraft alone, centred.

## Colours

| | Day | Night | On the navy tile |
|---|---|---|---|
| Corner marks and name | `#17273a` | `#dce3ea` | `#fafaf6` |
| Aircraft and track | `#b0306e` | `#de80ae` | `#ec8fbc` |
| Tile | | | `#17273a` |

Magenta on the wall means only the aircraft that matters. Clear space: at least one corner mark's
arm. B612 Mono: Airbus, SIL Open Font License (`cloudwall/web/fonts/LICENSE-B612.txt`).
