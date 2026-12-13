//! Validate v1/v2 visits and complete v3/v4 manifests one segment at a time.
//! The Python writer owns sample encoding. No digest authenticates the origin.
mod deltas;

use serde::{
    Deserialize, Deserializer, Serialize,
    de::{MapAccess, Visitor, value::MapAccessDeserializer},
};
use sha2::{Digest, Sha256};
use std::{
    collections::HashSet, fmt, fs, io::Read, marker::PhantomData, num::NonZeroU64, path::Path,
};

const MAX_BYTES: u64 = 16 * 1024 * 1024;
const INVALID: &str = "Invalid visit";

// Derived struct deserializers also accept positional arrays. Every record in
// the visit must be a named object, with duplicate and unknown keys rejected.
struct Object<T>(T);

impl<'de, T: Deserialize<'de>> Deserialize<'de> for Object<T> {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct MapOnly<T>(PhantomData<T>);
        impl<'de, T: Deserialize<'de>> Visitor<'de> for MapOnly<T> {
            type Value = Object<T>;

            fn expecting(&self, formatter: &mut fmt::Formatter) -> fmt::Result {
                formatter.write_str("a JSON object")
            }

            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<Self::Value, A::Error> {
                T::deserialize(MapAccessDeserializer::new(map)).map(Object)
            }
        }
        deserializer.deserialize_map(MapOnly(PhantomData))
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Visit {
    version: u8,
    source: String,
    map_id: u32,
    category: String,
    context: u32,
    slot: u32,
    duration_ms: u64,
    samples: Vec<Object<Sample>>,
}

// Manifest values are all ASCII labels, lower-case hex or unsigned integers.
// The field order corresponds to Python sort_keys=True.
#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    category: String,
    context: u32,
    duration_ms: u64,
    map_id: u32,
    #[serde(skip_serializing_if = "String::is_empty")]
    seal: String,
    segments: Vec<String>,
    session: String,
    slot: u32,
    source: String,
    status: String,
    version: u8,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Segment<T> {
    category: String,
    context: u32,
    index: usize,
    map_id: u32,
    samples: Vec<Object<T>>,
    session: String,
    slot: u32,
    source: String,
    version: u8,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Sample {
    t_ms: u64,
    observations: Vec<Object<Observation>>,
    #[serde(default, deserialize_with = "present")]
    quests: Option<Option<Vec<Object<Quest>>>>,
    #[serde(default, deserialize_with = "present")]
    dialogue: Option<Option<Object<Dialogue>>>,
}

// Missing fields distinguish legacy samples from explicit v2 unknowns.
fn present<'de, T: Deserialize<'de>, D: Deserializer<'de>>(d: D) -> Result<Option<T>, D::Error> {
    T::deserialize(d).map(Some)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Quest {
    id: NonZeroU64,
    state: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Choice {
    id: NonZeroU64,
    #[serde(deserialize_with = "Option::deserialize")]
    text: Option<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Dialogue {
    id: NonZeroU64,
    #[serde(deserialize_with = "Option::deserialize")]
    text: Option<String>,
    choices: Vec<Object<Choice>>,
    #[serde(deserialize_with = "Option::deserialize")]
    selected: Option<NonZeroU64>,
}

impl Sample {
    fn valid_context(&self, version: u8, source: &str, category: &str) -> bool {
        let enriched = version >= 2;
        if self.quests.is_some() != enriched || self.dialogue.is_some() != enriched {
            return false;
        }
        let mut ids = HashSet::new();
        if let Some(Some(quests)) = &self.quests {
            for Object(q) in quests {
                if !ids.insert(q.id)
                    || !matches!(
                        q.state.as_str(),
                        "active" | "completed" | "absent" | "unknown"
                    )
                {
                    return false;
                }
            }
        }
        let Some(Some(Object(node))) = &self.dialogue else {
            return true;
        };
        let allowed = |text: &Option<String>| {
            text.as_ref().is_none_or(|s| {
                source == "synthetic"
                    && !s.trim().is_empty()
                    && s.chars().count() <= 4096
                    && !s.chars().any(char::is_control)
            })
        };
        ids.clear();
        category == "dialogue"
            && allowed(&node.text)
            && !self.observations.is_empty()
            && self
                .observations
                .iter()
                .any(|Object(obs)| obs.dialogue_ref == Some(node.id))
            && node
                .choices
                .iter()
                .all(|Object(c)| ids.insert(c.id) && allowed(&c.text))
            && node.selected.is_none_or(|id| ids.contains(&id))
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Observation {
    local_id: NonZeroU64,
    // Unknowns require explicit null. No identifier is printed in the summary.
    #[serde(rename = "model_id", deserialize_with = "Option::deserialize")]
    _model_id: Option<NonZeroU64>,
    x: f64,
    y: f64,
    #[serde(deserialize_with = "Option::deserialize")]
    z: Option<f64>,
    #[serde(rename = "plane", deserialize_with = "Option::deserialize")]
    _plane: Option<u64>,
    #[serde(deserialize_with = "Option::deserialize")]
    dialogue_ref: Option<NonZeroU64>,
}

fn bounded(input: impl Read) -> Result<Vec<u8>, String> {
    let mut bytes = Vec::new();
    input
        .take(MAX_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| "Cannot read visit")?;
    if bytes.len() as u64 > MAX_BYTES {
        return Err("Visit exceeds 16 MiB".into());
    }
    Ok(bytes)
}

fn check_entry(path: &Path, directory: bool) -> Result<(), String> {
    // The local/shared folder must be under trusted control. Reject link and
    // device entries before opening. Never use a path supplied by a manifest.
    let meta = fs::symlink_metadata(path).map_err(|_| "Cannot open visit")?;
    let expected_kind = if directory {
        meta.is_dir()
    } else {
        meta.is_file()
    };
    if !expected_kind {
        return Err(INVALID.into());
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
        if meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return Err(INVALID.into());
        }
    }
    Ok(())
}

fn open_regular(path: &Path) -> Result<fs::File, String> {
    check_entry(path, false)?;
    fs::File::open(path).map_err(|_| "Cannot open visit".into())
}

fn valid_key(version: u8, source: &str, category: &str, key: [u32; 3]) -> bool {
    matches!(source, "synthetic" | "py4gw-reforged")
        && (matches!(category, "npc" | "gadget" | "dialogue")
            || (version >= 2 && category == "enemy"))
        && key
            .iter()
            .all(|&value| (1..=2_147_483_647).contains(&value))
}

#[derive(Default)]
struct Totals {
    previous: u64,
    samples: u64,
    observations: u64,
    unknown_z: u64,
}

impl Totals {
    fn absorb(
        &mut self,
        samples: &[Object<Sample>],
        version: u8,
        source: &str,
        category: &str,
        duration_ms: u64,
    ) -> Result<(), String> {
        if samples.is_empty() {
            return Err(INVALID.into());
        }
        let mut seen = HashSet::new();
        for Object(sample) in samples {
            if sample.t_ms < self.previous
                || sample.t_ms > duration_ms
                || !sample.valid_context(version, source, category)
            {
                return Err(INVALID.into());
            }
            self.previous = sample.t_ms;
            self.samples += 1;
            seen.clear();
            for Object(obs) in &sample.observations {
                if !seen.insert(obs.local_id)
                    || !obs.x.is_finite()
                    || !obs.y.is_finite()
                    || obs.z.is_some_and(|z| !z.is_finite())
                    || obs.dialogue_ref.is_some() != (category == "dialogue")
                {
                    return Err(INVALID.into());
                }
                self.observations += 1;
                self.unknown_z += u64::from(obs.z.is_none());
            }
        }
        Ok(())
    }

    fn summary(&self, bytes: &[u8]) -> Result<String, String> {
        if self.observations == 0 {
            return Err(INVALID.into());
        }
        Ok(format!(
            "{} samples | {} observations | {} unknown z | file SHA-256 {:x}\n",
            self.samples,
            self.observations,
            self.unknown_z,
            Sha256::digest(bytes)
        ))
    }
}

fn lower_hex(value: &str, len: usize) -> bool {
    value.len() == len
        && value
            .bytes()
            .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

// Serde has already verified the full JSON grammar and the closed schema.
// Check the writer's compact, sorted layout without converting coordinates
// back to strings (Python and Rust may print the same f64 differently).
fn compact_and_sorted(raw: &[u8], version: u8) -> bool {
    if !raw.is_ascii() {
        return false;
    }
    let mut keys: Vec<&[u8]> = Vec::new();
    let mut i = 0;
    while i < raw.len() {
        match raw[i] {
            b'{' => keys.push(&[]),
            b'}' => {
                keys.pop();
            }
            b'"' => {
                i += 1;
                let start = i;
                while i < raw.len() && raw[i] != b'"' {
                    if raw[i] == b'\\' {
                        match raw.get(i + 1) {
                            Some(b'"' | b'\\') => i += 1,
                            Some(b'u') => {
                                let Some(hex) = raw.get(i + 2..i + 6) else {
                                    return false;
                                };
                                if hex < b"0080" || hex.iter().any(u8::is_ascii_uppercase) {
                                    return false;
                                }
                                i += 5;
                            }
                            _ => return false,
                        }
                    }
                    i += 1;
                }
                if raw.get(i + 1) == Some(&b':') {
                    let Some(last) = keys.last_mut() else {
                        return false;
                    };
                    let key = &raw[start..i];
                    if key <= *last {
                        return false;
                    }
                    *last = key;
                }
            }
            b'-' | b'0'..=b'9' if version == 4 => {
                // serde_json can otherwise coerce an overflowing integer to a
                // float, which is a different observation in a v4 delta.
                let start = i;
                while matches!(
                    raw.get(i),
                    Some(b'-' | b'+' | b'0'..=b'9' | b'.' | b'e' | b'E')
                ) {
                    i += 1;
                }
                let token = &raw[start..i];
                if token == b"-0"
                    || (token.len() >= 19
                        && !token.iter().any(|b| matches!(b, b'.' | b'e' | b'E'))
                        && !std::str::from_utf8(token)
                            .is_ok_and(|s| s.parse::<u64>().is_ok() || s.parse::<i64>().is_ok()))
                {
                    return false;
                }
                continue;
            }
            value if value.is_ascii_whitespace() => return false,
            _ => {}
        }
        i += 1;
    }
    keys.is_empty()
}

impl Manifest {
    fn verify(&mut self, bytes: &[u8]) -> Result<(), String> {
        let mut seen = HashSet::new();
        let supported = self.version == 3
            || (self.version == 4 && matches!(self.category.as_str(), "npc" | "enemy"));
        if !supported
            || self.status != "complete"
            || !valid_key(
                self.version,
                &self.source,
                &self.category,
                [self.map_id, self.context, self.slot],
            )
            || !lower_hex(&self.session, 32)
            || !lower_hex(&self.seal, 64)
            || self.segments.is_empty()
            || !self
                .segments
                .iter()
                .all(|hash| lower_hex(hash, 64) && seen.insert(hash))
            || serde_json::to_vec(self).map_err(|_| INVALID)? != bytes
        {
            return Err(INVALID.into());
        }
        // Verify the canonical unsigned object, with the seal key omitted.
        let seal = std::mem::take(&mut self.seal);
        let unsigned = serde_json::to_vec(self).map_err(|_| INVALID)?;
        if format!("{:x}", Sha256::digest(unsigned)) != seal {
            return Err(INVALID.into());
        }
        Ok(())
    }

    fn samples<T: serde::de::DeserializeOwned>(
        &self,
        raw: &[u8],
        index: usize,
    ) -> Result<Vec<Object<T>>, String> {
        let Object(part): Object<Segment<T>> = serde_json::from_slice(raw).map_err(|_| INVALID)?;
        if part.version != self.version
            || part.session != self.session
            || part.index != index
            || part.source != self.source
            || part.map_id != self.map_id
            || part.category != self.category
            || part.context != self.context
            || part.slot != self.slot
            || part.samples.is_empty()
            || !compact_and_sorted(raw, self.version)
        {
            return Err(INVALID.into());
        }
        Ok(part.samples)
    }

    fn report(mut self, bytes: &[u8], folder: &Path) -> Result<String, String> {
        self.verify(bytes)?;
        check_entry(folder, true)?;
        let mut totals = Totals::default();
        let mut replay = deltas::Replay::default();
        for (index, hash) in self.segments.iter().enumerate() {
            let path = folder.join(format!("{hash}.gws"));
            let raw = bounded(open_regular(&path)?)?;
            if format!("{:x}", Sha256::digest(&raw)) != *hash {
                return Err(INVALID.into());
            }
            if self.version == 4 {
                for Object(delta) in self.samples(&raw, index)? {
                    replay.absorb(delta, &mut totals, &self)?;
                }
            } else {
                totals.absorb(
                    &self.samples(&raw, index)?,
                    self.version,
                    &self.source,
                    &self.category,
                    self.duration_ms,
                )?;
            }
        }
        if totals.previous != self.duration_ms {
            return Err(INVALID.into());
        }
        Ok(format!(
            "Visit v{} | source={} (unverified) | map_id={} category={} context={} slot={} duration_ms={} | complete | {} segments\n{}",
            self.version,
            self.source,
            self.map_id,
            self.category,
            self.context,
            self.slot,
            self.duration_ms,
            self.segments.len(),
            totals.summary(bytes)?
        ))
    }
}

pub fn read_path(path: &Path) -> Result<String, String> {
    let bytes = bounded(open_regular(path)?)?;
    if let Ok(Object(manifest)) = serde_json::from_slice::<Object<Manifest>>(&bytes) {
        let parent = path.parent().ok_or(INVALID)?;
        let folder = if parent.as_os_str().is_empty() {
            Path::new(".")
        } else {
            parent
        };
        return manifest.report(&bytes, folder);
    }
    legacy(&bytes)
}

fn legacy(bytes: &[u8]) -> Result<String, String> {
    let Object(visit): Object<Visit> = serde_json::from_slice(bytes).map_err(|_| INVALID)?;
    if !matches!(visit.version, 1 | 2)
        || !valid_key(
            visit.version,
            &visit.source,
            &visit.category,
            [visit.map_id, visit.context, visit.slot],
        )
    {
        return Err(INVALID.into());
    }
    let mut totals = Totals::default();
    totals.absorb(
        &visit.samples,
        visit.version,
        &visit.source,
        &visit.category,
        visit.duration_ms,
    )?;
    Ok(format!(
        "Visit v{} | source={} (unverified) | map_id={} category={} context={} slot={} duration_ms={} | completion unknown\n{}",
        visit.version,
        visit.source,
        visit.map_id,
        visit.category,
        visit.context,
        visit.slot,
        visit.duration_ms,
        totals.summary(bytes)?
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn read(input: impl Read) -> Result<String, String> {
        legacy(&bounded(input)?)
    }

    #[test]
    fn compact_layout_permits_synthetic_text_but_not_hidden_whitespace_or_key_reordering() {
        assert!(compact_and_sorted(
            br#"{"a":[{"text":"spaces and \"quotes\" \\ \u00e9"}],"b":null}"#,
            3
        ));
        for invalid in [
            br#"{"a":[{"id":2, "text":null}]}"#.as_slice(),
            br#"{"a":[{"text":null,"id":2}]}"#,
            br#"{"\u0061":null}"#,
            br#"{"a":"\u00E9"}"#,
        ] {
            assert!(!compact_and_sorted(invalid, 3));
        }
    }

    #[test]
    fn v4_does_not_convert_overflowing_integers_into_measurements() {
        assert!(compact_and_sorted(
            b"[-9223372036854775808,18446744073709551615,-0.0,1.8446744073709552e+19]",
            4
        ));
        for token in ["-0", "18446744073709551616", "-9223372036854775809"] {
            assert!(!compact_and_sorted(token.as_bytes(), 4));
        }
    }

    // SYN-VISIT-01-v1 emitted by the Python writer in test_visit.py.
    const DATA: &str = r#"{"category":"npc","context":2,"duration_ms":25,"map_id":7,"samples":[{"observations":[{"dialogue_ref":null,"local_id":1,"model_id":42,"plane":null,"x":2.25,"y":-1,"z":0}],"t_ms":0},{"observations":[],"t_ms":25}],"slot":3,"source":"synthetic","version":1}"#;
    const OBS: &str =
        r#"{"dialogue_ref":null,"local_id":1,"model_id":42,"plane":null,"x":2.25,"y":-1,"z":0}"#;

    #[test]
    fn reads_python_fixture_and_reports_raw_digest() {
        let report = read(DATA.as_bytes()).unwrap();
        assert!(report.contains("map_id=7 category=npc context=2 slot=3 duration_ms=25"));
        assert!(report.contains("2 samples | 1 observations | 0 unknown z"));
        assert!(
            report.contains("b84fa70792e8df49031986a9ee617742153984fd5f993008d30b5c5cea025fdb")
        );
        assert!(!report.contains("model_id"));
        let extra_space = read(format!("{DATA}\n").as_bytes()).unwrap();
        assert_ne!(report, extra_space);
    }

    #[test]
    fn checks_enriched_context_without_printing_text() {
        let data = DATA
            .replace("npc", "dialogue")
            .replace(r#""version":1"#, r#""version":2"#)
            .replace(r#""dialogue_ref":null"#, r#""dialogue_ref":5"#)
            .replace(r#""t_ms":0"#, r#""t_ms":0,"quests":[{"id":2,"state":"active"}],"dialogue":{"id":5,"text":"SYN_TEXT","selected":3,"choices":[{"id":3,"text":null}]}"#)
            .replace(r#""t_ms":25"#, r#""t_ms":25,"quests":null,"dialogue":null"#);
        let report = read(data.as_bytes()).unwrap();
        assert!(report.contains("Visit v2") && !report.contains("SYN_TEXT"));
        for (old, new) in [
            ("synthetic", "py4gw-reforged"),
            ("active", "invalid"),
            (r#""selected":3,"#, ""),
            (r#""selected":3"#, r#""selected":2"#),
            (r#""dialogue_ref":5"#, r#""dialogue_ref":6"#),
            (r#","quests":null"#, ""),
        ] {
            assert_eq!(
                read(data.replace(old, new).as_bytes()).unwrap_err(),
                INVALID
            );
        }
    }

    #[test]
    fn preserves_ties_id_reuse_and_explicit_nulls() {
        let second = OBS.replace("\"z\":0", "\"z\":null").replace("42", "null");
        let data = DATA
            .replace("[]", &format!("[{second}]"))
            .replace("\"t_ms\":25", "\"t_ms\":0")
            .replace("npc", "dialogue")
            .replace("synthetic", "py4gw-reforged")
            .replace("\"dialogue_ref\":null", "\"dialogue_ref\":5");
        let report = read(data.as_bytes()).unwrap();
        assert!(report.contains("py4gw-reforged (unverified)"));
        assert!(report.contains("2 observations | 1 unknown z"));
        assert!(read(DATA.replace("npc", "gadget").as_bytes()).is_ok());
    }

    #[test]
    fn rejects_invalid_assignment_fields_and_lost_privacy() {
        for (old, new) in [
            ("synthetic", "FAKE_SECRET"),
            ("npc", "FAKE_SECRET"),
            ("\"version\":1", "\"version\":true"),
            ("\"version\":1", "\"version\":2"),
            ("\"map_id\":7", "\"map_id\":2147483648"),
            ("\"slot\":3", "\"slot\":0"),
            ("\"context\":2", "\"context\":2.0"),
            ("\"slot\":3", "\"slot\":3,\"slot\":4"),
            ("\"z\":0", "\"z\":0,\"chat\":\"FAKE_SECRET\""),
            ("\"z\":0", "\"z\":0,\"z\":null"),
            ("\"plane\":null,", ""),
            ("\"model_id\":42,", ""),
            ("\"dialogue_ref\":null,", ""),
            (",\"z\":0", ""),
            (OBS, "[1,42,2.25,-1,0,null,null]"),
            (r#"{"observations":[],"t_ms":25}"#, "[25,[]]"),
        ] {
            assert_eq!(
                read(DATA.replace(old, new).as_bytes()).unwrap_err(),
                INVALID
            );
        }
    }

    #[test]
    fn rejects_invalid_observations_and_time() {
        for (old, new) in [
            ("\"local_id\":1", "\"local_id\":0"),
            ("\"model_id\":42", "\"model_id\":false"),
            ("\"model_id\":42", "\"model_id\":0"),
            ("\"plane\":null", "\"plane\":-1"),
            ("2.25", "1e400"),
            ("2.25", "null"),
            ("npc", "dialogue"),
            ("\"dialogue_ref\":null", "\"dialogue_ref\":1"),
            ("\"t_ms\":0", "\"t_ms\":-1"),
            ("\"t_ms\":25", "\"t_ms\":26"),
            ("\"duration_ms\":25", "\"duration_ms\":24"),
            (OBS, ""),
        ] {
            assert!(read(DATA.replace(old, new).as_bytes()).is_err());
        }
        let backwards = DATA
            .replace("\"t_ms\":0", "\"t_ms\":5")
            .replace("\"t_ms\":25", "\"t_ms\":4");
        assert!(read(backwards.as_bytes()).is_err());
        let repeated = DATA.replace(OBS, &format!("{OBS},{OBS}"));
        assert!(read(repeated.as_bytes()).is_err());
    }

    #[test]
    fn bounded_input_and_no_partial_reports() {
        for end in 0..DATA.len() {
            assert!(read(&DATA.as_bytes()[..end]).is_err());
        }
        assert!(read(format!("{DATA}{DATA}").as_bytes()).is_err());
        assert_eq!(
            read(std::io::repeat(0)).unwrap_err(),
            "Visit exceeds 16 MiB"
        );
    }
}
