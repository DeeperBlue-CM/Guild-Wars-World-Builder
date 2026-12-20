"""Coverage map builder shared by the widget and the offline CLI. Stdlib only.

``build`` merges session manifests and coverage summaries into one summary and
one report. ``render`` turns a report into a standalone, offline HTML page.
``build_local_map`` reads every saved and partial session of one local source
folder, skips any session that cannot be read and writes both outputs
atomically. Input files are only ever read.

An optional ``context_of(map_id)`` callable labels a scope as an event variant
of a map (for example a seasonal town) or as a regular map. The label is text
only: an event variant and its regular map keep separate map ids and therefore
separate scopes, and are never merged.
"""
import json
import os
from pathlib import Path
import re

from . import exploration
from .board import _check_path
from .world_store import load_session

PATHING_FORMAT = "gwwb-pathing"
VARIANTS_FORMAT = "gwwb-map-variants"
MAX_INPUT = exploration.MAX_BYTES
MAX_VARIANTS = 10000
MAX_LABEL = 64
CONTEXT_KINDS = ("event", "regular", "unknown")
ERRORS = dict(
    input="A session or summary could not be read. Nothing was summarized.",
    baseline="The baseline summary could not be read. Nothing was summarized.",
    pathing="The pathing file could not be read. Nothing was summarized.",
    context="The map variant file could not be read. Nothing was summarized.",
    output="The coverage map could not be written.",
)
HTML_NAME = "coverage-map.html"
SUMMARY_NAME = "coverage-summary.json"
_DIGEST = re.compile(r"[0-9a-f]{64}")


def _read(path):
    with open(path, "rb") as stream:
        data = stream.read(MAX_INPUT + 1)
    if not data or len(data) > MAX_INPUT:
        raise ValueError("Invalid input")
    return data


def _kind(data):
    try:
        head = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError("Invalid input") from None
    return head.get("format") if type(head) is dict else None


def _session(path, allow_partial, data=None):
    """Return (record, contribution, paths) for one manifest. Raises on any defect."""
    record, rows = load_session(path, allow_partial=allow_partial)
    if data is None:
        data = _read(path)
    if exploration.digest(data) != Path(path).stem:
        raise ValueError("Invalid input")
    item, lines = exploration.contribution(data, record, rows)
    return record, item, lines


def read_inputs(paths, allow_partial):
    """Return (contributions, paths_by_digest, summaries)."""
    contributions, tracks, summaries = [], {}, []
    for path in paths:
        data = _read(path)
        if _kind(data) == exploration.FORMAT:
            summaries.append(exploration.load_summary(data))
            continue
        _, item, lines = _session(path, allow_partial, data)
        contributions.append(item)
        tracks[item["digest"]] = lines
    return contributions, tracks, summaries


def read_pathing(path):
    data = _read(path)
    document = json.loads(data.decode("utf-8"))
    if (type(document) is not dict or document.get("format") != PATHING_FORMAT
            or document.get("version") != 1 or type(document.get("maps")) is not list):
        raise ValueError("Invalid pathing")
    return exploration.pathing_masks(document["maps"])


# Map context ------------------------------------------------------------------


def _positive(value):
    return type(value) is int and value > 0


def _label(value):
    return (type(value) is str and 0 < len(value) <= MAX_LABEL and value.isprintable()
            and value == value.strip())


def clean_context(value, map_id=None):
    """Return a normalised context dict, or None when the value is malformed."""
    if type(value) is not dict or not set(value) <= {"kind", "event", "base_map_id", "basis"}:
        return None
    kind, event = value.get("kind"), value.get("event")
    base, basis = value.get("base_map_id"), value.get("basis")
    if kind not in CONTEXT_KINDS or not _label(basis):
        return None
    if not (event is None or _label(event)) or not (base is None or _positive(base)):
        return None
    if kind != "event" and event is not None:
        return None
    if kind == "event":
        if base is not None and base == map_id:
            return None
    elif base is not None:
        # world_context names a regular map as its own base: shown without one.
        if map_id is not None and base != map_id:
            return None
        base = None
    return dict(kind=kind, event=event, base_map_id=base, basis=basis)


def context_from_variants(document):
    """Build ``context_of(map_id)`` from a gwwb-map-variants document.

    One implementation for the widget and the CLI: world_context. A listed
    variant is an event map of its base. A base of any variant is a regular
    map. Any other known map id is assumed regular, with the basis
    ``no_known_variant``. An unknown map id has no context.
    """
    from . import world_context
    classify = world_context.context_of(world_context.validate(document))

    def context_of(map_id):
        return classify(map_id) if _positive(map_id) else None

    return context_of


def read_context(path):
    """Read a private local gwwb-map-variants file into ``context_of``."""
    data = _read(path)
    return context_from_variants(json.loads(data.decode("utf-8")))


def _contexts(scopes, context_of):
    cache = {}
    for scope in scopes:
        map_id = scope["map_id"]
        if map_id not in cache:
            value = None
            if context_of is not None and map_id is not None:
                try:
                    value = clean_context(context_of(map_id), map_id)
                except Exception:  # A caller-supplied lookup never breaks the map.
                    value = None
            cache[map_id] = value
        scope["context"] = None if cache[map_id] is None else dict(cache[map_id])


# Build ------------------------------------------------------------------------


def _report(contributions, tracks, summaries, *, baseline, pathing, withdraw, context_of):
    try:
        current = exploration.merge([exploration.build_summary(contributions), *summaries])
        if withdraw:
            current = exploration.withdraw(current, withdraw)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("input") from None
    try:
        base = exploration.load_summary(_read(baseline)) if baseline else None
    except (OSError, ValueError):
        raise ValueError("baseline") from None
    try:
        if isinstance(pathing, (str, os.PathLike)):
            masks = read_pathing(pathing) if pathing else None
        else:
            masks = pathing or None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
        raise ValueError("pathing") from None
    try:
        scopes = exploration.scope_layers(current, baseline=base, pathing=masks)
    except ValueError:
        raise ValueError("baseline") from None
    kept = {c["digest"] for c in current["contributions"]}
    for scope in scopes:
        key = (scope["map_id"], scope["plane"])
        scope["paths"] = [line for ref in sorted(tracks) if ref in kept for line in tracks[ref].get(key, [])]
    _contexts(scopes, context_of)
    report = dict(state="ok" if scopes else "empty", grid=current["grid"],
                  contributions=len(current["contributions"]),
                  partial=sum(c["status"] == "partial" for c in current["contributions"]),
                  baseline=None if base is None else len(base["contributions"]),
                  pathing=masks is not None, scopes=scopes)
    return current, report


def build(inputs, *, baseline=None, pathing=None, withdraw=(), allow_partial=False, context_of=None):
    """Return (summary, report). Raises ValueError with a constant message key."""
    try:
        contributions, tracks, summaries = read_inputs(inputs, allow_partial)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("input") from None
    return _report(contributions, tracks, summaries, baseline=baseline, pathing=pathing,
                   withdraw=withdraw, context_of=context_of)


def _publish(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    except BaseException:
        try:
            temp.unlink()
        except OSError:
            pass
        raise


def render(report):
    data = json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False)
    data = data.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return PAGE.replace("__DATA__", data).encode("utf-8")


def _candidates(root):
    """Saved then partial manifests named by their digest, each list sorted by name."""
    found = []
    for folder, allow_partial in (("saved", False), ("partial", True)):
        directory = root / folder
        try:
            if not _check_path(directory, directory=True):
                continue
            names = sorted(p.name for p in directory.iterdir()
                           if p.suffix == ".json" and _DIGEST.fullmatch(p.stem))
        except (OSError, ValueError):
            continue
        found.extend((directory / name, allow_partial) for name in names)
    return found


def build_local_map(sessions_root, out_dir, *, context_of=None, pathing=None, max_sessions=500):
    """Build the coverage map of one local source folder (``<home>/sessions/<source>``).

    Reads ``saved/<sha256>.json`` and, as partial evidence, ``partial/<sha256>.json``.
    A session that cannot be read is skipped and counted. At most ``max_sessions``
    manifests are read, saved first, in name order; the rest are counted in
    ``omitted``, as is a partial manifest of a session that also has a saved one.
    ``pathing`` is a gwwb-pathing file path or masks from ``read_pathing``; an
    unreadable pathing file leaves coverage unknown. Writes ``coverage-map.html``
    and ``coverage-summary.json`` in ``out_dir`` and raises ValueError with a
    constant message only when they cannot be written.
    """
    root, out = Path(sessions_root), Path(out_dir)
    candidates = _candidates(root)
    limit = max(0, int(max_sessions))
    omitted = max(0, len(candidates) - limit)
    read, skipped, saved_sessions = [], 0, set()
    for path, allow_partial in candidates[:limit]:
        try:
            record, item, lines = _session(path, allow_partial)
        except Exception:  # One damaged session never blocks the others.
            skipped += 1
            continue
        session = record.get("session")
        if allow_partial and session in saved_sessions:
            omitted += 1
            continue
        if not allow_partial:
            saved_sessions.add(session)
        read.append((item, lines))
    contributions = [item for item, _ in read]
    tracks = {item["digest"]: lines for item, lines in read}
    masks = pathing if type(pathing) is dict else None
    if isinstance(pathing, (str, os.PathLike)):
        try:
            masks = read_pathing(pathing)
        except Exception:  # Coverage stays unknown rather than failing the map.
            masks = None
    try:
        summary, report = _report(contributions, tracks, [], baseline=None, pathing=masks,
                                  withdraw=(), context_of=context_of)
    except ValueError:
        # Defensive: every contribution came from a verified session, so this is unexpected.
        summary, report = _report([], {}, [], baseline=None, pathing=None, withdraw=(), context_of=None)
        skipped += len(contributions)
        contributions = []
    html, summary_path = out / HTML_NAME, out / SUMMARY_NAME
    try:
        _publish(summary_path, exploration.summary_bytes(summary))
        _publish(html, render(report))
    except (OSError, ValueError):
        raise ValueError(ERRORS["output"]) from None
    return dict(state=report["state"], html=html, summary=summary_path, sessions=len(contributions),
                skipped=skipped, omitted=omitted, scopes=len(report["scopes"]), pathing=report["pathing"])


PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:">
<title>GWWB Coverage Map</title>
<style>
:root{color-scheme:dark;--bg:#121212;--panel:#1d1d1d;--line:#3a3a3a;--text:#ececec;--muted:#b4b4b4;--amber:#E69F00;--blue:#0072B2;--focus:#56B4E9}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 system-ui,"Segoe UI",sans-serif}
header{padding:12px 16px;border-bottom:1px solid var(--line)}
h1{font-size:1.25rem;margin:0 0 6px}
h2{font-size:1.05rem;margin:0 0 6px}
.warn{margin:0;padding:8px 10px;border-left:4px solid var(--amber);background:#2a2316;max-width:72rem}
main{padding:12px 16px}
#workspace{display:grid;grid-template-columns:minmax(16rem,22rem) minmax(0,1fr);gap:16px;align-items:start}
@media (max-width:760px){#workspace{grid-template-columns:minmax(0,1fr)}}
aside{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:12px;min-width:0}
label{display:block}
select{width:100%;margin:4px 0 10px;padding:6px;background:#101010;color:var(--text);border:1px solid #6a6a6a;border-radius:4px;font:inherit}
fieldset{border:1px solid var(--line);border-radius:4px;margin:10px 0;padding:6px 10px}
fieldset label{display:flex;gap:8px;align-items:center;padding:3px 0}
input[type=checkbox]{width:18px;height:18px;margin:0}
:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
.sw{display:inline-block;width:22px;height:14px;flex:none;border:1px solid #777}
.sw-unknown{background:repeating-linear-gradient(45deg,#4a4a4a 0 2px,#1a1a1a 2px 6px)}
.sw-path{background:linear-gradient(transparent 5px,#fff 5px,#fff 8px,transparent 8px);border-color:#000}
.sw-potential{background:rgba(255,255,255,.12);border:1px dashed #fff}
.sw-observed{border:none;width:auto;height:auto;font-size:13px;letter-spacing:2px}
.sw-revisit{background:repeating-linear-gradient(-45deg,var(--amber) 0 2px,transparent 2px 6px)}
.sw-new{background:rgba(0,114,178,.75);border:2px solid #56B4E9}
#coverage{font-size:1.1rem;font-weight:600;margin:4px 0 2px}
#coverage-detail,#notes,#context{color:var(--muted);margin:0 0 8px;overflow-wrap:anywhere}
dl{display:grid;grid-template-columns:1fr auto;gap:2px 12px;margin:8px 0}
dt{color:var(--muted)}dd{margin:0;text-align:right;font-variant-numeric:tabular-nums}
figure{margin:0;min-width:0}
#frame{background:#0c0c0c;border:1px solid var(--line);border-radius:6px;padding:6px;overflow:hidden}
canvas{display:block;max-width:100%;margin:0 auto}
figcaption{color:var(--muted);margin-top:6px}
ul.kinds{list-style:none;padding:0;margin:4px 0;display:grid;grid-template-columns:repeat(auto-fill,minmax(9rem,1fr));gap:2px 8px}
details{margin-top:12px;background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:8px 12px}
summary{cursor:pointer}
.state{max-width:40rem;background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:16px}
#error{border-color:#D55E00}
</style>
</head>
<body>
<header>
<h1>GWWB Coverage Map</h1>
<p class="warn" id="privacy" role="note"><strong>Private by default.</strong> This page was generated on this computer from local sessions and can show your recorded path. Nothing is uploaded. Sharing this page, sharing the coverage summary and sharing a raw session are three separate choices.</p>
</header>
<main>
<section id="error" class="state" role="alert" hidden><h2>Sessions could not be read</h2><p id="error-text"></p><p>Check that every input is a complete GWWB session or coverage summary, then generate the map again.</p></section>
<section id="empty" class="state" hidden><h2>No exploration recorded yet</h2><p>No local character position was found in these inputs. Record a session on a map, then open the coverage map again.</p><p>Coverage unknown.</p></section>
<div id="workspace" hidden>
<aside aria-label="Map controls">
<label for="scope">Map and plane</label>
<select id="scope"></select>
<p id="context"></p>
<p id="coverage" aria-live="polite"></p>
<p id="coverage-detail"></p>
<fieldset><legend>Layers</legend>
<label><input type="checkbox" id="layer-unknown" checked><span class="sw sw-unknown" aria-hidden="true"></span>Unvisited or unknown</label>
<label><input type="checkbox" id="layer-path" checked><span class="sw sw-path" aria-hidden="true"></span>Player path and traversed cells</label>
<label><input type="checkbox" id="layer-potential" checked><span class="sw sw-potential" aria-hidden="true"></span>Potential observation</label>
<label><input type="checkbox" id="layer-observed" checked><span class="sw sw-observed" aria-hidden="true" id="observed-swatch"></span>Recorded observations</label>
<label><input type="checkbox" id="layer-revisit" checked><span class="sw sw-revisit" aria-hidden="true"></span>Needs another visit (faint: range only)</label>
<label><input type="checkbox" id="layer-new" checked><span class="sw sw-new" aria-hidden="true"></span>New contribution</label>
</fieldset>
<ul class="kinds" id="kinds" aria-label="Observation markers"></ul>
<dl id="counts"></dl>
<p id="notes"></p>
</aside>
<figure>
<div id="frame"><canvas id="map" role="img" tabindex="0"></canvas></div>
<figcaption id="caption"></figcaption>
<details id="revisit"><summary>Why cells need another visit</summary><ul id="reasons"></ul></details>
</figure>
</div>
</main>
<script type="application/json" id="data">__DATA__</script>
<script>
"use strict";
const data = JSON.parse(document.getElementById("data").textContent);
const $ = id => document.getElementById(id);
const KINDS = {
  enemy:{label:"Enemy",color:"#D55E00",glyph:"▲",shape:"triangle"},
  ally:{label:"Ally",color:"#56B4E9",glyph:"■",shape:"square"},
  npc_minipet:{label:"NPC or miniature",color:"#009E73",glyph:"●",shape:"circle"},
  gadget:{label:"Gadget",color:"#F0E442",glyph:"◆",shape:"diamond"},
  item:{label:"Item",color:"#CC79A7",glyph:"+",shape:"plus"},
  spirit_pet:{label:"Spirit or pet",color:"#E69F00",glyph:"★",shape:"star"},
  minion:{label:"Minion",color:"#BBBBBB",glyph:"✕",shape:"cross"},
  neutral:{label:"Neutral",color:"#FFFFFF",glyph:"○",shape:"ring"}
};
const ORDER = Object.keys(KINDS);
const REASONS = {
  map_unknown:"Map unknown",
  plane_unknown:"Plane unknown: kept apart from every known plane",
  low_dwell:"Low dwell time",
  gap:"Gap, teleport or source break next to this cell",
  source_risk:"Source possibly saturated or unsupported",
  range_unverified:"Only inside an unverified compass range"
};
const UNKNOWN = {
  map_unknown:"the map is unknown",
  plane_unknown:"the plane is unknown",
  no_reachable_mask:"no reachable mask was provided for this map",
  plane_unmapped:"this plane has no reviewed mapping to a pathing plane",
  empty_mask:"the reachable mask is empty",
  plane_mismatch:"traversed cells fall outside the mapped plane, so the mapping is in doubt"
};
const BASIS = {
  host_map_variant:"host map variant list",
  no_known_variant:"no known event variant"
};
const planeText = p => p === null ? "plane unknown" : "plane " + p;
const mapText = m => m === null ? "Map unknown" : "Map " + m;
const contextOf = s => s.context && (s.context.kind === "event" || s.context.kind === "regular") ? s.context : null;
function contextText(c){
  if (c.kind === "regular") return "regular";
  const name = c.event ? c.event + " variant" : "event variant";
  return c.base_map_id ? name + " of map " + c.base_map_id : name;
}
function scopeLabel(s){
  const c = contextOf(s);
  return mapText(s.map_id) + (c ? " · " + contextText(c) : "") + " · " + planeText(s.plane);
}
function contextDetail(s){
  const c = contextOf(s);
  if (!c) return "Season unknown: no map variant information for this map.";
  const basis = BASIS[c.basis] || c.basis;
  if (c.kind === "regular") return "Regular map, kept apart from any event variant (basis: " + basis + ").";
  return contextText(c).replace(/^./, x => x.toUpperCase()) + ", kept apart from the regular map (basis: " + basis + ").";
}
const key = (i, j) => i + "," + j;

function show(id){ $(id).hidden = false; }

if (data.state === "error") {
  $("error-text").textContent = data.message || "Nothing was summarized.";
  show("error");
} else if (!data.scopes || !data.scopes.length) {
  show("empty");
} else {
  init();
}

function init(){
  show("workspace");
  const select = $("scope");
  data.scopes.forEach((s, n) => {
    const option = document.createElement("option");
    option.value = String(n);
    option.textContent = scopeLabel(s);
    select.appendChild(option);
  });
  $("observed-swatch").textContent = ORDER.slice(0, 4).map(k => KINDS[k].glyph).join("");
  const kinds = $("kinds");
  for (const k of ORDER) {
    const li = document.createElement("li");
    const mark = document.createElement("span");
    mark.style.color = KINDS[k].color;
    mark.setAttribute("aria-hidden", "true");
    mark.textContent = KINDS[k].glyph + " ";
    li.appendChild(mark);
    li.appendChild(document.createTextNode(KINDS[k].label));
    kinds.appendChild(li);
  }
  select.addEventListener("change", update);
  for (const input of document.querySelectorAll("fieldset input")) input.addEventListener("change", draw);
  window.addEventListener("resize", draw);
  update();
}

function current(){ return data.scopes[Number($("scope").value) || 0]; }

function update(){
  const s = current();
  const c = s.coverage;
  $("context").textContent = contextDetail(s);
  if (c.status === "measured") {
    $("coverage").textContent = "Explored " + c.percent.toFixed(1) + "% of reachable cells";
    $("coverage-detail").textContent = c.traversed + " of " + c.reachable + " reachable cells traversed" +
      (c.outside ? ", " + c.outside + " traversed cells outside the mask" : "") + ".";
  } else {
    $("coverage").textContent = "Coverage unknown";
    $("coverage-detail").textContent = "No percentage: " + (UNKNOWN[c.reason] || "no denominator") + ". Counts only.";
  }
  const n = s.counts;
  const rows = [
    ["Traversed cells", n.traversed], ["Potential cells", n.potential], ["Observed cells", n.observed],
    ["Cells needing another visit", n.needs_revisit], ["New contribution", n.new],
    ["Cells confirmed by 2+ contributions", n.confirmed], ["Contributions, all maps", data.contributions]
  ];
  const dl = $("counts");
  dl.replaceChildren();
  for (const [label, value] of rows) {
    const dt = document.createElement("dt"); dt.textContent = label;
    const dd = document.createElement("dd"); dd.textContent = String(value);
    dl.append(dt, dd);
  }
  const notes = [];
  if (s.potential_status.includes("declared")) notes.push("Compass range is a declared host constant, not verified visibility.");
  if (s.potential_status.includes("unknown")) notes.push("Compass range unknown for some samples: the potential layer is incomplete.");
  if (s.plane === null) notes.push("Unknown plane: shown on its own, never merged into a known plane.");
  if (data.baseline === null) notes.push("No baseline: every qualifying cell counts as new.");
  if (!s.paths.length && n.traversed) notes.push("Path line unavailable: built from a summary, which never stores trajectories.");
  if (data.partial) notes.push(data.partial + " partial session(s) included.");
  $("notes").textContent = notes.join(" ");
  const counts = {};
  for (const [, , reasons] of s.needs_revisit) for (const r of reasons) counts[r] = (counts[r] || 0) + 1;
  const list = $("reasons");
  list.replaceChildren();
  const entries = Object.keys(REASONS).filter(r => counts[r]);
  if (!entries.length) {
    const li = document.createElement("li"); li.textContent = "No cell needs another visit under the current rules."; list.appendChild(li);
  }
  for (const r of entries) {
    const li = document.createElement("li");
    li.textContent = REASONS[r] + ": " + counts[r] + " cell" + (counts[r] === 1 ? "" : "s");
    list.appendChild(li);
  }
  const summary = scopeLabel(s) + ". " + $("coverage").textContent + ". " + n.traversed + " traversed, " +
    n.potential + " potential, " + n.observed + " observed, " + n.needs_revisit + " need another visit, " + n.new + " new.";
  $("map").setAttribute("aria-label", "Coverage map, " + summary);
  $("caption").textContent = summary + " Grid " + data.grid.cell_size + " host units per cell, north up.";
  draw();
}

function hatch(color, back, reverse){
  const tile = document.createElement("canvas");
  tile.width = tile.height = 8;
  const t = tile.getContext("2d");
  if (back) { t.fillStyle = back; t.fillRect(0, 0, 8, 8); }
  t.strokeStyle = color; t.lineWidth = 2;
  t.beginPath();
  if (reverse) { t.moveTo(0, 0); t.lineTo(8, 8); t.moveTo(-4, 4); t.lineTo(4, 12); t.moveTo(4, -4); t.lineTo(12, 4); }
  else { t.moveTo(0, 8); t.lineTo(8, 0); t.moveTo(-4, 4); t.lineTo(4, -4); t.moveTo(4, 12); t.lineTo(12, 4); }
  t.stroke();
  return tile;
}

function marker(ctx, shape, x, y, r){
  ctx.beginPath();
  if (shape === "triangle") { ctx.moveTo(x, y - r); ctx.lineTo(x + r, y + r * .8); ctx.lineTo(x - r, y + r * .8); ctx.closePath(); }
  else if (shape === "square") ctx.rect(x - r * .8, y - r * .8, r * 1.6, r * 1.6);
  else if (shape === "diamond") { ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath(); }
  else if (shape === "star") { for (let k = 0; k < 10; k++) { const a = -Math.PI / 2 + k * Math.PI / 5, q = k % 2 ? r * .45 : r; ctx[k ? "lineTo" : "moveTo"](x + q * Math.cos(a), y + q * Math.sin(a)); } ctx.closePath(); }
  else if (shape === "plus" || shape === "cross") {
    const w = r * .38, d = shape === "cross" ? Math.PI / 4 : 0;
    ctx.save(); ctx.translate(x, y); ctx.rotate(d);
    ctx.rect(-r, -w, 2 * r, 2 * w); ctx.rect(-w, -r, 2 * w, 2 * r);
    ctx.restore();
  } else ctx.arc(x, y, r * .85, 0, Math.PI * 2);
  ctx.fill(); ctx.stroke();
  if (shape === "ring") { ctx.beginPath(); ctx.fillStyle = "#000"; ctx.arc(x, y, r * .4, 0, Math.PI * 2); ctx.fill(); }
}

function draw(){
  const s = current();
  if (!s) return;
  const g = data.grid, size = g.cell_size, ox = g.origin[0], oy = g.origin[1];
  const on = id => $("layer-" + id).checked;
  const all = [...s.traversed, ...s.potential, ...s.needs_revisit, ...(s.reachable || [])];
  for (const cells of Object.values(s.observed)) all.push(...cells);
  const gpts = s.paths.flat().map(([x, y]) => [(x - ox) / size, (y - oy) / size]);
  let minI = Infinity, maxI = -Infinity, minJ = Infinity, maxJ = -Infinity;
  for (const [i, j] of all) { minI = Math.min(minI, i); maxI = Math.max(maxI, i); minJ = Math.min(minJ, j); maxJ = Math.max(maxJ, j); }
  for (const [x, y] of gpts) { minI = Math.min(minI, Math.floor(x)); maxI = Math.max(maxI, Math.floor(x)); minJ = Math.min(minJ, Math.floor(y)); maxJ = Math.max(maxJ, Math.floor(y)); }
  minI -= 1; minJ -= 1; maxI += 1; maxJ += 1;
  const cols = maxI - minI + 1, rows = maxJ - minJ + 1;
  const frame = $("frame");
  const width = Math.max(120, frame.clientWidth - 12);
  const height = Math.max(160, Math.min(window.innerHeight * 0.75, 900));
  const px = Math.max(1, Math.min(width / cols, height / rows));
  const canvas = $("map");
  const dpr = window.devicePixelRatio || 1;
  canvas.style.width = Math.floor(cols * px) + "px";
  canvas.style.height = Math.floor(rows * px) + "px";
  canvas.width = Math.floor(cols * px * dpr);
  canvas.height = Math.floor(rows * px * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const X = i => (i - minI) * px, Y = j => (maxJ - j) * px;
  const cell = (i, j) => ctx.fillRect(X(i), Y(j), px, px);
  ctx.fillStyle = "#0c0c0c"; ctx.fillRect(0, 0, cols * px, rows * px);
  const qualifying = new Set(s.traversed.map(([i, j]) => key(i, j)));
  for (const cells of Object.values(s.observed)) for (const [i, j] of cells) qualifying.add(key(i, j));
  if (on("unknown")) {
    ctx.fillStyle = ctx.createPattern(hatch("#4a4a4a", "#1a1a1a", false), "repeat");
    if (s.reachable) { for (const [i, j] of s.reachable) if (!qualifying.has(key(i, j))) cell(i, j); }
    else for (let i = minI; i <= maxI; i++) for (let j = minJ; j <= maxJ; j++) if (!qualifying.has(key(i, j))) cell(i, j);
  }
  if (on("potential") && s.potential.length) {
    const set = new Set(s.potential.map(([i, j]) => key(i, j)));
    ctx.fillStyle = "rgba(255,255,255,0.10)";
    for (const [i, j] of s.potential) cell(i, j);
    ctx.strokeStyle = "rgba(255,255,255,0.85)"; ctx.lineWidth = 1; ctx.setLineDash([4, 3]);
    ctx.beginPath();
    for (const [i, j] of s.potential) {
      const x = X(i), y = Y(j);
      if (!set.has(key(i, j + 1))) { ctx.moveTo(x, y); ctx.lineTo(x + px, y); }
      if (!set.has(key(i, j - 1))) { ctx.moveTo(x, y + px); ctx.lineTo(x + px, y + px); }
      if (!set.has(key(i - 1, j))) { ctx.moveTo(x, y); ctx.lineTo(x, y + px); }
      if (!set.has(key(i + 1, j))) { ctx.moveTo(x + px, y); ctx.lineTo(x + px, y + px); }
    }
    ctx.stroke(); ctx.setLineDash([]);
  }
  if (on("path")) { ctx.fillStyle = "rgba(235,235,235,0.38)"; for (const [i, j] of s.traversed) cell(i, j); }
  if (on("new")) {
    ctx.fillStyle = "rgba(0,114,178,0.70)"; ctx.strokeStyle = "#56B4E9"; ctx.lineWidth = Math.min(2, px / 4);
    for (const [i, j] of s.new) { cell(i, j); ctx.strokeRect(X(i) + .5, Y(j) + .5, px - 1, px - 1); }
  }
  if (on("revisit")) {
    // Range alone is a weak reason: lighter hatch, so gaps and low dwell stand out.
    ctx.fillStyle = ctx.createPattern(hatch("#E69F00", null, true), "repeat");
    for (const weak of [true, false]) {
      ctx.globalAlpha = weak ? 0.4 : 1;
      for (const [i, j, reasons] of s.needs_revisit)
        if ((reasons.length === 1 && reasons[0] === "range_unverified") === weak) cell(i, j);
    }
    ctx.globalAlpha = 1;
  }
  if (on("path")) {
    const P = ([x, y]) => [((x - ox) / size - minI) * px, (maxJ + 1 - (y - oy) / size) * px];
    for (const [width, color] of [[5, "#000"], [2.5, "#fff"]]) {
      ctx.strokeStyle = color; ctx.fillStyle = color; ctx.lineWidth = width; ctx.lineJoin = "round"; ctx.lineCap = "round";
      for (const line of s.paths) {
        const pts = line.map(P);
        ctx.beginPath(); ctx.moveTo(pts[0][0], pts[0][1]);
        for (const [x, y] of pts.slice(1)) ctx.lineTo(x, y);
        ctx.stroke();
        for (const end of [pts[0], pts[pts.length - 1]]) { ctx.beginPath(); ctx.arc(end[0], end[1], width + 0.5, 0, Math.PI * 2); ctx.fill(); }
      }
    }
  }
  if (on("observed")) {
    const r = Math.max(3, Math.min(9, px * .22));
    const slots = [[.5, .5], [.25, .25], [.75, .25], [.25, .75], [.75, .75], [.5, .2], [.5, .8], [.2, .5]];
    ctx.lineWidth = 1; ctx.strokeStyle = "#000";
    ORDER.forEach((k, n) => {
      const cells = s.observed[k] || [];
      ctx.fillStyle = KINDS[k].color;
      for (const [i, j] of cells) marker(ctx, KINDS[k].shape, X(i) + px * slots[n][0], Y(j) + px * slots[n][1], r);
    });
  }
}
</script>
</body>
</html>
"""
