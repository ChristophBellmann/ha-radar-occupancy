# Changelog

## 0.4.16

- Approaching a doorway or entering during an automatic fade-out restores
  the room's light immediately, even while the last lamp still reports on.
  Turning back at the door keeps the short pre-light timeout.
- A delayed acknowledgement of the controller's previous off command can
  no longer leave the room dark on return. Manual commands take precedence.

## 0.4.15

- In map mode, the light in a room crossed between two other rooms now
  uses its configured run-on even when its own radar misses the passage.
  A track lost while walking out through a room's only doorway can also
  start the next room's run-on. Neither case adds a held occupant.

## 0.4.14

- When a lamp takes time to report that it switched on, repeated radar
  updates at a doorway no longer restart the same fade or send the same
  brightness command for each update.

## 0.4.13

- With brightness memory enabled, setting a level during a fade stops the
  fade and saves the chosen level for the next entry. This also works for
  light groups and commands that repeat the current level.
- Reconnecting a lamp or powering it back on at the last fade-out step
  preserves the saved brightness.

## 0.4.12

- A pause at a marked entrance no longer costs the hall its entry event.
  Tracking checks for movement into the home for up to eight seconds after
  the first sighting, even when the hall still counts someone.
- A confirmed return releases holds created by a single off command targeting
  all radar-controlled lights. Other rooms light up on entry under their
  usual rules. Separate manual holds in those rooms stay in effect.

## 0.4.11

Two held places nobody was in, found in a hall that stayed occupied all
evening (07.12.2026) and checked by replaying that evening and the recorded
day of 27.10.2026 (unchanged: 0 entries without light, 0 lights off while
somebody was there, same latencies and minutes of light elsewhere):

- A radar at the far end of a long hall let go of somebody 0.83 m before the
  living room door, a moment after the living room radar saw them come in.
  Vanishing up to 1.1 m from a door (was 0.8 m) now pairs with such an earlier
  arrival when the line between both spots passes the doorway.
- The living room radar placed a still target in the hall beside the kitchen,
  two walls away. A sighting in another room whose sight line from the radar
  misses every door of the radar's own room is dropped.

## 0.4.10

- New room option *Switched off by hand stays off* (default on, unchanged
  behaviour). Off for passage rooms such as a hall: switching the light off
  there, e.g. with "all lights off" from the next room while the hall is still
  held, no longer keeps it dark; the light comes back at the next entering.

## 0.4.9

- Expose *Dark below* as an editable number in the configured brightness sensor's
  unit. The number edits the same saved threshold as the home options and applies
  immediately while keeping active presence tracking.

## 0.4.8

- Fix saving the options of the home and of floor plans: their forms had no
  step to receive the answer (Home Assistant 2026.11 refuses to open them).

## 0.4.7

- Darkness from outdoor brightness: the home options take a daylight sensor
  (e.g. global irradiance from a weather service) and a *Dark below*
  threshold. *Only when dark* uses it instead of the sun; without a value
  the sun applies.
- New home switch *Only when dark outside*, also in the position card next to
  *Light automation*: lights of all rooms only come on while it is dark.

## 0.4.6

- Keep the last requested brightness when restarting an active fade-in. Start
  transition-capable lights directly at the configured pre-light level on entry.

## 0.4.5

- Include an original Radar Occupancy icon for Home Assistant 2026.3 and
  newer, with a high-resolution variant.
- Enable all HACS validation checks, including brand assets.
- Clarify installation through a HACS custom repository and distinguish it
  from inclusion in the default catalog.

## 0.4.4

Doors next to desks and ceiling radars that see through them. Checked by
replaying the recorded day (27.10.2026, all seven LD2450) through 0.4.3 and
0.4.4 with the same doors, exits and ignore zones:

| | 0.4.3 | 0.4.4 |
| --- | --- | --- |
| minutes of light while the person was demonstrably elsewhere | 249 | 129 |
| of which the lab (ceiling radar beside the office) | 123 | 4 |
| light on without anybody coming (incl. pre-light) | 29 | 27 |
| light decision vs. entering (median / 90 %) | −1.81 s / −0.72 s | −1.76 s / −0.72 s |
| entries without light / light off while still there | 0 / 0 | 0 / 0 |

- Vanishing at a door pairs with an appearance up to 2 m behind it (was
  1.5 m). Radars see doorways late; coming back to a desk beside the door,
  the first report is at the desk.
- The pairing window starts when the track stopped at the door, not when
  the radar finally drops the held coordinates (up to 6 s). That hold alone
  used up the 8 s window.
- A track the radar followed through a door into the next room, ending
  outside its own room while the next room's radar sees somebody there,
  leaves its room. Until now the room stayed held whenever nobody new
  appeared on the other side (someone already sitting there).
- A target outside the room's outline counts nobody in the room when it is
  inside another room (seen through the open door) or nowhere near a door
  (behind a wall: a ceiling radar mirrors people beside it out there). Held
  people stay held; such a target only no longer switches the room on.

## 0.4.3

- Release (button and `radar_occupancy.release`) works while the room's
  presence output is on only for targets in an ignore zone. A 3D printer
  kept the office's LD2450 presence on all night and the release was always
  refused.

## 0.4.2

Doors between two floor maps and the front door. Checked by replaying the
recorded day and a walk from the office out of the front door, back in and
up to the kitchen. Compared with 0.4.1 on the day:

| | 0.4.1 | 0.4.2 |
| --- | --- | --- |
| light decision vs. entering (median / 90 %) | −1.5 s / +0.7 s | −1.8 s / −0.7 s |
| hall, median | +0.1 s | −2.3 s |
| light on without anybody coming (incl. pre-light) | 29 | 33 |
| entries without light / light off while still there | 0 / 0 | 0 / 0 |

- `set_door` takes `to_x`/`to_y`: the same doorway on the map of the room
  behind it. Two robot maps that both show part of one hall (stairs between
  them) are linked: walking from the office into the hall is a move, no
  longer leaving the home and appearing in the hall. The robot passage at
  the marked doorway is replaced.
- A radar seeing through such a door counts nobody behind it; the other
  side's radar counts that person once. Its sighting still lights its own
  room early.
- Leaving through a door after stopping there (unlocking the front door)
  counts: the walk before the stop is measured, the held last spot no longer
  pushes it out of the track history.
- Lingering at a door and vanishing while somebody was just seen arriving
  behind it is a move.
- The coordinates a radar holds for a few seconds after somebody left are
  no new person.
- A pre-light lasts while the radar ahead still sees somebody waiting at the
  door.
- A starting point of approaches that did not pass the door (a desk chair)
  is remembered for 4 h instead of 15 min; passing the door still clears it.

## 0.4.1

- Ignore zones: `radar_occupancy.set_ignore_zone` marks a spot in a room
  radar's own coordinates (x, y, radius) whose targets never count as a
  person, e.g. a 3D printer the radar sees for hours in a corner. Find it as
  the target that stays within a few decimetres for hours; keep the radius
  clear of doorways. Shown in diagnostics; `clear` removes all of a room.

## 0.4.0

Checked by replaying a whole recorded day (14 h, seven LD2450, two floors)
through the integration; one person was at home, as the own-room sightings
show. Compared with 0.3.19:

| | 0.3.19 | 0.4.0 |
| --- | --- | --- |
| light on without anybody coming (incl. pre-light) | 148 | 26 |
| minutes lit while the person was evidently elsewhere | 367 | 238 |
| light decision vs. entering (median, negative = before) | −1.2 s | −1.5 s |
| bathroom, median | +0.1 s | −0.9 s |
| entries without light / light off while still there | 0 / 0 | 0 / 0 |

- One person seen by several radars is one observation. Each radar kept its
  own room for targets up to 0.8 m outside it, so somebody in the hall came
  in as hall, living room and bathroom person and the household limit then
  "emptied" the room actually occupied.
- Targets a radar reports inside another room are dropped when that room's
  own radar watches the spot and sees nobody (a kitchen radar held the
  bathroom for an hour with a reflection).
- Sub-area targets are dropped while somebody is seen next door near the
  shared door: the lab's ceiling radar showed a person in the office mirrored
  in the balcony zone and kept lab and balcony occupied.
- Following a person through doors: departures pair with an arrival seen up
  to 8 s earlier, with an arrival through another door of the same hall, and
  a radar losing somebody just outside its outline next to a door counts as
  that door. First reports up to 1.5 m behind a door count as arriving there.
- Faster light: a new target at the door of an empty room and the first
  measurement of a door passage light the room at once; counting still waits
  for the confirmation. Coming in, fades start at the pre-light level.
- Pre-light only when walking at the door, once per walk, and not again from
  the spot where the last approach ended without passing (desk chair next to
  a door pre-lit the lab every 25 s).

## 0.3.19

- The release button works in map mode when the distance logic already sees
  the room free. It refused with "target present" while the map still held a
  place, so a stuck room could only be cleared by the safety timeout.

## 0.3.18

- Somebody who vanishes at the edge of a sub-area (e.g. a balcony seen by the
  room's ceiling radar) and reappears right there on the other side is the
  same person. The room kept its held place while the sub-area counted a new
  person; walking back through the room and out then left the room occupied
  with its light on until the safety timeout. A confirmed reappearance within
  0.8 m now moves the held place over. Somebody appearing elsewhere in the
  sub-area still counts in addition.

## 0.3.17

- Walking towards a door while the radar of the room ahead already sees you
  through that door lights the room at full brightness instead of the dim
  pre-light. Simulated on a two-floor flat: the bathroom light comes on 0.75 s
  before entering instead of 1.1 s after; mean delay over random walks 0.53
  instead of 1.0 s, with about 15 % more switch-ons for people walking past an
  open door (they fade out after the pre-light time). Observations now carry
  the reporting sensor.

## 0.3.16

- "Light off" by voice, app or automation right after the light came on for
  entering now counts as switched off by hand. In the seconds after its own
  switch-on the integration took the state report for the echo of its command,
  kept the light automatic and switched it on again at the next entering; a
  fade still running could also pull the lamp up again. The `light.turn_off`
  call itself is now the evidence.
- "Switched off by hand" no longer ends because a room was empty for 30
  minutes unless somebody evidently left it (door, out of the home, release,
  hold off). A sleeper unseen for hours and dropped by the household limit
  made the bedroom "empty"; turning over later switched the light on at night.

## 0.3.15

- A map that failed to load is tried again every 15 seconds. After a restart
  the robot's camera entity can exist before it serves its map ("Camera not
  found"); that floor's rooms then stayed on the distance rule until the map
  changed or `refresh_maps` was called.

## 0.3.14

- Leaving a room is recognised as soon as its own radar sees the person
  clearly beyond the doorway (at least 20 cm into the next room, crossing
  measured at the door). Before, that radar kept calling the target its own
  room until the track ended, about four seconds of darkness next door.
- Somebody lost at a door no sensor sees behind, walking towards it, gets the
  room ahead lit at full brightness at once (simulated: hall 0.9–1.3 s after
  leaving bathroom, kitchen or living room instead of never or five seconds).
  Counts do not move without evidence, so a person still standing at the door
  keeps their room; the light fades out after the pre-light time otherwise.
- Measured on a replica of a two-floor flat (8 random two-person walks of
  ten minutes, simulated LD2450 at 1 s): light after entering 0.75–1.0 s
  median instead of 1.25–1.75 s, at worst 3.75 instead of 14 s; entries
  without light 1 instead of 11–39, fewer switch-ons without anybody entering.

## 0.3.13

- Simulated radars report like real ones: only people in their field of view
  (7 m, ±60°), own room and door thresholds, optionally along a line of sight
  through open doorways (`see_through_doors`), once per `sensor_interval`
  (default 1 s, the LD2450 rate in ESPHome), keeping the last coordinates in
  between. Blind corners such as the area in front of a bathroom door stay
  blind. The model follows five days of recorded LD2450 positions.
- New response action `measure_simulation`: the same walks on a virtual clock,
  returning per room entry how many seconds after entering the light was
  pre-lit and switched on. Simulation snapshots carry the same `latency` list.

## 0.3.12

- Simulated positions use the selected radar's room assignment and the home's
  household limit, matching production tracking instead of using geometry
  alone. This makes missed-passage regressions reproducible in simulation.
- Verified independent five-minute walks on an installation's two floor plans:
  every mapped room is observed and receives its expected light commands.

## 0.3.11

- Software fades use 50 ms steps, skipping repeated brightness values and
  retaining at most one command per lamp in flight.
- Transition-capable lamps interpolate 200 ms waypoints along the same
  perceptual brightness curve. Off lamps first receive a dim starting level
  so remembered brightness cannot cause a bright start. The final device
  transition finishes before an off command is sent.
- Tests cover monotonic native fade-in/out, dark startup, exact final levels
  and bounded command rates alongside the existing software-fade tests.

## 0.3.10

- A receiving radar's confirmed room sighting can no longer keep a nearby
  track assigned to a different room indefinitely when the doorway was missed.
  A new track establishes presence in the receiving room; the previous room
  stays held unless a measured departure or the household limit releases it.
- Regression coverage includes missed passages, wrong-wall projections,
  normal doorway transfers and switching on the receiving room's light.

## 0.3.6

- Map-mode transfers require a measured inside-to-outside crossing at the
  actual doorway, followed by confirmation beyond the outline. Mere proximity
  to a door or movement across a nearby wall no longer frees a room.
- A dropout while still inside near an unseen door holds occupancy. A visible
  receiver can complete a paired passage; an unseen receiver requires a measured
  boundary crossing. Outside exits also require crossing the boundary.
- At uncertain map edges the originating radar retains its own room. Unseen
  doorway handovers do not consume a person still visibly present on the other
  side. Existing manual release remains available for an ambiguous held room.
- Regression tests cover wrong-wall movement, doorway jitter, inside dropouts,
  actual crossings and retained lights. Simulation test paths now pass through
  actual doors instead of cutting diagonally through walls.

## 0.3.5

- Fix additive phantom people after repeated or long radar dropouts at doors.
  Reappearance on the same side cancels pending departures; unpaired target
  appearances no longer add another person. Distinct simultaneous targets
  and confirmed door transfers still support multiple people.
- Room tiles distinguish currently detected people from held occupancy. The
  overview sensor reports currently confirmed visible people, not old held
  estimates. Holding a room still keeps its light occupied.
- One-time migration removes inflated legacy headcounts while preserving each
  occupied room as held. Fresh observations establish multiple people again.

## 0.3.4

- Automatic multi-person walks: choose the number of people and duration,
  then start. Each person gets independent destinations, walking speed and
  pauses. Default animation now needs no manually placed waypoints.
- Paths follow calibrated room outlines and known doors. Visibility paths
  keep walks inside concave rooms; disconnected maps get separate starting
  people without inventing connections through walls or between floors.
- Automatic planning runs in a worker from a configuration snapshot. The card
  displays the generated paths and colored moving people on all floor maps.
- `start_simulation` supports `automatic`, `count`, `duration`, optional
  starting `room` and a repeatable `seed`. Manual paths remain available.

## 0.3.3

- Animated map simulation with up to eight simultaneous people, individual
  colors and paths, interpolated positions, waiting and radar dropouts.
- Draw each person's path directly on the zoomable, rotated floor maps.
  Simulated occupancy and real radar occupancy are displayed separately.
- Optional **Control real lights** takes over mapped light control during
  the session, using the production light controller including fades and
  run-on time. Stop, end of route, disabling the master or unloading an entry
  ends the session and restores previous light states. Normal radar tracking
  continues; simulated counts are never written to real occupancy storage.
- Actions `start_simulation` and `stop_simulation` for automation/API use.
  The instant, virtual `simulate` response action remains available.

## 0.3.2

- Public `radar_occupancy.simulate` response action replays local map waypoints
  through the production tracking and light decision logic in an isolated
  sandbox. Reports a timeline, intended light commands, brightness, fade
  duration and unavailable lights; no real sensor or light states are changed.
- Position card adds **Simulate room** / **Raum simulieren** for an entry and
  sitting-still test. Custom multi-room routes and held starting counts are
  supported through the action. Darkness/time restrictions can be bypassed
  for a simulation without changing the installation settings.

## 0.3.1

- A confirmed live target can switch on an automatic light in a room whose
  occupancy was already held or restored. Held counts alone still do not
  switch lights on; manual-off, darkness and time windows remain respected.
- Arrival from a corridor whose doorway a sensor cannot see consumes that
  corridor's held occupant instead of adding another person on each trip.
- A nearby reappearance after a brief radar dropout reuses the held person,
  including when the target resumes walking before its first confirmation.
- Position cards accept `floor_order` to keep floor maps in a chosen order.

## 0.3.0

- **Floor plans**: a PNG or JPEG of a floor (below `www`) plus its real width
  is a map for map mode. No robot vacuum needed. Room outlines are drawn and
  doors marked on the position card.
- New service `set_door` and card tool *Mark door*: a door to another room or
  outside, at a map point.
- Position card in English and German, following the Home Assistant language.
- Calibration errors are translated (English, German).
- Diagnostics download for every entry.
- Room setup from the radar device: presence, distance and X/Y of all
  targets are suggested, the name from the device's area.
- Home switch *Handover between rooms*, to pause handover while guests are
  here.
- **Breaking** for automations that read the `reason` attribute in map mode: it
  is now a stable code (`moved`, `came_in`, `went_out`, `seen_in_room`,
  `appeared_at_door`, `released`, `hold_off`) with the rooms in `reason_from`
  and `reason_to`, instead of a German sentence. The overview's `events` are
  objects with `code`, `from` and `to`.

## 0.2.0

- Map mode on robot vacuum maps: people counted per room through doors.
- Lights: manual-off memory, perceptual fades, pre-lighting at doors.
- Position card for calibration.

## 0.1.0

- Distance rule: a room is left only through the door range, handover,
  safety timeout or release. Sub-areas, light control with retries.
