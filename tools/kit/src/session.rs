//! Independent reader of world sessions, `gwwb-session` version 1.
//!
//! Normative format: docs/world-session.md. Reference reader: `world_store.py`
//! and `world_delta.py`. This module shares no code with them. It validates a
//! manifest and every segment in order and rejects the whole session, with a
//! constant message that never echoes input, on the first failed rule.
mod canonical;
mod codec;
mod schema;

use canonical::canonical;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{collections::HashSet, fs, io::Read, path::Path};

const MAX_BYTES: u64 = 16 * 1024 * 1024;
const INVALID: &str = "Invalid world session";
const UNREADABLE: &str = "Cannot open world session";
const FORMAT: &str = "gwwb-session";
const PRODUCER: &str = "gwwb-world/1";
const SOURCES: [&str; 2] = ["synthetic", "py4gw-reforged"];
const MANIFEST_KEYS: [&str; 10] = [
    "duration_ms",
    "format",
    "producer",
    "seal",
    "segments",
    "session",
    "source",
    "status",
    "summary",
    "version",
];
const SEGMENT_KEYS: [&str; 6] = ["format", "index", "rows", "session", "source", "version"];

fn require(ok: bool) -> Result<(), String> {
    if ok { Ok(()) } else { Err(INVALID.into()) }
}

fn sha256_hex(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

fn lower_hex(value: &Value, len: usize) -> bool {
    value.as_str().is_some_and(|s| {
        s.len() == len && s.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
    })
}

// Reject link, junction and device entries before opening. Paths inside a
// manifest are never used: segment names are rebuilt from verified digests.
fn check_entry(path: &Path, directory: bool) -> Result<(), String> {
    let meta = fs::symlink_metadata(path).map_err(|_| UNREADABLE)?;
    require(if directory {
        meta.is_dir()
    } else {
        meta.is_file()
    })?;
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
        require(meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT == 0)?;
    }
    Ok(())
}

fn read_bounded(path: &Path) -> Result<Vec<u8>, String> {
    check_entry(path, false)?;
    let file = fs::File::open(path).map_err(|_| UNREADABLE)?;
    let mut bytes = Vec::new();
    file.take(MAX_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| UNREADABLE)?;
    require(!bytes.is_empty() && bytes.len() as u64 <= MAX_BYTES)?;
    Ok(bytes)
}

fn parse(bytes: &[u8]) -> Result<Value, String> {
    let value: Value = serde_json::from_slice(bytes).map_err(|_| INVALID)?;
    // Exact canonical bytes also rule out duplicate keys and hidden whitespace.
    require(canonical(&value) == bytes)?;
    Ok(value)
}

/// Verified facts of one session. Identifiers and content are never kept.
pub struct Report {
    sha256: String,
    status: String,
    duration_ms: u64,
    segments: usize,
    spans: u64,
    open_span: bool,
    frames: u64,
    tracks: u64,
    events: u64,
    kinds: Value,
}

impl Report {
    fn json(&self) -> String {
        let value = json!({
            "duration_ms": self.duration_ms, "events": self.events, "frames": self.frames,
            "kinds": self.kinds, "open_span": self.open_span, "segments": self.segments,
            "sha256": self.sha256, "spans": self.spans, "status": self.status,
            "tracks": self.tracks,
        });
        format!("{}\n", String::from_utf8_lossy(&canonical(&value)))
    }
}

/// Validate the manifest at `path` and its segments in the same folder.
/// A partial session is accepted only with `allow_partial`.
pub fn read_path(path: &Path, allow_partial: bool) -> Result<String, String> {
    read(path, allow_partial).map(|report| report.json())
}

fn read(path: &Path, allow_partial: bool) -> Result<Report, String> {
    let bytes = read_bounded(path)?;
    let sha256 = sha256_hex(&bytes);
    // Manifests are published as <sha256>.json.
    require(path.file_name().and_then(|n| n.to_str()) == Some(&format!("{sha256}.json")))?;
    let record = parse(&bytes)?;
    let manifest = schema::object(&record, &MANIFEST_KEYS)?;
    require(
        manifest["format"] == json!(FORMAT)
            && manifest["version"] == json!(1)
            && manifest["producer"] == json!(PRODUCER),
    )?;
    let status = manifest["status"].as_str().ok_or(INVALID)?;
    require(status == "complete" || (allow_partial && status == "partial"))?;
    let source = manifest["source"].as_str().ok_or(INVALID)?;
    require(SOURCES.contains(&source) && lower_hex(&manifest["session"], 32))?;
    let duration = schema::uint(&manifest["duration_ms"], 0).ok_or(INVALID)?;
    let segments = manifest["segments"].as_array().ok_or(INVALID)?;
    let mut seen = HashSet::new();
    require(
        !segments.is_empty()
            && segments
                .iter()
                .all(|h| lower_hex(h, 64) && seen.insert(h.as_str())),
    )?;
    // The seal covers the canonical manifest without the seal key.
    let mut unsigned = manifest.clone();
    let seal = unsigned.remove("seal").ok_or(INVALID)?;
    require(seal.as_str() == Some(&sha256_hex(&canonical(&Value::Object(unsigned)))))?;

    let parent = path.parent().ok_or(INVALID)?;
    let folder = if parent.as_os_str().is_empty() {
        Path::new(".")
    } else {
        parent
    };
    check_entry(folder, true)?;
    let mut codec = codec::Codec::new();
    for (index, digest) in segments.iter().enumerate() {
        let digest = digest.as_str().ok_or(INVALID)?;
        let raw = read_bounded(&folder.join(format!("{digest}.gws")))?;
        require(sha256_hex(&raw) == digest)?;
        let segment = parse(&raw)?;
        let segment = schema::object(&segment, &SEGMENT_KEYS)?;
        require(
            segment["format"] == json!(FORMAT)
                && segment["version"] == json!(1)
                && segment["index"] == json!(index)
                && segment["source"] == manifest["source"]
                && segment["session"] == manifest["session"],
        )?;
        let rows = segment["rows"].as_array().ok_or(INVALID)?;
        require(!rows.is_empty())?;
        for row in rows {
            codec.decode(row)?;
        }
    }
    require(codec.frames > 0 && codec.last_t == duration)?;
    // The summary is derived: recompute it and compare exactly.
    require(canonical(&codec.summary()) == canonical(&manifest["summary"]))?;
    require(status == "partial" || !codec.is_open())?;
    Ok(Report {
        sha256,
        status: status.to_owned(),
        duration_ms: duration,
        segments: segments.len(),
        spans: codec.span_count(),
        open_span: codec.is_open(),
        frames: codec.frames,
        tracks: codec.tracks,
        events: codec.events,
        kinds: json!(codec.kinds),
    })
}
