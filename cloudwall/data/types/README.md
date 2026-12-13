# Type write-ups

For the About panel: one TOML file per family (`b737max.toml`). Read once at start by
`reference/about.py` (restart to see a change); a bad file is left out with a warning, and
`tests/test_maps.py` fails on any problem. Every type in `data/types.csv` and `data/seats.csv` must
have one. `python3 tools/type_notes.py` lists missing ones, most seen first.

## Format

```toml
name = "Boeing 737 MAX"                       # family
types = ["B37M", "B38M", "B39M", "B3XM"]      # ICAO designators covered; each in one file only
production = [2017]                           # delivery years: [first] while built, [first, last] once ended
checked = "2026-11"                           # YYYY-MM facts last checked
sources = ["https://..."]                     # http(s) pages every fact was checked against; required

text = """
Paragraphs split at blank lines; lines may wrap anywhere.
"""                                           # required unless every type has its own variant text

[facts]                                       # shown in this order; values are text
"Range" = "6,570 km"

[variants.B753]                               # key must be in types
name = "Boeing 757-300"
more = """Paragraph appended to the family's text."""
# or text = """...""" to replace it (not both); production as above;
# a variant's facts override and extend the family's
[variants.B753.facts]
"Max takeoff weight" = "up to 122,400 kg (269,800 lb)"
```

Limits: at most 3 paragraphs per type, each under 900 characters. No "Seats" fact: seats come from
`data/seats.csv`, wake category from `data/cwt.csv`.

A family whose models are each seen often (737 NG and MAX, A320 and A320neo) gives every model its
own `text` and no family text: each stands alone, about that model first (role, what sets it apart,
how to tell it overhead); the generation's story told once, on the base model (737-800, MAX 8,
A320, A320neo), a line of it elsewhere; no shared paragraphs; own first flight and own `production`
where deliveries differ.

## Facts

- Labels from: First flight, Entered service, Built, Engines (Engine if single), Range, Max takeoff
  weight, Max payload, Cruise, Top speed, Ceiling. Others only for a fact unique to the type.
- Both units, the maker's first: ranges "3,300 nm (6,110 km)"; weights kg first for airliners,
  lb first for light, US military and historic aircraft; speeds kt or Mach; heights ft. Round
  conversions as the source does.
- "up to" only when offered at several and the figure is the greatest. A figure for one model
  names it: "Lycoming IO-360, 180 hp (172S)", or after a comma if already bracketed: "640 nm
  (1,185 km), 172S".
- Engines "2 × CFM LEAP-1B", with power/thrust where telling: "PT6A-67P, 1,200 shp".
- Dates "June 2003"; counts "1,050", or "over 2,000" if still growing.

## Writing

- For enthusiasts: what you'd tell a friend beside you, not a spec sheet.
- Length follows frequency: daily types get dense, data-led write-ups (what it's built from and why
  it looks and flies as it does); rare visitors their story.
- Numbers only when they explain or are notable; 3–6 facts that matter, not a fixed table.
- Engineering and appearance only where they explain or are distinctive, woven into prose.
- Prose, not a formula: no set-up lines, headings, "which is why" chains or teaser sentences.
- 2 paragraphs, 3 at most.
- True for years: no fleet counts, prices or order books unless "as of" a year.
- Every number checked against a listed source (manufacturer, FAA/EASA type certificate,
  operator, reputable press); set `checked`.
