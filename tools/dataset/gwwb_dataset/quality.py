"""Quality report: gaps, unavailable channels, risks, unresolved identities and missing values.

Counts only. Unknown stays unknown: a missing value is counted by reason, never
replaced by zero, and an unavailable event channel is reported, never assumed quiet.
"""

GAP_BREAKS = ("gap", "source_error", "clock", "instance_reset")
LATE_FACTOR = 1.5


def _missing(observations):
    counts = {}

    def add(prefix, fields):
        for name, item in fields.items():
            reason = item.get("missing")
            if reason:
                slot = counts.setdefault(prefix + name, {})
                slot[reason] = slot.get(reason, 0) + 1

    for o in observations:
        add("self.", o["self"]["fields"])
        add("self.profile.", o["self"]["profile"])
        target = o["target"]
        if target["track"] is None:
            slot = counts.setdefault("target", {})
            slot[target["missing"]] = slot.get(target["missing"], 0) + 1
        else:
            add("target.", target["fields"])
            add("target.", {"distance": target["distance"]})
        for item in o["nearby"]:
            add(f"nearby.{item['kind']}.", dict(item["fields"], dx=item["dx"], dy=item["dy"]))
        add("context.", {"objective": o["context"]["objective"]})
    return {k: dict(sorted(v.items())) for k, v in sorted(counts.items())}


def report(dataset, runs, windows, observations, evidence, tracks, episodes):
    sources, gaps, late, transitions = [], [], [], []
    off, degraded, risks = [], [], {}
    in_run = {}
    for episode in episodes:
        for part in episode.run.spans:
            in_run.setdefault((episode.source["key"], part["span"]), set()).update(f["t_ms"] for f in part["frames"])
    for source in dataset["sources"]:
        key = source["key"]
        breaks, frames, outside, unchanged = {}, 0, 0, 0
        for span in source["spans"]:
            head, end = span["span"], span["end"]
            if end is not None:
                breaks[end["reason"]] = breaks.get(end["reason"], 0) + 1
                item = dict(source=key, span=head["span"], t_ms=end["t_ms"], reason=end["reason"])
                (gaps if end["reason"] in GAP_BREAKS else transitions).append(item)
            if head["capabilities"]["events"] == "off":
                off.append(dict(source=key, span=head["span"], map_id=head["map_id"]))
            covered = in_run.get((key, head["span"]), set())
            previous = None
            for frame in span["frames"]:
                frames += 1
                outside += frame["t_ms"] not in covered
                flags = sorted(k for k, v in frame["risks"].items() if v)
                for flag in flags:
                    risks[flag] = risks.get(flag, 0) + 1
                if flags and head["capabilities"]["events"] != "off":
                    degraded.append(dict(source=key, span=head["span"], t_ms=frame["t_ms"], flags=flags))
                if previous is not None:
                    step = frame["t_ms"] - previous["t_ms"]
                    if step > LATE_FACTOR * head["interval_ms"]:
                        late.append(dict(source=key, span=head["span"], t_ms=frame["t_ms"], interval_ms=step))
                    if (frame["tracks"], frame["events"], frame["quests"], frame["left"]) == \
                            (previous["tracks"], previous["events"], previous["quests"], previous["left"]):
                        unchanged += 1
                previous = frame
        record = source["record"]
        sources.append(dict(source=key, status=record["status"], origin=record["source"],
                            spans=len(record["summary"]["spans"]), frames=frames, events=record["summary"]["events"],
                            tracks=record["summary"]["tracks"], breaks=dict(sorted(breaks.items())),
                            open_span_at_end=bool(source["spans"]) and source["spans"][-1]["end"] is None,
                            frames_outside_runs=outside, unchanged_frames=unchanged))
    attempted = set()
    for source in dataset["sources"]:
        for span in source["spans"]:
            attempted.update(span["span"]["capabilities"]["kinds"])
    by_channel, empty = {}, {}
    for w in windows:
        by_channel[w["event_channel"]] = by_channel.get(w["event_channel"], 0) + 1
        if w["empty_interval"]:
            empty[w["empty_interval"]] = empty.get(w["empty_interval"], 0) + 1
    stages = {}
    for e in evidence:
        stages[e["stage"]] = stages.get(e["stage"], 0) + 1
    outcomes = {}
    for r in runs:
        outcomes[r["outcome"]] = outcomes.get(r["outcome"], 0) + 1
    ambiguities = [a for ep in episodes for a in ep.ambiguities]
    return dict(
        sources=sources,
        gaps=gaps, transitions=transitions, late_frames=late,
        unavailable_channels=dict(
            events_off_spans=off, degraded_event_frames=degraded,
            kinds_not_attempted=sorted({"self", "ally", "neutral", "enemy", "spirit_pet", "minion",
                                        "npc_minipet", "gadget", "item"} - attempted),
            not_recorded=["chat", "commands", "keystrokes"]),
        risks=dict(sorted(risks.items())),
        unresolved_identities=ambiguities,
        tracks=dict(total=len(tracks), model_unknown=sum(t["model"] is None for t in tracks),
                    ambiguous=sum(bool(t["ambiguous_with"]) for t in tracks)),
        window_breaks=[b for ep in episodes for b in ep.breaks],
        missing_values=_missing(observations),
        runs=dict(total=len(runs), complete=sum(r["complete"] for r in runs),
                  by_outcome=dict(sorted(outcomes.items())),
                  partial_sources=sum(s["status"] == "partial" for s in sources)),
        windows=dict(total=len(windows), by_event_channel=dict(sorted(by_channel.items())),
                     empty_intervals=dict(sorted(empty.items())),
                     repeated_observations=sum(w["repeated_observation"] for w in windows)),
        evidence=dict(by_stage=dict(sorted(stages.items())), outside_windows=sum(e["window"] is None for e in evidence),
                      commands=0),
        exclusions=dict(frames_outside_runs=sum(s["frames_outside_runs"] for s in sources),
                        reason="outside_route_criteria"),
        clock=dict(origin="session_start", drift="unknown", note="frame times from the recorder clock; "
                   "event times from the source; no wall-clock time is kept"),
    )
