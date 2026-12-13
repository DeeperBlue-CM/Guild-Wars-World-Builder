//! Offline reader for the synthetic script experiment, independent of any renderer.
use serde::{Deserialize, Deserializer};
use serde_json::Number;
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeSet,
    fmt::{Display, Write},
    io::Read,
    num::NonZeroU64,
};

const FIXTURE: &str = "SYN-PY4GW-01-v1";
// Independent of the untrusted checksum in the footer. A new scenario needs a new ID.
const FIXTURE_SHA256: &str = "1ccc202e121fe361f9ccb20d6f7b96a582c73b259956725bdde3a1d9a7602c23";

fn simulation_number(name: &str) -> Option<NonZeroU64> {
    let suffix = name.strip_prefix("SYN-LOCAL-")?;
    let number: NonZeroU64 = suffix.parse().ok()?;
    (number.to_string() == suffix).then_some(number)
}

fn valid_coordinate(n: &Number) -> bool {
    const LIMIT: u64 = 1 << 53;
    if let Some(i) = n.as_u64() {
        i <= LIMIT
    } else if let Some(i) = n.as_i64() {
        i.unsigned_abs() <= LIMIT
    } else {
        n.as_f64().is_some_and(|v| v.abs() <= LIMIT as f64)
    }
}

// Explicit null is meaningful. A missing key is a format error.
fn nullable<'de, D, T>(deserializer: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    Option::deserialize(deserializer)
}

#[derive(Deserialize)]
#[serde(tag = "kind", rename_all = "lowercase", deny_unknown_fields)]
enum Record {
    Begin {
        version: u32,
        fixture: String,
        source: String,
        coordinate_system: String,
        unit: String,
    },
    Observation {
        seq: u64,
        t_ms: u64,
        instance: NonZeroU64,
        native_id: NonZeroU64,
        generation: NonZeroU64,
        x: Number,
        y: Number,
        #[serde(deserialize_with = "nullable")]
        z: Option<Number>,
        #[serde(deserialize_with = "nullable")]
        plane: Option<u64>,
        #[serde(deserialize_with = "nullable")]
        dialogue_ref: Option<u64>,
    },
    Gap {
        seq: u64,
        t_ms: u64,
        until_ms: u64,
    },
    End {
        records: u64,
        sha256: String,
    },
}

fn show(value: Option<impl Display>) -> String {
    value.map_or_else(|| "unknown".into(), |v| v.to_string())
}

pub fn read(input: impl Read) -> Result<String, String> {
    // This prototype accepts small fixtures only. Bound untrusted input before parsing.
    const MAX_BYTES: u64 = 1024 * 1024;
    let mut bytes = Vec::new();
    input
        .take(MAX_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "Read error")?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err("File exceeds the 1 MiB synthetic fixture limit".into());
    }
    if !bytes.ends_with(b"\n") {
        return Err("Incomplete session: missing final LF".into());
    }

    let mut digest = Sha256::new();
    let mut tracks = BTreeSet::new();
    let mut earliest = 0;
    let mut reference = false;
    let mut gaps = 0;
    let mut report = String::new();
    let mut lines = bytes
        .split_inclusive(|&byte| byte == b'\n')
        .enumerate()
        .peekable();
    while let Some((index, line)) = lines.next() {
        let invalid = |reason: &str| format!("Line {}: {reason}", index + 1);
        // Never echo a parser message, an unknown field name or any source text.
        let record: Record = serde_json::from_slice(line).map_err(|_| invalid("invalid record"))?;
        match record {
            Record::Begin {
                version: 1,
                fixture,
                source,
                coordinate_system,
                unit,
            } if index == 0
                && source == "synthetic"
                && coordinate_system == "synthetic_xy"
                && unit == "fixture_unit" =>
            {
                if fixture == FIXTURE {
                    reference = true;
                    write!(report, "{FIXTURE} | reference").unwrap();
                } else if let Some(number) = simulation_number(&fixture) {
                    write!(report, "SYN-LOCAL-{number} | simulation").unwrap();
                } else {
                    return Err(invalid("unknown synthetic fixture"));
                }
                writeln!(report, " | synthetic_xy (fixture_unit)").unwrap();
            }
            Record::Begin { .. } => return Err(invalid("unexpected header or unsupported format")),
            _ if index == 0 => return Err(invalid("missing header")),
            Record::Observation {
                seq,
                t_ms,
                instance,
                native_id,
                generation,
                x,
                y,
                z,
                plane,
                dialogue_ref,
            } => {
                if seq != index as u64 || t_ms < earliest {
                    return Err(invalid("sequence or time discontinuity"));
                }
                if !valid_coordinate(&x)
                    || !valid_coordinate(&y)
                    || z.as_ref().is_some_and(|v| !valid_coordinate(v))
                {
                    return Err(invalid("coordinate out of range"));
                }
                earliest = t_ms;
                tracks.insert((instance, native_id, generation));
                writeln!(
                    report,
                    "#{seq} {t_ms}ms observation track={instance}/{native_id}/{generation} x={x} y={y} z={} plane={} dialogue={}",
                    show(z), show(plane), show(dialogue_ref)
                ).unwrap();
            }
            Record::Gap {
                seq,
                t_ms,
                until_ms,
            } => {
                if seq != index as u64 || t_ms < earliest || until_ms <= t_ms {
                    return Err(invalid("invalid gap or sequence"));
                }
                earliest = until_ms;
                gaps += 1;
                writeln!(report, "#{seq} gap [{t_ms}, {until_ms})ms").unwrap();
            }
            Record::End { records, sha256 } => {
                if records == 0 || records != index as u64 - 1 || lines.peek().is_some() {
                    return Err(invalid("empty session, invalid count or trailing data"));
                }
                let actual = format!("{:x}", digest.finalize());
                if sha256 != actual {
                    return Err(invalid("SHA-256 mismatch"));
                }
                if reference && actual != FIXTURE_SHA256 {
                    return Err(invalid("synthetic fixture mismatch"));
                }
                writeln!(
                    report,
                    "{records} events | {} tracks | {gaps} gaps | payload SHA-256 {actual}",
                    tracks.len()
                )
                .unwrap();
                return Ok(report);
            }
        }
        digest.update(line);
    }
    Err("Incomplete session: missing end record".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    const HEADER: &str = r#"{"coordinate_system":"synthetic_xy","fixture":"SYN-PY4GW-01-v1","kind":"begin","source":"synthetic","unit":"fixture_unit","version":1}"#;
    const OBS: &str = r#"{"dialogue_ref":7,"generation":1,"instance":1,"kind":"observation","native_id":42,"plane":0,"seq":1,"t_ms":0,"x":12.25,"y":-8.5,"z":0}"#;
    const GAP: &str = r#"{"kind":"gap","seq":2,"t_ms":100,"until_ms":300}"#;
    const SECOND: &str = r#"{"dialogue_ref":null,"generation":1,"instance":2,"kind":"observation","native_id":42,"plane":null,"seq":3,"t_ms":300,"x":-3.75,"y":8,"z":null}"#;

    fn session(events: &[&str]) -> String {
        let payload = format!("{HEADER}\n{}\n", events.join("\n"));
        let digest = Sha256::digest(payload.as_bytes());
        let count = events.len();
        format!("{payload}{{\"kind\":\"end\",\"records\":{count},\"sha256\":\"{digest:x}\"}}\n")
    }

    #[test]
    fn simulation_ids_are_strict_and_do_not_leak_input() {
        for id in [
            "SYN-LOCAL-0",
            "SYN-LOCAL-+1",
            "SYN-LOCAL-03",
            "FAKE_SECRET",
            "SYN-LOCAL-18446744073709551616",
        ] {
            let data = session(&[OBS]).replace(FIXTURE, id);
            assert_eq!(
                read(data.as_bytes()).unwrap_err(),
                "Line 1: unknown synthetic fixture"
            );
        }
    }

    #[test]
    fn every_truncation_is_rejected() {
        let data = session(&[OBS, GAP, SECOND]);
        assert!(read(data.as_bytes()).is_ok());
        for end in 0..data.len() {
            assert!(read(&data.as_bytes()[..end]).is_err(), "cut at {end}");
        }
    }

    #[test]
    fn rejects_damaged_or_ambiguous_envelopes() {
        let data = session(&[OBS, GAP, SECOND]);
        for (invalid, reason) in [
            (data.replace("12.25", "12.5"), "SHA-256"),
            (data.replace("version\":1", "version\":2"), "header"),
            (data.replace("synthetic_xy", "FAKE_SECRET"), "header"),
            (data.replace("records\":3", "records\":4"), "count"),
            (data.replace("\"plane\":null,", ""), "invalid record"),
            (data.replace("\"z\":0", "\"z\":0,\"z\":1"), "invalid record"),
            (
                data.replace("\"z\":0", "\"z\":0,\"FAKE_SECRET\":true"),
                "invalid record",
            ),
            (format!("{data}{data}"), "trailing"),
        ] {
            let err = read(invalid.as_bytes()).unwrap_err();
            assert!(err.contains(reason), "{err}");
            assert!(!err.contains("FAKE_SECRET"));
        }
    }

    #[test]
    fn chronology_checked_even_with_matching_digest() {
        for gap in [
            GAP.replace("300", "100"),
            GAP.replace("300", "301"),
            GAP.replace("seq\":2", "seq\":1"),
        ] {
            let data = session(&[OBS, &gap, SECOND]);
            let err = read(data.as_bytes()).unwrap_err();
            assert!(err.contains("gap") || err.contains("discontinuity"));
        }
    }

    #[test]
    fn rejects_out_of_range_integers_before_display() {
        for x in ["9007199254740993", "-9007199254740993"] {
            let data = session(&[&OBS.replace("12.25", x), GAP, SECOND]);
            assert!(read(data.as_bytes()).unwrap_err().contains("coordinate"));
        }
    }

    #[test]
    fn recomputed_digest_cannot_redefine_the_fixture() {
        for data in [
            session(&[&GAP.replace("seq\":2", "seq\":1")]),
            session(&[OBS, GAP, &SECOND.replace("instance\":2", "instance\":1")]),
            session(&[OBS, GAP, &SECOND.replace("\"z\":null", "\"z\":0")]),
        ] {
            assert!(
                read(data.as_bytes())
                    .unwrap_err()
                    .contains("fixture mismatch")
            );
        }
    }
}
