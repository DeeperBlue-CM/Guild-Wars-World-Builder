# ADR 0004 · Explored areas on the in-game mission map

**Status:** accepted, first field check passed (owner, 20 December 2026), measurements pending · **Date:** 20 December 2026 · **Base:** `9ff1c3b` · **Related:** [ADR 0002](0002-map-decor-and-seasonal-context.md), [exploration-mask.md](../exploration-mask.md)

ADR 0003 (calendar context) is independent. The map layer does not use the calendar: it shows places, not seasons.

## Context

The owner found the offline coverage page hard to use and asked for the explored areas on the game's own map, "like Texmod does for cartography".

- Texmod replaces game textures with prepared image files. Using that approach would mean another tool that hooks the game, or changed game graphics files. Both are outside the project rules. A prepared texture also cannot follow the owner's recordings.
- Py4GW Reforged already draws over the mission map. Its own Map Overlay widget renders the walkable terrain through `DXOverlay`, in world space, clipped to the mission map frame (`py4gwcorelib_src/map_overlay/terrain.py`, with the `AxisAlignedProjection` transform). The geometry is kept by the overlay and only the transform changes each frame.
- The exploration rules and the 256-unit grid already exist (`exploration.py`), and the offline map is built from the same saved recordings.

## Decision

1. **Draw with Py4GW's public overlay, nothing else.**
   - `world_overlay_host.MissionMapPainter` keeps one retained `DXOverlay` per layer. It sends the geometry once per change and sets the transform each frame. That transform is the pan, zoom, scale and clip rectangle that Py4GW's terrain uses in mission mode.
   - Drawing happens only while the mission map of the current map is open.
   - No game file, texture, native library or Py4GW file is changed.
   - If the Py4GW modules are missing or have moved, the layer is unavailable and the widget works as before.
2. **Three layers, nothing else painted.**
   - **walked**: cells crossed in saved recordings, under the exploration rules.
   - **compass range**: cells inside the declared compass radius that were not walked.
   - **new**: cells walked in the recording in progress and in no saved recording.
   - An undrawn cell is unknown: it is never shown as unexplored or unreachable, and no percentage is shown.
   - The flat map merges every host plane. The offline map keeps planes apart, because a plane is not a floor.
3. **Read off the host thread, once per recording.**
   - A worker thread reads the saved recordings of the current map when the map changes, and again after a new recording is saved.
   - Each saved recording is scanned once. Its cells per map go to a private cache, `<home>/cache/map-layer/<source>/<manifest sha256>.json`, format `gwwb-map-layer-cache` v1. The cache stores the grid and the rules; a cache that differs is ignored and rebuilt.
   - The cache is derived data, never shared, and safe to delete.
   - The layer for the recording in progress uses the samples the recorder has just written: the last local-character sample and a counter. It never reads the game a second time.
4. **Never in the way of a recording.**
   - A drawing or read failure turns the layer off with a constant message.
   - The recorder is unaffected.
   - The toggle is kept in `recorder.json` as `map_layer`.

## Alternatives considered

| Option | Why not |
| --- | --- |
| Texture replacement (Texmod style) | Needs another tool attached to the game, or changed game graphics files. A static image cannot follow recordings. Outside the project rules. |
| ImGui immediate drawing (one call per cell per frame, in screen space) | Simple and certain to align, but its cost per frame grows with the explored area in Python. Kept as the fallback if the retained geometry misbehaves in the field. |
| A custom native renderer | New attachment code. Excluded. |
| Only improve the offline page | Does not answer the request. The page stays for detail, per plane, outside the game. |

## Impact

- **gwwb-session v1:** unchanged.
- **Recorder:** two new in-memory fields, `last_self` and `self_seq`. No new disk format.
- **New private files:**
  - `gwwb-map-layer-cache` v1, derived and deletable;
  - the `map_layer` preference.
- **Test fixture:** SYN-MAPLAYER-01, in `tests/py4gw/test_world_overlay.py`. Py4GW drawing is faked, and the recordings are synthetic.
- **Measured on the owner's computer with 32-bit Python 3.13** (counts not published):
  - reading one outpost's recordings without a cache took about 1.6 s on the worker;
  - with the cache it took 14 ms;
  - merging the cells into rectangles took under 1 ms.

## Open points for field review

First field check, 20 December 2026: the owner installed the layer and reported that it works on the mission map. No measured values were sent back yet.

- **Alignment and fill.** The retained primitives are assumed to be filled polygons in game units, like Py4GW's terrain. Check that the layer sits on the paths you walked at several zoom levels, and that it is filled rather than outlined.
- **Draw cost.** Details shows the slowest draw in ms.
- **Stutter.** Check whether the first read of a map without a cache causes a visible stutter.
- **Compass.** The compass and the world map are not covered yet.

**Reviewer:** owner, during the field test.
