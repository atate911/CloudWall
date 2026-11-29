# How the guide is written

Rules for every page in `cloudwall/guide/`. The plan is in [guide-plan.md](guide-plan.md). Where a
rule can be checked by a machine, `tests/test_guide.py` checks it; the rest is for the writer and
the reviewer.

The guide has one reader: the person who owns the CloudWall. They may be standing in front of the
wall, at the control board, or at a terminal. They are not a programmer and not necessarily an
aviation enthusiast. They are an adult who wants to know what a thing means and what to do about
it.

## Voice

**Say what happens, then what it means for the house.** A sentence about how something works is
followed, in the same paragraph, by what that does for the reader. A mechanism with no
consequence is cut.

> A route from the free database is checked against where the aircraft actually is. When the two
> disagree, the flight card dims the route and says so, rather than showing a confident wrong
> answer.

**Plain, present tense, one subject.** CloudWall is the subject ("CloudWall asks the feeds every
five seconds"). "You" is the owner. Never "we", never "the user".

**Short.** Sentences of about 20 words or fewer; paragraphs of 90 words or fewer. A sentence that
needs a semicolon is usually two sentences. No em dashes: use a colon, a comma or a full stop.

**Describe how things are, never how they changed.** The words "now", "no longer", "new",
"currently", "so far", "recently", "used to" and "since version" do not appear. History belongs in
git and in ROADMAP.md. Reasoning may say what would go wrong without a rule, still in the present
tense ("an emergency squawk has to hold for two updates, so one garbled reading doesn't raise a
false alarm").

**Honest about limits.** A limit gets a plain sentence that says what CloudWall cannot do and why.
"CloudWall can't show an aircraft that sends no position. It lists it as heard, with its type and
height." Never apologize, never promise a future change.

**Warmth comes from exactness.** A concrete detail ("the countdown stops when positions are 20
seconds old") is friendlier than reassurance ("don't worry"). No jokes for their own sake.

**Plainly banned:** marketing words (seamless, powerful, robust, effortless); exclamation marks;
"Note:" and "Tip:" boxes; "simply", "just", "easily", "of course", "obviously"; "deliberately",
"by design", "on purpose". A warning is an ordinary sentence with its reason attached: "Don't give
out the private link to anyone you wouldn't give the house's position to: the link shows where it
is."

## Words

**One word for one thing.** The list below is complete for the main terms. A new term is added here
before it is used.

| Say | Not | What it is |
|---|---|---|
| the wall | the app, the page, the dashboard | CloudWall as the screens show it |
| screen | client, display, UI | any device showing the wall: a laptop, a phone, the wall panel |
| wall panel | kiosk | the always-on screen with no buttons, at `/kiosk` |
| control board | admin, admin page, dashboard | the owner's pages at `/admin` |
| owner | admin, user, operator | the person who can change CloudWall |
| place | location (for the thing watched), site | a spot the sky is watched from; the house is one |
| feed | source, API | where positions come from |
| receiver | antenna, SDR (alone) | the owner's own ADS-B equipment |
| station | node, agent | a machine with antennas, joined to the wall |
| stick | dongle, SDR | a USB radio receiver in a station |
| flight card | hero, card | the panel describing one aircraft |
| overhead | in range | within the overhead distance and above the horizon |
| flyover | pass, event | one aircraft's visit overhead, as the logbook records it |
| worth a look | notable, interesting | emergency, medical, military, a rare type, an unusual kind |
| heard, with no position | MLAT-only, blind | an aircraft that sends its height but not where it is |
| private link | key URL, token link | the address ending in `/k/<key>/` |
| quiet hours | hush | when the wall panel dims |
| Simple, Detailed | density | the two levels of detail |
| settings file | config | `config.toml` |

The code's own names (hero, scope, coasting, density, hush, shelf, drawer) never appear in prose.
The reader's word is the one on the screen. If the screen says "Position estimated", the guide
says "Position estimated", not "coasting".

**American spelling** (color, center, gray, behavior). Where the screen itself says something
else, as in "colour" in a few places, the guide quotes the screen exactly, inside bold or
quotation marks, because the quote is evidence of what the reader will see.

**Aviation and machine terms** a newcomer wouldn't know are defined in the glossary and linked the
first time they appear on each page. A page never defines a term inline at length: it says what
the term means in half a sentence and links.

## Marking things up

| Mark | Means | Example |
|---|---|---|
| **Bold** | These exact words are on the screen. Nothing else is bold. | Press **Back up now**. |
| *Italics* | Emphasis, used rarely | CloudWall *can't* see these. |
| "Quotes" | A sentence the screen says | The chip says "Not updating: positions 34 s old". |
| `Code` | Something typed, or found in the settings file or the machine | `sudo cloudwall doctor` |
| → | A path through the control board | **Display** → **Wall panel** → **Quiet hours** |

Code formatting appears only on pages for the control board and the terminal. A page for someone at
the wall has none.

A test checks that every bold phrase on a control board page appears in the board's own words, and
on a wall page in the page's own words. When the screen changes, the test fails until the guide
agrees.

## The shape of a page

1. **Title.** A plain noun phrase, the same words as the nav. No colon, no subtitle.
2. **Overview.** The first sentence states the page's one idea. The second paragraph says what the
   page covers and names the page that owns each neighboring topic. A reader can stop here and
   know whether they're in the right place.
3. **Body.** Sections in the order the reader meets things: the screen from top to bottom, or cause
   then effect. Each section opens with a sentence that could stand as its summary. Headings are
   noun phrases or short claims, never questions or commands, except in a procedure.
4. **When it looks wrong.** Where relevant. Symptoms in the reader's words ("The aircraft are
   faint and the numbers have stopped"), each linking to its entry in the problems reference by
   code. The steps are never copied.
5. **Why it works this way.** Only where a real choice was made. Two to four short paragraphs, each
   naming the choice and what would go wrong otherwise.

Nothing follows. "See also" comes from the nav file, once, in one place.

**Length.** Section index: 100 to 250 words. Overview page: 300 to 700. How-to: 400 to 1,000. In
depth: 900 to 1,800. A page that needs more is two pages. A page that can't reach 250 words is a
section of another page.

## Devices

**Worked examples, with real numbers.** Every rule with numbers gets an example, in a blockquote
beginning **Example.**, that works the numbers through to a plain conclusion.

> **Example.** A plan with 30,000 credits a month and 15% held back leaves 25,500 to spend. On the
> first day of a 30-day period that is 850 lookups. If 1,000 are used that day, the next day's
> share is the 24,500 left divided by 29 days, about 845.

**Tables** hold short, parallel facts. A cell longer than about 25 words becomes prose under a
heading.

**Procedures** are numbered steps, one action each, in the order done, and end with how to check
that it worked.

**One home for each fact.** A fact is told in full on one page. Everywhere else it is one sentence
and a link. Before writing a paragraph, search the guide for it.

**Numbers from the code** are written as `{=name}` and filled in when the page is built, from the
setting's default and range or from the constant the code uses. A number copied by hand goes stale;
one filled in cannot.

**Links** use the destination's title or the natural noun phrase as their text, never "here" or
"click here". They point at the heading where the answer is, not at the top of a long page. A
heading that other pages link to keeps its id when its words change.

## Pictures

A picture is used where it is quicker than words: a screen's layout, a key, a diagram of how
parts connect. Screenshots are made by a tool from the demonstration, not by hand, so they are
regenerated when the screens change. Every picture has a caption that says what to look at, and
text alone is enough to follow the page without it.

## Before a page is finished

- Its fact sheet came from the code, not the README or another page.
- Someone who has not seen the page's sources has checked every claim against them.
- It has been read aloud, and the sentences that made the reader stumble are rewritten.
- Every term a newcomer wouldn't know links to the glossary on first use.
- It passes the tests and its source files are named in the nav.

## Examples to match

The three calibration pages (written first, in step 2 of the plan) are named here once they exist:

- Overview, for someone at the wall: *What the colors and marks mean*.
- How-to, at a terminal: *Setting up a station*.
- In depth, with worked examples and a reasoning section: *What each aircraft is doing*.

Corrections the owner makes while reviewing them are added to this document as rules.
