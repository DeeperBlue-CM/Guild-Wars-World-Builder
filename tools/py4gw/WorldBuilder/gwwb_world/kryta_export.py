"""Pure, offline preview of reviewed synthetic placements for one map.

The temporary target only carries static placements. No loader, game, pack,
filesystem access or publication is part of this adapter.
"""

from collections import Counter
from hashlib import sha256
import json
import math
import re
import struct
from types import MappingProxyType

from .visit import decode_visit


TARGET = MappingProxyType({
    "head": "41da0983de7a5a1dc5e264b6948a58a50058b207",
    "population_sha256": "a002171367c1385063a0c9b0f65c20c993fde8c831bf2b6317479eda6d2bf891",
    "pack_sha256": "540c915592b38c7af584cd9de3f78895dcda42d2bd885456fe4e7b5f0ee1b607",
})


def _require(ok, reason="invalid_metadata"):
    if not ok:
        raise ValueError(reason)


def _keys(row, fields):
    _require(type(row) is dict and row.keys() == set(fields.split()), "invalid_fields")


def _list(items):
    _require(type(items) is list)
    return items


def _integer(n, high=2**32 - 1, low=0):
    _require(type(n) is int and low <= n <= high, "integer_out_of_range")
    return n


def _f32(value):
    # Refuse lossy rounding, even when the target parser would accept the number.
    _require(type(value) in (float, int) and abs(value) < 2**128, "invalid_f32")
    try:
        rounded, = struct.unpack("!f", struct.pack("!f", value))
    except (OverflowError, struct.error):
        raise ValueError("invalid_f32") from None
    _require(rounded == value, "lossy_f32")
    return value


def _units(items):
    for unit in _list(items):
        _integer(unit, 65535)


def _tag(tag):
    # Closed labels avoid forwarding free text, paths or names from a review.
    _require(type(tag) is str and re.fullmatch(r"SYN-[0-9]{1,16}", tag), "invalid_label")


def _ranges(ranges):
    _keys(ranges, "living gadget ground_item map_object")
    for n in ranges.values():
        _require(_f32(n) >= 0, "negative_range")


def _definition(row):
    _keys(row, "id model_file h000a visual h0012 flags profession level name model_files health energy recorded")
    _tag(row["recorded"])
    for key in ("id", "model_file", "h000a", "visual", "h0012", "flags"):
        _integer(row[key])
    _integer(row["profession"], 255)
    _integer(row["level"], 255)
    _units(row["name"])
    for model in _list(row["model_files"]):
        _integer(model)
    for key in ("health", "energy"):
        if row[key] is not None:
            _integer(row[key], 2**31 - 1, -(2**31))


def _gadget(row):
    _keys(row, "model message dword1 dword2 byte name recorded")
    _tag(row["recorded"])
    _integer(row["model"])
    if row["message"] == "0x0108":
        _require(all(row[k] is None for k in ("dword1", "dword2", "byte", "name")))
    else:
        _require(row["message"] == "0x0107")
        _integer(row["dword1"])
        _integer(row["dword2"])
        _integer(row["byte"], 255)
        _units(row["name"])


def _index(rows, key, check):
    result = {}
    for row in _list(rows):
        check(row)
        _require(row[key] not in result, "duplicate_id")
        result[row[key]] = row
    return result


def _agent(row, definitions, models):
    _require(type(row) is dict)
    common = "kind recorded_agent recorded_seq what direction load_phase x y plane "
    if row.get("kind") == "gadget":
        _keys(row, common + "model h0027 flags")
        _require(_integer(row["model"]) in models, "missing_model")
        _f32(row["h0027"])
        _integer(row["flags"])
    else:
        _require(row.get("kind") == "living", "unsupported_kind")
        _keys(row, common + "definition name level speed team items weapons properties moved")
        _require(_integer(row["definition"]) in definitions, "missing_definition")
        _require(type(row["moved"]) is bool)
        _require(type(row["team"]) is str and re.fullmatch("[A-Za-z0-9_]{4}", row["team"]))
        _require(_f32(row["speed"]) >= 0)
        if row["name"] is not None:
            _units(row["name"])
        if row["level"] is not None:
            _integer(row["level"])
        _require(row["items"] == [] and row["weapons"] == [None, None] and row["properties"] == [],
                 "unsupported_equipment_or_properties")
    _integer(row["recorded_agent"])
    _integer(row["recorded_seq"])
    _tag(row["what"])
    _require(row["load_phase"] in ("before_player", "after_load_finish"))
    _f32(row["x"])
    _f32(row["y"])
    _integer(row["plane"], 65535)
    direction = _list(row["direction"])
    _require(len(direction) == 2 and math.isclose(math.hypot(*map(_f32, direction)), 1, rel_tol=2**-22),
             "invalid_direction")


def _population(document, map_id):
    _keys(document, "note information map_id ranges definitions gadget_models agents")
    _require(type(document["note"]) is str and type(document["information"]) is str)
    _require(_integer(document["map_id"]) == map_id, "wrong_baseline_map")
    _ranges(document["ranges"])
    definitions = _index(document["definitions"], "id", _definition)
    models = _index(document["gadget_models"], "model", _gadget)
    agents = _index(document["agents"], "recorded_agent", lambda row: _agent(row, definitions, models))
    _require(len({agent["recorded_seq"] for agent in agents.values()}) == len(agents), "duplicate_sequence")
    return {"agents": agents, "definitions": definitions, "gadget_models": models}


def _unique_pairs(pairs):
    row = dict(pairs)
    _require(len(row) == len(pairs), "duplicate_key")
    return row


def _json(obj):
    return (json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n").encode()


def _diff(document, baseline):
    current = _population(document, document["map_id"])
    base = None
    if baseline is not None:
        _require(type(baseline) is bytes, "invalid_baseline")
        base = json.loads(baseline.decode("utf-8"), object_pairs_hook=_unique_pairs)
        _require(type(base) is dict, "invalid_baseline")
    previous = _population(base, document["map_id"]) if base is not None else {}
    result = {"baseline_sha256": sha256(baseline).hexdigest() if baseline is not None else None,
              "ranges_changed": base is None or base["ranges"] != document["ranges"],
              "metadata_changed": base is None or any(base[k] != document[k] for k in ("note", "information"))}
    for name, new in current.items():
        old = previous.get(name, {})
        result[name] = dict(added=sorted(new.keys() - old.keys()),
                            removed=sorted(old.keys() - new.keys()),
                            changed=sorted(i for i in new.keys() & old.keys() if new[i] != old[i]))
    return result


def _placement(decision, visits, review, definitions, models):
    _require(type(decision) is dict and decision.get("approved") is True, "not_reviewed")
    _keys(decision, "approved visit sample local_id observed_model agent")
    digest = decision["visit"]
    _require(type(digest) is str and digest in visits, "missing_visit")
    visit = visits[digest]
    _require(visit["source"] == review["source"] and visit["map_id"] == review["map_id"]
             and visit["context"] == review["context"], "wrong_scope")
    kind = {"npc": "living", "enemy": "living", "gadget": "gadget"}.get(visit["category"])
    _require(kind is not None, "unsupported_category")
    index = _integer(decision["sample"], len(visit["samples"]) - 1)
    local_id = _integer(decision["local_id"], 2**64 - 1, 1)
    observed = next((o for o in visit["samples"][index]["observations"] if o["local_id"] == local_id), None)
    _require(observed is not None, "missing_observation")
    _require(observed["model_id"] is not None, "unknown_model")
    _require(observed["model_id"] == _integer(decision["observed_model"], 2**64 - 1, 1), "model_mismatch")
    _require(observed["plane"] is not None, "unknown_plane")
    row = decision["agent"]
    _require(type(row) is dict and row.get("kind") == kind, "kind_mismatch")
    _require(not (row.keys() & {"x", "y", "plane"}), "coordinate_override")
    # The target mapping comes from review. A provider model ID does not imply a target definition.
    agent = dict(row, x=observed["x"], y=observed["y"], plane=observed["plane"])
    _agent(agent, definitions, models)
    return agent, dict(visit=digest, sample=index, local_id=local_id, version=visit["version"],
                       observed_model=observed["model_id"], recorded_agent=agent["recorded_agent"])


def _groups(groups, living_ids, exclusions):
    # No group field in the target. Preserve only reviewed references in the sidecar.
    result = {}
    for index, group in enumerate(_list(groups)):
        _keys(group, "id approved members")
        key = _integer(group["id"])
        _require(key not in result, "duplicate_group")
        members = [_integer(i) for i in _list(group["members"])]
        if (group["approved"] is not True or len(members) < 2 or len(set(members)) != len(members)
                or not set(members) <= living_ids):
            exclusions.append(dict(group=index, reason="unsupported_or_unreviewed_members"))
            continue
        result[key] = sorted(members)
    return [dict(id=k, members=result[k]) for k in sorted(result)]


def build_export(visits, review, baseline=None):
    """Return (agents.json bytes or None, JSON-safe report). Never modify inputs."""
    fields = "version target map_id context source reviewer revision approved ranges definitions gadget_models placements"
    _keys(review, fields + (" groups" if type(review) is dict and "groups" in review else ""))
    _require(_integer(review["version"]) == 1 and review["target"] == TARGET, "unsupported_target")
    _require(review["source"] == "synthetic" and review["approved"] is True, "scope_not_approved")
    for key in ("reviewer", "revision", "map_id", "context"):
        _integer(review[key], 2**31 - 1, 1)
    _ranges(review["ranges"])
    definitions = _index(review["definitions"], "id", _definition)
    models = _index(review["gadget_models"], "model", _gadget)
    inputs = {}
    for data in visits:
        visit = decode_visit(data)
        inputs[sha256(data).hexdigest()] = visit
    included, excluded, candidates = [], [], []
    for i, decision in enumerate(_list(review["placements"])):
        try:
            agent, proof = _placement(decision, inputs, review, definitions, models)
        except ValueError as exc:
            excluded.append(dict(placement=i, reason=str(exc)))
            continue
        candidates.append((i, agent, proof))

    # Reject all parties to a conflict. Input order cannot select a winner.
    ids = Counter(row["recorded_agent"] for _, row, _ in candidates)
    sequences = Counter(row["recorded_seq"] for _, row, _ in candidates)
    tracks = Counter((proof["visit"], proof["local_id"]) for _, _, proof in candidates)
    agents = []
    for index, row, proof in sorted(candidates, key=lambda item: item[1]["recorded_seq"]):
        if (ids[row["recorded_agent"]] > 1 or sequences[row["recorded_seq"]] > 1
                or tracks[proof["visit"], proof["local_id"]] > 1):
            excluded.append(dict(placement=index, reason="conflicting_placement"))
            continue
        agents.append(row)
        included.append(proof)
    used = Counter(proof["visit"] for proof in included)
    for digest, visit in sorted(inputs.items()):
        skipped = sum(len(s["observations"]) for s in visit["samples"]) - used[digest]
        if skipped:
            excluded.append(dict(visit=digest, observations=skipped, reason="observations_not_exported"))
    living_ids = {row["recorded_agent"] for row in agents if row["kind"] == "living"}
    groups = _groups(review.get("groups", []), living_ids, excluded)
    used_defs = {row["definition"] for row in agents if row["kind"] == "living"}
    used_models = {row["model"] for row in agents if row["kind"] == "gadget"}
    for key in sorted(definitions.keys() - used_defs):
        excluded.append(dict(definition=key, reason="unused_definition"))
    for key in sorted(models.keys() - used_models):
        excluded.append(dict(model=key, reason="unused_model"))
    report = dict(version=1, target=dict(TARGET), map_id=review["map_id"], context=review["context"],
                  reviewer=review["reviewer"], revision=review["revision"], source=review["source"],
                  review_sha256=sha256(_json(review)).hexdigest(), included=included, excluded=excluded,
                  groups_sidecar_only=groups, sha256=None, diff=None,
                  unsupported=["z", "movement", "groups", "dialogue", "quests", "context_conditions"])
    if not agents:
        return None, report
    document = dict(note="GWWB synthetic preview", information="review-sha256:" + report["review_sha256"],
                    map_id=review["map_id"], ranges=review["ranges"], agents=agents,
                    definitions=[definitions[i] for i in sorted(used_defs)],
                    gadget_models=[models[i] for i in sorted(used_models)])
    data = _json(document)
    report["diff"] = _diff(document, baseline)
    report["sha256"] = sha256(data).hexdigest()
    return data, report
