//! Closed field tables of gwwb-session v1, mirrored from `world_schema.py`,
//! and the event, interaction and value rules shared with the v4 shapes
//! (`agent_events.py`, `rich_validation.py`). Changing a table requires a new
//! format version.
use super::{INVALID, require};
use serde_json::{Map, Value};

pub(super) type Fields = Map<String, Value>;

pub(super) const KINDS: [&str; 9] = [
    "self",
    "ally",
    "neutral",
    "enemy",
    "spirit_pet",
    "minion",
    "npc_minipet",
    "gadget",
    "item",
];
pub(super) const BREAKS: [&str; 7] = [
    "stop",
    "map_change",
    "loading",
    "instance_reset",
    "gap",
    "clock",
    "source_error",
];
pub(super) const RISKS: [&str; 4] = [
    "array_full",
    "competing_reader",
    "possibly_full",
    "unsupported",
];
const ROLES: [&str; 5] = ["hero", "henchman", "mercenary", "companion", "party"];
const EVENT_MODES: [&str; 3] = ["off", "peek", "cooperative"];
const COMPASS_STATUS: [&str; 2] = ["declared", "verified"];
const SKILL_SLOTS: usize = 8;
const CAPACITY: usize = 1000;

const PROFILE: [&str; 13] = [
    "name_ref",
    "primary",
    "secondary",
    "level",
    "weapon",
    "offhand",
    "chest",
    "legs",
    "head",
    "feet",
    "hands",
    "costume_body",
    "costume_head",
];
const METRICS: [&str; 12] = [
    "x",
    "y",
    "z",
    "orientation",
    "vx",
    "vy",
    "hp",
    "max_hp",
    "hp_regen",
    "energy",
    "max_energy",
    "energy_regen",
];
const FLAGS: [&str; 13] = [
    "bleeding",
    "crippled",
    "poisoned",
    "deep_wound",
    "conditioned",
    "enchanted",
    "hexed",
    "weapon_spell",
    "knocked_down",
    "moving",
    "attacking",
    "casting",
    "dead",
];
const INDIRECT: [&str; 6] = [
    "burning",
    "blindness",
    "cracked_armor",
    "dazed",
    "disease",
    "weakness",
];
const LIVING_REFERENCES: [&str; 4] = ["plane", "owner", "allegiance", "casting_skill"];
const SELF_PROFILE_EXTRA: [&str; 2] = ["skillbar", "attributes"];
const SELF_STATE_EXTRA: [&str; 3] = ["target", "recharge", "adrenaline"];
const OBJECT_STATE: [&str; 4] = ["x", "y", "z", "plane"];

fn living(kind: &str) -> bool {
    KINDS[..7].contains(&kind)
}

pub(super) fn profile_has(kind: &str, key: &str) -> bool {
    living(kind)
        && (PROFILE.contains(&key)
            || key == "role"
            || (kind == "self" && SELF_PROFILE_EXTRA.contains(&key)))
}

fn profile_len(kind: &str) -> usize {
    match kind {
        "self" => PROFILE.len() + 1 + SELF_PROFILE_EXTRA.len(),
        k if living(k) => PROFILE.len() + 1,
        _ => 0,
    }
}

pub(super) fn state_has(kind: &str, key: &str) -> bool {
    if living(kind) {
        METRICS.contains(&key)
            || FLAGS.contains(&key)
            || INDIRECT.contains(&key)
            || LIVING_REFERENCES.contains(&key)
            || (kind == "self" && SELF_STATE_EXTRA.contains(&key))
    } else {
        OBJECT_STATE.contains(&key)
    }
}

fn state_len(kind: &str) -> usize {
    let living_len = METRICS.len() + FLAGS.len() + INDIRECT.len() + LIVING_REFERENCES.len();
    match kind {
        "self" => living_len + SELF_STATE_EXTRA.len(),
        k if living(k) => living_len,
        _ => OBJECT_STATE.len(),
    }
}

/// Python `uint(n, minimum)`: a JSON integer (never a float or a boolean).
pub(super) fn uint(value: &Value, minimum: u64) -> Option<u64> {
    value.as_u64().filter(|n| *n >= minimum)
}

/// Python `_number`: a signed 64-bit integer or a finite float.
pub(super) fn number(value: &Value) -> bool {
    value.is_i64()
        || value
            .as_f64()
            .is_some_and(|f| value.is_f64() && f.is_finite())
}

/// Null or a positive identifier.
pub(super) fn reference(value: &Value) -> bool {
    value.is_null() || uint(value, 1).is_some()
}

fn slots(value: &Value, check: fn(&Value) -> bool) -> bool {
    match value {
        Value::Null => true,
        Value::Array(items) => {
            items.len() == SKILL_SLOTS && items.iter().all(|v| v.is_null() || check(v))
        }
        _ => false,
    }
}

fn attributes(value: &Value) -> bool {
    let Value::Array(rows) = value else {
        return value.is_null();
    };
    let mut previous = 0;
    for row in rows {
        let Some([id, base, total]) = row.as_array().map(Vec::as_slice) else {
            return false;
        };
        let Some(id) = uint(id, 1).filter(|id| *id > previous) else {
            return false;
        };
        if ![base, total]
            .iter()
            .all(|v| v.is_null() || uint(v, 0).is_some())
        {
            return false;
        }
        previous = id;
    }
    true
}

pub(super) fn check_profile(kind: &str, profile: &Value) -> Result<(), String> {
    let profile = profile.as_object().ok_or(INVALID)?;
    require(profile.len() == profile_len(kind))?;
    for (key, value) in profile {
        require(profile_has(kind, key))?;
        require(match key.as_str() {
            "role" => value.is_null() || value.as_str().is_some_and(|r| ROLES.contains(&r)),
            "skillbar" => slots(value, |v| uint(v, 1).is_some()),
            "attributes" => attributes(value),
            _ => reference(value),
        })?;
    }
    Ok(())
}

/// Type checks only. References are resolved by the stream validator.
pub(super) fn check_state(kind: &str, state: &Value, partial: bool) -> Result<(), String> {
    let state = state.as_object().ok_or(INVALID)?;
    require(partial || state.len() == state_len(kind))?;
    for (key, value) in state {
        require(state_has(kind, key))?;
        let key = key.as_str();
        require(match key {
            "x" | "y" => number(value),
            _ if METRICS.contains(&key) => value.is_null() || number(value),
            _ if FLAGS.contains(&key) => value.is_null() || value.is_boolean(),
            _ if INDIRECT.contains(&key) => value.is_null() || value == &Value::Bool(true),
            "plane" => value.is_null() || uint(value, 0).is_some(),
            "owner" | "allegiance" | "casting_skill" | "target" => reference(value),
            "recharge" => slots(value, |v| uint(v, 0).is_some()),
            "adrenaline" => slots(value, number),
            _ => false,
        })?;
    }
    Ok(())
}

fn exact_keys(map: &Fields, keys: &[&str]) -> bool {
    map.len() == keys.len() && keys.iter().all(|k| map.contains_key(*k))
}

pub(super) fn object<'a>(value: &'a Value, keys: &[&str]) -> Result<&'a Fields, String> {
    let map = value.as_object().ok_or(INVALID)?;
    require(exact_keys(map, keys))?;
    Ok(map)
}

/// Returns the capability kinds of a valid span.
pub(super) fn check_capabilities(caps: &Value) -> Result<Vec<String>, String> {
    let caps = object(caps, &["compass", "events", "kinds", "party_roles"])?;
    let compass = object(&caps["compass"], &["radius", "status"])?;
    let (radius, status) = (&compass["radius"], &compass["status"]);
    if radius.is_null() {
        require(status.is_null())?;
    } else {
        require(
            radius.is_f64()
                && radius.as_f64().is_some_and(|r| 0.0 < r && r < 1e6)
                && status.as_str().is_some_and(|s| COMPASS_STATUS.contains(&s)),
        )?;
    }
    require(
        caps["events"]
            .as_str()
            .is_some_and(|e| EVENT_MODES.contains(&e)),
    )?;
    require(caps["party_roles"].is_boolean())?;
    let kinds = caps["kinds"].as_array().ok_or(INVALID)?;
    let mut names: Vec<String> = Vec::with_capacity(kinds.len());
    for kind in kinds {
        let kind = kind.as_str().ok_or(INVALID)?;
        // Sorted, without duplicates, as sorted(set(kinds)).
        require(KINDS.contains(&kind) && names.last().is_none_or(|last| last.as_str() < kind))?;
        names.push(kind.to_owned());
    }
    Ok(names)
}

/// Rows of one stream keep source order: the first lies at or after `lower`,
/// each later one at or after its predecessor, all at or before `now`.
pub(super) fn ordered(rows: &Value, mut lower: u64, now: u64) -> Result<&Vec<Value>, String> {
    let rows = rows.as_array().ok_or(INVALID)?;
    for row in rows {
        let t = row
            .as_object()
            .and_then(|r| r.get("t_ms"))
            .and_then(|t| uint(t, lower))
            .ok_or(INVALID)?;
        require(t <= now)?;
        lower = t;
    }
    Ok(rows)
}

fn produced(code: u64) -> bool {
    matches!(code, 1..=8 | 13..=18 | 30..=38 | 40..=42 | 50 | 51 | 60 | 70 | 80 | 81)
}

/// One event in the v4 shape. `possibly_full` comes from the frame risks.
pub(super) fn check_events(
    events: &Value,
    possibly_full: bool,
    lower: u64,
    now: u64,
    visible: impl Fn(u64) -> bool,
) -> Result<usize, String> {
    let rows = ordered(events, lower, now)?;
    require(rows.len() <= CAPACITY && (rows.len() < CAPACITY || possibly_full))?;
    for row in rows {
        let row = object(
            row,
            &[
                "t_ms",
                "code",
                "actor",
                "recipient",
                "kind",
                "value",
                "unit",
                "magnitude",
            ],
        )?;
        let code = uint(&row["code"], 1).ok_or(INVALID)?;
        require(produced(code))?;
        let (actor, recipient) = (&row["actor"], &row["recipient"]);
        require(reference(actor) && reference(recipient))?;
        require(!actor.is_null() || !recipient.is_null())?;
        match code {
            6 | 17 | 40 | 41 | 60 => require(actor.is_null())?,
            1 | 2 | 13 | 42 | 30..=33 => {}
            _ => require(recipient.is_null())?,
        }
        for party in [actor, recipient] {
            require(party.as_u64().is_none_or(&visible))?;
        }
        let kind = match code {
            1..=8 | 60 | 70 | 80 | 81 => Some("skill"),
            16 => Some("disabled"),
            38 => Some("max_hp_notice"),
            40..=42 => Some("effect"),
            _ => None,
        };
        require(label(&row["kind"]) == Some(kind))?;
        let value = &row["value"];
        if !value.is_null() {
            let value = uint(value, 0).ok_or(INVALID)?;
            require(match kind {
                Some("skill" | "effect") => value > 0,
                Some(_) => code != 16 || value <= 1,
                None => false,
            })?;
        }
        let unit = match code {
            17 | 18 => Some("seconds"),
            30 | 31 | 33 | 51 => Some("fraction"),
            32 => Some("signed"),
            34..=37 => Some("unverified"),
            50 => Some("amount"),
            80 => Some("milliseconds"),
            _ => None,
        };
        require(label(&row["unit"]) == Some(unit))?;
        let magnitude = &row["magnitude"];
        if !magnitude.is_null() {
            require(unit.is_some() && number(magnitude))?;
            let n = magnitude.as_f64().ok_or(INVALID)?;
            require((code != 32 || n <= 0.0) && (code != 33 || n > 0.0))?;
        }
    }
    Ok(rows.len())
}

/// `Some(None)` for null, `Some(Some(text))` for a string, `None` otherwise.
fn label(value: &Value) -> Option<Option<&str>> {
    match value {
        Value::Null => Some(None),
        Value::String(s) => Some(Some(s.as_str())),
        _ => None,
    }
}

fn ascending_ids(value: &Value) -> Result<Vec<u64>, String> {
    let mut ids = Vec::new();
    for item in value.as_array().ok_or(INVALID)? {
        let id = uint(item, 1).ok_or(INVALID)?;
        require(ids.last().is_none_or(|last| *last < id))?;
        ids.push(id);
    }
    Ok(ids)
}

pub(super) enum Interaction {
    Begin {
        interaction: u64,
        subject: u64,
        gadget: bool,
        offered: Vec<u64>,
    },
    Sent {
        interaction: u64,
        sent: u64,
        offered_natively: bool,
    },
    Response {
        interaction: u64,
        for_choice: u64,
    },
}

pub(super) fn interaction(row: &Value) -> Result<Interaction, String> {
    let map = row.as_object().ok_or(INVALID)?;
    let id = map
        .get("interaction")
        .and_then(|i| uint(i, 1))
        .ok_or(INVALID)?;
    if map.contains_key("subject") {
        let row = object(
            row,
            &[
                "t_ms",
                "instance",
                "subject",
                "interaction",
                "gadget",
                "context",
                "dialogue",
                "offered",
                "inferred",
            ],
        )?;
        require(uint(&row["instance"], 1).is_some())?;
        let subject = uint(&row["subject"], 1).ok_or(INVALID)?;
        let gadget = row["gadget"].as_bool().ok_or(INVALID)?;
        require(reference(&row["context"]) && reference(&row["dialogue"]))?;
        let offered = ascending_ids(&row["offered"])?;
        let inferred = ascending_ids(&row["inferred"])?;
        require(inferred.iter().all(|i| offered.binary_search(i).is_err()))?;
        Ok(Interaction::Begin {
            interaction: id,
            subject,
            gadget,
            offered,
        })
    } else if map.contains_key("sent") {
        let row = object(row, &["t_ms", "interaction", "sent", "offered_natively"])?;
        Ok(Interaction::Sent {
            interaction: id,
            sent: uint(&row["sent"], 1).ok_or(INVALID)?,
            offered_natively: row["offered_natively"].as_bool().ok_or(INVALID)?,
        })
    } else {
        let row = object(row, &["t_ms", "interaction", "response", "for_choice"])?;
        require(uint(&row["response"], 1).is_some())?;
        Ok(Interaction::Response {
            interaction: id,
            for_choice: uint(&row["for_choice"], 1).ok_or(INVALID)?,
        })
    }
}

/// Python `delta.different`: values of another JSON type, unequal values or
/// zeros of opposite sign. Inside lists Python equality applies, so `0` and
/// `0.0` are the same element there, as in `delta.py`.
pub(super) fn different(a: &Value, b: &Value) -> bool {
    let float_zero_sign = match (a, b) {
        (Value::Number(x), Value::Number(y)) if x.is_f64() && y.is_f64() => {
            let (x, y) = (x.as_f64().unwrap_or(0.0), y.as_f64().unwrap_or(0.0));
            x == 0.0 && x.is_sign_negative() != y.is_sign_negative()
        }
        _ => false,
    };
    json_type(a) != json_type(b) || !py_eq(a, b) || float_zero_sign
}

fn json_type(value: &Value) -> u8 {
    match value {
        Value::Null => 0,
        Value::Bool(_) => 1,
        Value::Number(n) if n.is_f64() => 3,
        Value::Number(_) => 2,
        Value::String(_) => 4,
        Value::Array(_) => 5,
        Value::Object(_) => 6,
    }
}

/// Python `==` on decoded JSON: booleans, integers and floats compare by
/// exact numeric value.
fn py_eq(a: &Value, b: &Value) -> bool {
    fn numeric(value: &Value) -> Option<Result<i128, f64>> {
        match value {
            Value::Bool(b) => Some(Ok(i128::from(*b))),
            Value::Number(n) => Some(match (n.as_u64(), n.as_i64()) {
                (Some(u), _) => Ok(i128::from(u)),
                (_, Some(i)) => Ok(i128::from(i)),
                _ => Err(n.as_f64().unwrap_or(f64::NAN)),
            }),
            _ => None,
        }
    }
    match (a, b) {
        (Value::Null, Value::Null) => true,
        (Value::String(x), Value::String(y)) => x == y,
        (Value::Array(x), Value::Array(y)) => {
            x.len() == y.len() && x.iter().zip(y).all(|(p, q)| py_eq(p, q))
        }
        (Value::Object(x), Value::Object(y)) => {
            x.len() == y.len() && x.iter().all(|(k, v)| y.get(k).is_some_and(|w| py_eq(v, w)))
        }
        _ => match (numeric(a), numeric(b)) {
            (Some(Ok(x)), Some(Ok(y))) => x == y,
            (Some(Err(x)), Some(Err(y))) => x == y,
            (Some(Ok(i)), Some(Err(f))) | (Some(Err(f)), Some(Ok(i))) => {
                f.fract() == 0.0 && f.abs() < 1.7e38 && f as i128 == i
            }
            _ => false,
        },
    }
}

pub(super) fn diff(values: &Fields, old: &Fields) -> Fields {
    values
        .iter()
        .filter(|(k, v)| old.get(*k).is_none_or(|o| different(v, o)))
        .map(|(k, v)| (k.clone(), v.clone()))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn different_matches_python_delta_rules() {
        assert!(different(&json!(1), &json!(1.0)));
        assert!(different(&json!(0.0), &json!(-0.0)));
        assert!(different(&json!(true), &json!(1)));
        assert!(different(&json!(null), &json!(0)));
        assert!(!different(&json!(2.5), &json!(2.5)));
        // Python list equality: [0] == [0.0] and [-0.0] == [0.0].
        assert!(!different(&json!([0, null]), &json!([0.0, null])));
        assert!(!different(&json!([-0.0]), &json!([0.0])));
        assert!(different(&json!([1, 2]), &json!([2, 1])));
        assert!(different(
            &json!([9007199254740993_u64]),
            &json!([9007199254740992.0])
        ));
    }

    #[test]
    fn closed_tables_have_python_sizes() {
        assert_eq!(profile_len("self"), 16);
        assert_eq!(profile_len("enemy"), 14);
        assert_eq!(profile_len("item"), 0);
        assert_eq!(state_len("self"), 38);
        assert_eq!(state_len("minion"), 35);
        assert_eq!(state_len("gadget"), 4);
    }
}
