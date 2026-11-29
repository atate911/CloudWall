# What each aircraft is doing

## Overview

CloudWall puts every airborne aircraft in one of four groups: arriving, departing, flying locally or passing over. It decides from the aircraft's route when it has a route it can believe, and from where the aircraft is and how it is climbing or descending when it doesn't. The group sets the aircraft's color on every screen and its section on the Board tab.

This page covers how the group is decided and how arrivals are put in landing order. What the colors look like is on [What the colors and marks mean](reading-the-wall/colors-and-marks). Where routes come from, and when a paid one replaces a free one, is on [Routes: free, checked and paid](how-it-works/routes). What counts as overhead is on [Overhead, and what goes in the logbook](how-it-works/overhead-and-logbook).

## The four groups

| Group | What it means |
|---|---|
| **Arriving** | Landing at the airport |
| **Departing** | Taking off from the airport |
| **Flying locally** | No believed route and flying like local traffic (a small plane, a helicopter, anything squawking 1200), or small-field traffic |
| **Passing over** | Everything else |

An aircraft on the ground belongs to no group. A military aircraft heard with its height but no position can't be placed, so it is listed apart as **Heard, no position**, when the military layer is on.

## Which aircraft get a route

CloudWall looks up a route for four sets of aircraft: the nearest ten airborne ones, any due to pass over the house within {=const tracker.LOOKAHEAD_S|minutes} minutes, any emergency squawk that has held for {=const tracker.EMERGENCY_CONFIRM} updates, and any flight a screen is following. Every other aircraft has no route, so it is judged by its position alone. Paid lookups are narrower, as described in [Routes: free, checked and paid](how-it-works/routes).

## Deciding with a route

CloudWall believes a route when the aircraft is roughly between its origin and its destination. Flying from the origin via the aircraft to the destination must be no more than {=const geo.PLAUSIBLE_DETOUR} times the direct distance, plus {=const geo.PLAUSIBLE_SLACK_NM} nm. That leaves room for a detour around weather.

With a believed route:

- A route that ends at the airport makes the aircraft arriving, at any height and distance.
- A route that starts there makes it departing.
- A route between two other places makes it passing over. Close to the airport such a route is doubted, as the next section describes.

A paid route, where there is one, replaces the free one.

## When a route is doubted

The free route database is often out of date, so a callsign can bring a route the aircraft isn't flying. CloudWall doubts a route in two cases:

- The aircraft isn't between the origin and the destination, by the test above.
- The aircraft is lower than {=const details.STALE_CEILING_FT|commas} ft above the airport and within {=const details.STALE_NM} nm of it, yet the route doesn't touch the airport. An aircraft that low and that close is almost certainly landing or taking off here, whatever the database says.

A doubted route is ignored when grouping. The flight card says **Listed route doesn't match where it's flying**.

Both tests guard against a stale route to somewhere else. Neither can doubt a route that ends here, so a departing aircraft carrying a stale route to this airport is shown as arriving.

## Deciding without a route

When no believed route touches the airport, CloudWall looks at how the aircraft flies. This applies to an aircraft that is airborne, has a known track, isn't flagged by its transponder as a helicopter, is within {=const details.NEAR_NM} nm of the airport, and is no higher than {=const details.NEAR_CEILING_FT|commas} ft above it. Two rules apply:

- **Arriving**: it descends faster than {=const details.STEEP_FPM} ft per minute, and it either points within {=const details.TOWARD_DEG} degrees of the airport or is within {=const details.CLOSE_NM} nm of it.
- **Departing**: it climbs faster than {=const details.STEEP_FPM} ft per minute and points more than {=const details.AWAY_DEG} degrees away from the airport.

If position gives an answer, that is the group. If it gives none, CloudWall asks whether the aircraft flies locally. An aircraft with no believed route is flying locally in two cases. It [squawks](reference/glossary) 1200, the code for visual flight. Or it is a kind that usually flies locally: helicopters of every kind, gliders, balloons, gyroplanes, airships, drones, ultralights, small planes of any kind and seaplanes. Turboprops and business jets aren't on the list, because with no route they are more often passing through. Everything else is passing over.

> **Example.** A jet with no route is 9 nm from the airport and 3,200 ft above it, descending at 700 ft per minute and pointing 20 degrees off straight at the airport. It is inside 18 nm and under 6,000 ft, it descends faster than 300 ft per minute, and it points within 35 degrees: arriving. The same jet climbing at 800 ft per minute and pointing away from the airport is departing. Level at 3,000 ft above the airport, it is passing over until it starts down.

## Small fields

Aircraft low over a small field are that field's traffic, not the main airport's. When no believed route touches the airport, CloudWall counts an aircraft as a small field's if it passes the same first checks as the position rules above and is within {=const details.FIELD_NM} nm of the field, nearer the field than the main airport, and no more than {=const details.FIELD_CEILING_FT|commas} ft above it. An aircraft with an airline callsign, or one whose transponder says it is large or heavy, never counts.

A small field's aircraft are **Flying locally**, even when they are landing there, so they never join the main airport's landing order. The fields CloudWall knows are listed under [Changing the built-in tables](running-it/built-in-tables).

## On the ground

An aircraft is on the ground when its transponder says so. It is also on the ground when its speed and height are both known, it is slower than {=const tracker.GROUND_KT} knots, and it is less than {=const tracker.GROUND_FT} ft above the field's height. Many transponders never report "on ground", so the speed test catches them. An aircraft whose transponder says helicopter must be slower than {=const tracker.HELI_GROUND_KT} knots and less than {=const tracker.HELI_GROUND_FT} ft above the field, because a helicopter can fly slowly and low while airborne.

## Runways in use

CloudWall isn't told which runways are in use. It works them out from traffic. An aircraft shows them when it meets all of these:

- It is no higher than {=const tracker.FLOW_CEILING_FT|commas} ft above the field.
- It descends at least {=const tracker.FLOW_DESCENT_FPM} ft per minute.
- It flies at least {=const tracker.FLOW_MIN_KT} knots.
- It is within {=const tracker.FLOW_NM} nm of the airport.
- It points within {=const tracker.FLOW_ALIGN_DEG} degrees of a runway's landing direction.

That direction becomes the airport's flow, given as the nearest of north, east, south and west, such as "landing west". Every runway pointing within {=const tracker.PARALLEL_DEG} degrees of it counts as in use, which is how parallel runways such as 28L and 28R are named together. The guess is forgotten when no aircraft has matched for {=const tracker.FLOW_KEEP_S|minutes} minutes. Until a runway is known, every runway end counts.

## Landing order

CloudWall asks, for each arrival, whether it is on final for a runway in use. It is when it is ahead of the runway's threshold, within {=const situation.FINAL_LATERAL_NM} nm of the runway's extended centerline, and pointing within {=const situation.FINAL_ALIGN_DEG} degrees of the landing direction. Its distance left is then the distance along that line to the threshold.

An aircraft that isn't on final is reckoned to join it {=const situation.FINAL_JOIN_NM} nm out. Its distance left is the distance to that point, plus {=const situation.FINAL_JOIN_NM} nm. Each aircraft takes the runway it is lined up for. If it is lined up for none, it takes the runway whose joining point is nearest.

The time left is the distance divided by the aircraft's speed on approach. CloudWall reckons that speed at {=const situation.APPROACH_SHARE|percent} percent of ground speed, never below {=const situation.APPROACH_FLOOR_KT} knots. When the ground speed is unknown, it assumes {=const situation.APPROACH_ASSUMED_KT} knots. The arrivals are sorted by time left and numbered from 1, and each shows how many seconds it is behind the one ahead.

> **Example.** Runway 28 is in use. Aircraft A is on final, 8 nm from the threshold, at 150 knots. CloudWall reckons 85 percent of that, 127.5 knots, so A lands in 8 divided by 127.5 hours: 226 seconds, or 3 minutes 46 seconds. Aircraft B is 10 nm from the point 6 nm out on final, at 180 knots. It has 10 plus 6, or 16 nm to go at 153 knots: 376 seconds, or 6 minutes 16 seconds. A is number 1. B is number 2, 150 seconds behind.

## What this can't tell you

- The group is a judgment from position or from a route, not a report from air traffic control. With no believed route, an aircraft descending toward the airport from outside {=const details.NEAR_NM} nm, or above {=const details.NEAR_CEILING_FT|commas} ft, isn't arriving until it comes inside both limits.
- Landing order follows distance and speed, not clearances. A go-around, a slowdown for spacing or a change of runway shows only once it shows in the positions.
- The time to land is a reckoning, not a schedule.
- With no believed route, an aircraft whose transponder says helicopter is flying locally whatever it does. Position never makes it arriving or departing.
- An aircraft outside the four sets that get a route is judged by position alone, so a route that would change its group isn't used until it is in one of them.

## Why it works this way

A route says where an aircraft is going before it has done anything about it. An airliner at 12,000 ft and 14 nm out, with a route to this airport, is arriving, and position alone couldn't say so.

But the free database is often out of date, so a route to somewhere else is checked against the aircraft first. Without the second test, an aircraft plainly landing here with a stale route elsewhere would show as passing over and stay out of the landing queue.

Position is the fallback so the board works with no route at all. Most aircraft near the airport get a sensible group from how they fly, with no paid provider and no lookup.

Small fields have their own rule because aircraft circling a field a few miles away could otherwise be counted among the arrivals and take a number in the landing order.
