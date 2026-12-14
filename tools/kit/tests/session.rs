//! SYN-WORLD-03. Handcrafted gwwb-session v1 fixtures, generated in temporary
//! folders. Damaged variants are re-sealed so that each semantic rule is
//! checked independently from the digests.
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    fs,
    path::{Path, PathBuf},
    process::Command,
};

const SESSION: &str = "0123456789abcdef0123456789abcdef";
const ERRORS: [&str; 2] = [
    "gwwb-kit: Invalid world session",
    "gwwb-kit: Cannot open world session",
];
// Row indexes of the base fixture.
const F0: usize = 1;
const F500: usize = 2;
const F1000: usize = 3;
const BREAK1: usize = 4;
const SPAN2: usize = 5;
const F1500: usize = 6;
const BREAK2: usize = 7;

fn sha(data: &[u8]) -> String {
    format!("{:x}", Sha256::digest(data))
}

fn capabilities() -> Value {
    json!({
        "compass": {"radius": 5000.0, "status": "declared"},
        "events": "peek",
        "kinds": ["ally", "enemy", "gadget", "item", "minion", "neutral", "npc_minipet", "self", "spirit_pet"],
        "party_roles": true,
    })
}

fn profile(kind: &str) -> Value {
    let mut fields = json!({
        "name_ref": null, "primary": null, "secondary": null, "level": null, "weapon": null,
        "offhand": null, "chest": null, "legs": null, "head": null, "feet": null, "hands": null,
        "costume_body": null, "costume_head": null, "role": null,
    });
    if kind == "self" {
        fields["skillbar"] = json!([11, 12, null, null, null, null, null, null]);
        fields["attributes"] = json!([[1, 12, 12], [3, 8, null]]);
    }
    fields
}

fn state(kind: &str, x: f64) -> Value {
    let mut fields = json!({"x": x, "y": -2.5});
    for key in [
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
        "burning",
        "blindness",
        "cracked_armor",
        "dazed",
        "disease",
        "weakness",
        "plane",
        "owner",
        "allegiance",
        "casting_skill",
    ] {
        fields[key] = Value::Null;
    }
    fields["casting"] = json!(false);
    fields["hp"] = json!(0.75);
    if kind == "self" {
        fields["target"] = Value::Null;
        fields["recharge"] = json!([0, null, null, null, null, null, null, null]);
        fields["adrenaline"] = json!([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]);
    }
    fields
}

fn track(id: u64, kind: &str, x: f64) -> Value {
    json!({"id": id, "kind": kind, "model": 40 + id, "profile": profile(kind), "state": state(kind, x)})
}

fn event(t_ms: u64, code: u64, actor: Value, recipient: Value) -> Value {
    json!({"t_ms": t_ms, "code": code, "actor": actor, "recipient": recipient,
           "kind": "skill", "value": 57, "unit": null, "magnitude": null})
}

/// Two spans: three populations, a profile revision, a check, a departure,
/// a risk flag, an event, a dialogue, a quest and a span without instance clock.
fn rows() -> Vec<Value> {
    vec![
        json!({"row": "span", "t_ms": 0, "span": 1, "map_id": 7, "instance_ms": 1000,
               "interval_ms": 500, "capabilities": capabilities()}),
        json!({"row": "frame", "t_ms": 0, "span": 1, "instance_ms": 1000,
               "new": [track(1, "self", 0.0), track(2, "enemy", 10.0),
                       {"id": 3, "kind": "gadget", "model": null, "profile": {},
                        "state": {"x": 5.0, "y": 5.0, "z": null, "plane": 0}}],
               "events": [event(0, 1, json!(2), json!(1))]}),
        json!({"row": "frame", "t_ms": 500, "span": 1, "instance_ms": 1500,
               "changes": [{"id": 1, "state": {"x": 1.5, "target": 2}},
                           {"id": 2, "profile": {"level": 20}}],
               "left": [3],
               "events": [event(250, 1, json!(2), json!(1)), event(500, 6, json!(null), json!(2))],
               "interactions": [{"t_ms": 500, "instance": 1, "subject": 2, "interaction": 1,
                                 "gadget": false, "context": 5, "dialogue": null,
                                 "offered": [2, 3], "inferred": [4]}],
               "risks": {"possibly_full": true}}),
        json!({"row": "frame", "t_ms": 1000, "span": 1,
               "changes": [{"id": 2, "check": true}],
               "interactions": [{"t_ms": 600, "interaction": 1, "sent": 3, "offered_natively": true},
                                {"t_ms": 600, "interaction": 1, "response": 9, "for_choice": 3}],
               "quests": [{"t_ms": 1000, "quest": 4, "state": "active"}]}),
        json!({"row": "break", "t_ms": 1000, "span": 1, "reason": "map_change"}),
        json!({"row": "span", "t_ms": 1000, "span": 2, "map_id": null, "instance_ms": null,
               "interval_ms": 500, "capabilities": capabilities()}),
        json!({"row": "frame", "t_ms": 1500, "span": 2, "new": [track(4, "self", 3.0)]}),
        json!({"row": "break", "t_ms": 2000, "span": 2, "reason": "stop"}),
    ]
}

fn summary() -> Value {
    json!({"events": 3, "frames": 4, "tracks": 4, "spans": [
        {"end": "map_change", "end_ms": 1000, "map_id": 7, "span": 1, "start_ms": 0},
        {"end": "stop", "end_ms": 2000, "map_id": null, "span": 2, "start_ms": 1000},
    ]})
}

fn manifest(segments: &[String]) -> Value {
    json!({"duration_ms": 2000, "format": "gwwb-session", "producer": "gwwb-world/1",
           "segments": segments, "session": SESSION, "source": "synthetic",
           "status": "complete", "summary": summary(), "version": 1})
}

fn segment(index: usize, rows: &[Value]) -> Vec<u8> {
    serde_json::to_vec(
        &json!({"format": "gwwb-session", "index": index, "rows": rows,
                               "session": SESSION, "source": "synthetic", "version": 1}),
    )
    .unwrap()
}

fn sealed(mut record: Value) -> Vec<u8> {
    record.as_object_mut().unwrap().remove("seal");
    let seal = sha(&serde_json::to_vec(&record).unwrap());
    record["seal"] = json!(seal);
    serde_json::to_vec(&record).unwrap()
}

/// Write raw segments and a sealed manifest named by its digest.
fn publish_raw(dir: &Path, parts: &[Vec<u8>], edit: impl FnOnce(&mut Value)) -> PathBuf {
    let hashes: Vec<String> = parts
        .iter()
        .map(|raw| {
            let hash = sha(raw);
            fs::write(dir.join(format!("{hash}.gws")), raw).unwrap();
            hash
        })
        .collect();
    let mut record = manifest(&hashes);
    edit(&mut record);
    let data = sealed(record);
    let path = dir.join(format!("{}.json", sha(&data)));
    fs::write(&path, data).unwrap();
    path
}

fn publish(dir: &Path, parts: &[&[Value]], edit: impl FnOnce(&mut Value)) -> PathBuf {
    let raw: Vec<Vec<u8>> = parts
        .iter()
        .enumerate()
        .map(|(i, rows)| segment(i, rows))
        .collect();
    publish_raw(dir, &raw, edit)
}

fn read(path: &Path, allow_partial: bool) -> Option<Value> {
    let mut command = Command::new(env!("CARGO_BIN_EXE_gwwb-kit"));
    command.arg("session");
    if allow_partial {
        command.arg("--allow-partial");
    }
    let output = command.arg(path).output().unwrap();
    let stdout = String::from_utf8(output.stdout).unwrap();
    let stderr = String::from_utf8(output.stderr).unwrap();
    assert!(!stdout.contains(SESSION) && !stderr.contains(SESSION));
    if output.status.success() {
        assert!(stderr.is_empty());
        Some(serde_json::from_str(&stdout).unwrap())
    } else {
        assert!(stdout.is_empty());
        assert!(ERRORS.contains(&stderr.trim()), "{stderr}");
        None
    }
}

/// Validity of the base fixture after one edit of its rows.
fn accepted(edit: impl FnOnce(&mut Vec<Value>)) -> bool {
    accepted_with(edit, |_| {})
}

fn accepted_with(edit: impl FnOnce(&mut Vec<Value>), manifest: impl FnOnce(&mut Value)) -> bool {
    let tmp = tempfile::tempdir().unwrap();
    let mut rows = rows();
    edit(&mut rows);
    read(&publish(tmp.path(), &[&rows], manifest), true).is_some()
}

#[test]
fn valid_session_reports_counts_without_identifiers() {
    let tmp = tempfile::tempdir().unwrap();
    let path = publish(tmp.path(), &[&rows()], |_| {});
    let report = read(&path, false).expect("valid fixture");
    assert_eq!(
        report,
        json!({
            "duration_ms": 2000, "events": 3, "frames": 4, "open_span": false,
            "kinds": {"enemy": 1, "gadget": 1, "self": 2}, "segments": 1,
            "sha256": path.file_stem().unwrap().to_str().unwrap(),
            "spans": 2, "status": "complete", "tracks": 4,
        })
    );
    // The same verdict with partial sessions allowed.
    assert_eq!(read(&path, true), Some(report));
}

#[test]
fn segment_boundaries_may_fall_between_any_two_rows() {
    let rows = rows();
    for cut in 1..rows.len() {
        let tmp = tempfile::tempdir().unwrap();
        let (a, b) = rows.split_at(cut);
        assert!(read(&publish(tmp.path(), &[a, b], |_| {}), false).is_some());
        // Reordered segments, a repeated segment and an empty segment.
        assert!(read(&publish(tmp.path(), &[b, a], |_| {}), false).is_none());
        assert!(read(&publish(tmp.path(), &[a, a, b], |_| {}), false).is_none());
        assert!(read(&publish(tmp.path(), &[a, &[], b], |_| {}), false).is_none());
    }
    let tmp = tempfile::tempdir().unwrap();
    let parts: Vec<&[Value]> = rows.chunks(1).collect();
    let report = read(&publish(tmp.path(), &parts, |_| {}), false).unwrap();
    assert_eq!(report["segments"], json!(rows.len()));
}

#[test]
fn digests_seal_and_names_are_verified() {
    let tmp = tempfile::tempdir().unwrap();
    let dir = tmp.path();
    let path = publish(dir, &[&rows()], |_| {});
    let data = fs::read(&path).unwrap();
    let record: Value = serde_json::from_slice(&data).unwrap();
    let segment_path = dir.join(format!("{}.gws", record["segments"][0].as_str().unwrap()));
    let original = fs::read(&segment_path).unwrap();

    // A manifest under another name, or with an edit but the old seal.
    let renamed = dir.join("manifest.json");
    fs::write(&renamed, &data).unwrap();
    assert!(read(&renamed, true).is_none());
    let edited = String::from_utf8(data.clone())
        .unwrap()
        .replace("\"frames\":4", "\"frames\":5");
    let edited_path = dir.join(format!("{}.json", sha(edited.as_bytes())));
    fs::write(&edited_path, &edited).unwrap();
    assert!(read(&edited_path, true).is_none());
    // A tampered summary, correctly re-sealed.
    assert!(!accepted_with(
        |_| {},
        |m| m["summary"]["frames"] = json!(5)
    ));
    assert!(!accepted_with(
        |_| {},
        |m| m["summary"]["spans"][1]["end"] = json!("gap")
    ));
    assert!(!accepted_with(
        |_| {},
        |m| m["summary"]["events"] = json!(3.0)
    ));
    let mut unsealed: Value = serde_json::from_slice(&data).unwrap();
    unsealed["seal"] = json!("0".repeat(64));
    let unsealed = serde_json::to_vec(&unsealed).unwrap();
    let unsealed_path = dir.join(format!("{}.json", sha(&unsealed)));
    fs::write(&unsealed_path, unsealed).unwrap();
    assert!(read(&unsealed_path, true).is_none());
    // A damaged segment, then a missing one.
    let mut damaged = original.clone();
    damaged[10] ^= 1;
    fs::write(&segment_path, damaged).unwrap();
    assert!(read(&path, true).is_none());
    fs::remove_file(&segment_path).unwrap();
    assert!(read(&path, true).is_none());
    fs::write(&segment_path, original).unwrap();
    assert!(read(&path, true).is_some());
    // Segment names must be lower-case hex digests.
    assert!(!accepted_with(
        |_| {},
        |m| m["segments"][0] = json!(m["segments"][0].as_str().unwrap().to_uppercase())
    ));
}

#[test]
fn manifest_fields_are_closed_and_typed() {
    for edit in [
        (|m: &mut Value| m["version"] = json!(2)) as fn(&mut Value),
        |m| m["version"] = json!(1.0),
        |m| m["format"] = json!("gwwb-visit"),
        |m| m["producer"] = json!("gwwb-world/2"),
        |m| m["source"] = json!("live"),
        |m| m["session"] = json!("ABCDEF0123456789ABCDEF0123456789"),
        |m| m["status"] = json!("saved"),
        |m| m["duration_ms"] = json!(1999),
        |m| m["duration_ms"] = json!(2000.0),
        |m| m["comment"] = json!(null),
        |m| m["summary"]["note"] = json!(null),
        |m| m["segments"] = json!([]),
    ] {
        assert!(!accepted_with(|_| {}, edit));
    }
}

#[test]
fn canonical_bytes_follow_python_json() {
    let mut rows = rows();
    rows[F500]["changes"][0]["state"]["x"] = json!(12345.25);
    let base = String::from_utf8(segment(0, &rows)).unwrap();
    assert_eq!(base.matches("12345.25").count(), 1);
    for (spelling, valid) in [
        ("12345.25", true),
        ("1e+16", true),
        ("1.5e-07", true),
        ("-0.0", true),
        ("1e16", false),
        ("1E+16", false),
        ("10000000000000000.0", false),
        ("12345.250", false),
        ("1.234525e+04", false),
        ("-0", false),
        ("12345.25 ", false),
    ] {
        let tmp = tempfile::tempdir().unwrap();
        let raw = base.replace("12345.25", spelling).into_bytes();
        let path = publish_raw(tmp.path(), &[raw], |_| {});
        assert_eq!(read(&path, false).is_some(), valid, "{spelling}");
    }
    for (old, new) in [
        (r#""span":1,"t_ms":0"#, r#""t_ms":0,"span":1"#),
        (r#""row":"span""#, r#""row":"span","row":"span""#),
        (r#""row":"span""#, "\"row\":\"\\u0073pan\""),
        (
            r#""version":1}"#,
            r#""version":1}
"#,
        ),
    ] {
        let tmp = tempfile::tempdir().unwrap();
        assert!(base.contains(old));
        let raw = base.replacen(old, new, 1).into_bytes();
        let path = publish_raw(tmp.path(), &[raw], |_| {});
        assert!(read(&path, false).is_none(), "{new}");
    }
}

#[test]
fn only_canonical_minimal_deltas_are_accepted() {
    // Integers, floats and signed zeros are distinct observations.
    assert!(accepted(|r| r[F500]["changes"][0]["state"]["x"] = json!(0)));
    assert!(accepted(
        |r| r[F500]["changes"][0]["state"]["x"] = json!(-0.0)
    ));
    let rejected: [fn(&mut Vec<Value>); 15] = [
        // A change equal to the previous value.
        |r| r[F500]["changes"][0]["state"]["y"] = json!(-2.5),
        |r| r[F500]["changes"][0]["state"]["x"] = json!(0.0),
        |r| r[F1000]["changes"][0] = json!({"id": 2, "profile": {"level": 20}}),
        |r| r[F1000]["changes"][0] = json!({"id": 2, "profile": {"level": 20}, "check": true}),
        // Python list equality: [0.0, ...] and [0, ...] are the same value.
        |r| {
            r[F1000]["changes"][0] =
                json!({"id": 1, "state": {"adrenaline": [0, 0, 0, 0, 0, 0, 0, 0]}})
        },
        // Empty or meaningless changes.
        |r| r[F1000]["changes"][0] = json!({"id": 2}),
        |r| r[F1000]["changes"][0] = json!({"id": 2, "state": {}}),
        |r| r[F1000]["changes"][0] = json!({"id": 2, "profile": {}}),
        |r| r[F1000]["changes"][0] = json!({"id": 2, "check": false}),
        // Only changed risk flags, no explicit empty lists or unknown clocks.
        |r| r[F1000]["risks"] = json!({"possibly_full": true}),
        |r| r[F1000]["risks"] = json!({"unsupported": false}),
        |r| r[F1000]["left"] = json!([]),
        |r| r[F1000]["instance_ms"] = json!(null),
        // Sorted changes, sorted departures.
        |r| {
            let changes = r[F500]["changes"].as_array_mut().unwrap();
            changes.reverse();
        },
        |r| r[F0]["new"].as_array_mut().unwrap().swap(0, 1),
    ];
    for (i, edit) in rejected.into_iter().enumerate() {
        assert!(!accepted(edit), "case {i}");
    }
}

#[test]
fn field_sets_are_closed_per_kind() {
    let rejected: [fn(&mut Vec<Value>); 16] = [
        |r| r[F500]["chat"] = json!(null),
        |r| r[F0]["new"][0]["state"]["name"] = json!(null),
        |r| r[F0]["new"][0]["profile"]["name"] = json!(null),
        |r| {
            r[F0]["new"][1]["state"]["target"] = json!(null);
        },
        |r| {
            r[F0]["new"][2]["state"]["hp"] = json!(null);
        },
        |r| {
            r[F0]["new"][0]["state"]
                .as_object_mut()
                .unwrap()
                .remove("z");
        },
        |r| r[F0]["new"][2]["profile"] = json!({"level": null}),
        |r| r[F500]["changes"][0]["model"] = json!(41),
        |r| r[F500]["changes"][1]["profile"]["skillbar"] = json!(null),
        |r| r[F500]["events"][0]["note"] = json!(null),
        |r| r[0]["note"] = json!(null),
        |r| r[0]["capabilities"]["kinds"] = json!(["self", "enemy"]),
        |r| r[0]["capabilities"]["compass"]["radius"] = json!(5000),
        |r| r[0]["capabilities"]["events"] = json!("listener"),
        |r| r[BREAK1]["reason"] = json!("death"),
        |r| r[F0]["new"][0]["kind"] = json!("player"),
    ];
    for (i, edit) in rejected.into_iter().enumerate() {
        assert!(!accepted(edit), "case {i}");
    }
}

#[test]
fn value_types_are_checked() {
    assert!(accepted(
        |r| r[F0]["new"][0]["state"]["burning"] = json!(true)
    ));
    let rejected: [fn(&mut Vec<Value>); 14] = [
        |r| r[F0]["new"][0]["state"]["x"] = json!(null),
        |r| r[F0]["new"][0]["state"]["hp"] = json!(true),
        |r| r[F0]["new"][0]["state"]["hp"] = json!(9223372036854775808_u64),
        |r| r[F0]["new"][0]["state"]["burning"] = json!(false),
        |r| r[F0]["new"][0]["state"]["moving"] = json!(0),
        |r| r[F0]["new"][0]["state"]["plane"] = json!(-1),
        |r| r[F0]["new"][0]["state"]["allegiance"] = json!(0),
        |r| r[F0]["new"][0]["state"]["recharge"] = json!([0, 0]),
        |r| r[F0]["new"][0]["state"]["adrenaline"][0] = json!(true),
        |r| r[F0]["new"][0]["profile"]["level"] = json!(20.0),
        |r| r[F0]["new"][0]["profile"]["role"] = json!("player"),
        |r| r[F0]["new"][0]["profile"]["attributes"] = json!([[3, 8, null], [1, 12, 12]]),
        |r| r[F0]["new"][0]["model"] = json!(0),
        |r| r[0]["interval_ms"] = json!(60_001),
    ];
    for (i, edit) in rejected.into_iter().enumerate() {
        assert!(!accepted(edit), "case {i}");
    }
}

#[test]
fn identifiers_are_unique_in_the_session() {
    let rejected: [fn(&mut Vec<Value>); 10] = [
        // Reuse across a break, even of a track that has ended.
        |r| r[F1500]["new"][0]["id"] = json!(1),
        |r| r[F1500]["new"][0]["id"] = json!(3),
        |r| r[F0]["new"][2]["id"] = json!(2),
        |r| r[F0]["new"][0]["id"] = json!(0),
        |r| r[F500]["changes"][0]["id"] = json!(3),
        |r| r[F500]["changes"][0]["id"] = json!(1.0),
        |r| r[F1000]["left"] = json!([3]),
        |r| r[F500]["left"] = json!([3.0]),
        |r| r[F500]["changes"][1] = json!({"id": 3, "state": {"x": 1.0}}),
        // At most one active self.
        |r| r[F0]["new"][1] = track(2, "self", 10.0),
    ];
    for (i, edit) in rejected.into_iter().enumerate() {
        assert!(!accepted(edit), "case {i}");
    }
}

#[test]
fn owner_and_target_must_be_visible_in_the_same_frame() {
    assert!(accepted(|r| r[F0]["new"][1]["state"]["owner"] = json!(1)));
    let rejected: [fn(&mut Vec<Value>); 6] = [
        |r| r[F0]["new"][1]["state"]["owner"] = json!(99),
        |r| r[F0]["new"][1]["state"]["owner"] = json!(2),
        |r| r[F0]["new"][0]["state"]["target"] = json!(1),
        // A leaving track is not visible in its last frame.
        |r| r[F500]["changes"][0]["state"]["target"] = json!(3),
        |r| r[F0]["new"][1]["state"]["casting_skill"] = json!(57),
        |r| {
            r[F0]["new"][1]["state"]["casting"] = json!(null);
            r[F0]["new"][1]["state"]["casting_skill"] = json!(57);
        },
    ];
    for (i, edit) in rejected.into_iter().enumerate() {
        assert!(!accepted(edit), "case {i}");
    }
    assert!(accepted(|r| {
        r[F0]["new"][1]["state"]["casting"] = json!(true);
        r[F0]["new"][1]["state"]["casting_skill"] = json!(57);
    }));
}

#[test]
fn events_lie_in_their_frame_window() {
    // A track leaving in this frame may still act.
    assert!(accepted(|r| r[F500]["events"][0]["actor"] = json!(3)));
    // Equal-time events are kept in source order.
    assert!(accepted(|r| r[F500]["events"][0]["t_ms"] = json!(500)));
    let rejected: [fn(&mut Vec<Value>); 13] = [
        |r| r[F500]["events"][0]["t_ms"] = json!(0),
        |r| r[F500]["events"][1]["t_ms"] = json!(501),
        |r| r[F500]["events"].as_array_mut().unwrap().reverse(),
        |r| r[F1500]["events"] = json!([event(999, 1, json!(4), json!(null))]),
        |r| r[F500]["events"][0]["actor"] = json!(99),
        |r| r[F500]["events"][0]["code"] = json!(9),
        |r| r[F500]["events"][1]["actor"] = json!(1),
        |r| r[F500]["events"][0] = event(250, 3, json!(2), json!(1)),
        |r| r[F500]["events"][0] = event(250, 1, json!(null), json!(null)),
        |r| r[F500]["events"][0]["kind"] = json!(null),
        |r| r[F500]["events"][0]["unit"] = json!("seconds"),
        |r| r[F500]["events"][0]["magnitude"] = json!(1.0),
        |r| r[F500]["events"][0]["value"] = json!(0),
    ];
    for (i, edit) in rejected.into_iter().enumerate() {
        assert!(!accepted_with(edit, |_| {}), "case {i}");
    }
    // Typed impacts.
    let impact = |code: u64, magnitude: f64| {
        move |r: &mut Vec<Value>| {
            r[F500]["events"][0] = json!({"t_ms": 250, "code": code, "actor": 1, "recipient": 2,
                "kind": null, "value": null, "unit": if code == 32 { "signed" } else { "fraction" },
                "magnitude": magnitude});
        }
    };
    assert!(accepted(impact(30, -0.05)));
    assert!(accepted(impact(32, -3.0)));
    assert!(!accepted(impact(32, 3.0)));
    assert!(!accepted(impact(33, 0.0)));
}

#[test]
fn interactions_and_quests_follow_their_transitions() {
    let rejected: [fn(&mut Vec<Value>); 8] = [
        |r| {
            r[F1000]["interactions"].as_array_mut().unwrap().remove(0);
        },
        |r| r[F1000]["interactions"][0]["offered_natively"] = json!(false),
        |r| r[F1000]["interactions"][1]["for_choice"] = json!(2),
        |r| r[F500]["interactions"][0]["subject"] = json!(99),
        |r| r[F500]["interactions"][0]["offered"] = json!([3, 2]),
        |r| r[F500]["interactions"][0]["inferred"] = json!([3]),
        |r| r[F1000]["quests"][0]["state"] = json!("absent"),
        |r| {
            r[F1500]["quests"] = json!([{"t_ms": 1500, "quest": 4, "state": "active"},
                                        {"t_ms": 1500, "quest": 4, "state": "active"}])
        },
    ];
    for (i, edit) in rejected.into_iter().enumerate() {
        assert!(!accepted(edit), "case {i}");
    }
    // Quest and dialogue state end with the span. Interaction ids do not.
    assert!(accepted(
        |r| r[F1500]["quests"] = json!([{"t_ms": 1500, "quest": 4, "state": "active"}])
    ));
    assert!(!accepted(|r| r[F1500]["interactions"] = json!([
        {"t_ms": 1500, "interaction": 1, "sent": 3, "offered_natively": true}
    ])));
    assert!(!accepted(|r| r[F1500]["interactions"] = json!([
        {"t_ms": 1500, "instance": 1, "subject": 4, "interaction": 1, "gadget": false,
         "context": null, "dialogue": null, "offered": [], "inferred": []}
    ])));
}

#[test]
fn spans_clocks_and_rows_are_ordered() {
    let rejected: [fn(&mut Vec<Value>); 11] = [
        |r| r[F1000]["t_ms"] = json!(500),
        |r| r[SPAN2]["t_ms"] = json!(999),
        |r| r[SPAN2]["span"] = json!(3),
        |r| r[SPAN2]["span"] = json!(2.0),
        |r| r[F1500]["span"] = json!(1),
        |r| r[F500]["instance_ms"] = json!(999),
        |r| {
            r.remove(BREAK1);
        },
        |r| {
            r.insert(0, json!({"row": "frame", "t_ms": 0, "span": 0}));
        },
        |r| {
            r.insert(
                SPAN2,
                json!({"row": "break", "t_ms": 1000, "span": 1, "reason": "stop"}),
            );
        },
        |r| r[BREAK2]["t_ms"] = json!(1499),
        |r| r[F0]["row"] = json!("sample"),
    ];
    for (i, edit) in rejected.into_iter().enumerate() {
        assert!(!accepted(edit), "case {i}");
    }
    // A span without an instance clock may still read one later.
    assert!(accepted_with(
        |r| r[F1500]["instance_ms"] = json!(5),
        |_| {}
    ));
    // Duration equals the last row and at least one frame exists.
    assert!(!accepted_with(|_| {}, |m| m["duration_ms"] = json!(1500)));
    let tmp = tempfile::tempdir().unwrap();
    let rows = rows();
    let empty = [rows[0].clone(), rows[BREAK1].clone()];
    let path = publish(tmp.path(), &[&empty], |m| {
        m["duration_ms"] = json!(1000);
        m["summary"] = json!({"events": 0, "frames": 0, "tracks": 0, "spans": [
            {"end": "map_change", "end_ms": 1000, "map_id": 7, "span": 1, "start_ms": 0}]});
    });
    assert!(read(&path, true).is_none());
}

#[test]
fn partial_sessions_are_accepted_only_as_partial() {
    let tmp = tempfile::tempdir().unwrap();
    let mut rows = rows();
    rows.pop();
    let open = |m: &mut Value, status: &str| {
        m["status"] = json!(status);
        m["duration_ms"] = json!(1500);
        m["summary"]["spans"][1]["end"] = json!(null);
        m["summary"]["spans"][1]["end_ms"] = json!(null);
    };
    let complete = publish(tmp.path(), &[&rows], |m| open(m, "complete"));
    assert!(read(&complete, false).is_none());
    assert!(read(&complete, true).is_none());
    let partial = publish(tmp.path(), &[&rows], |m| open(m, "partial"));
    assert!(read(&partial, false).is_none());
    let report = read(&partial, true).unwrap();
    assert_eq!(
        (&report["status"], &report["open_span"], &report["frames"]),
        (&json!("partial"), &json!(true), &json!(4))
    );
    // A closed partial session is still partial.
    let closed = publish(tmp.path(), &[&self::rows()], |m| {
        m["status"] = json!("partial")
    });
    assert!(read(&closed, false).is_none());
    assert_eq!(read(&closed, true).unwrap()["status"], json!("partial"));
}

#[test]
fn refuses_missing_paths_and_ambiguous_arguments() {
    let kit = || Command::new(env!("CARGO_BIN_EXE_gwwb-kit"));
    for args in [
        vec!["session"],
        vec!["session", "--allow-partial"],
        vec!["session", "a.json", "b.json"],
        vec!["session", "--partial", "a.json"],
    ] {
        assert!(!kit().args(&args).output().unwrap().status.success());
    }
    let tmp = tempfile::tempdir().unwrap();
    let missing = tmp.path().join(format!("{}.json", "0".repeat(64)));
    assert!(read(&missing, true).is_none());
    assert!(read(tmp.path(), true).is_none());
}
