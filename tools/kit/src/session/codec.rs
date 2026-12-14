//! Independent port of the `SessionCodec` state machine (`world_delta.py`).
//!
//! One codec per session, retained across segment boundaries. A frame row is
//! expanded to the full visible scene, then re-encoded. Only a row equal to
//! its own canonical minimal re-encoding is accepted. Comparisons are strict
//! JSON equality: an integer is never a float or a boolean.
use super::schema::{
    BREAKS, Fields, Interaction, KINDS, RISKS, check_capabilities, check_events, check_profile,
    check_state, diff, interaction, object, ordered, profile_has, state_has, uint,
};
use super::{INVALID, require};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet, HashMap};

const FRAME_KEYS: [&str; 11] = [
    "row",
    "t_ms",
    "span",
    "instance_ms",
    "new",
    "changes",
    "left",
    "events",
    "interactions",
    "quests",
    "risks",
];

#[derive(Clone)]
struct Track {
    kind: &'static str,
    model: Value,
    revision: u64,
    checked_ms: u64,
    profile: Value,
    state: Value,
}

struct Span {
    t_ms: u64,
    kinds: Vec<String>,
}

struct SpanSummary {
    span: u64,
    map_id: Value,
    start_ms: u64,
    end_ms: Option<u64>,
    end: Option<&'static str>,
}

/// Open dialogue: interaction id, offered choice ids, sent choice id.
type Scope = (u64, Vec<u64>, Option<u64>);

struct Scene {
    t_ms: u64,
    instance_ms: Option<Value>,
    tracks: BTreeMap<u64, Track>,
    events: Value,
    interactions: Value,
    quests: Value,
    risks: Fields,
}

pub(super) struct Codec {
    pub(super) last_t: u64,
    highest: u64,
    interaction_id: u64,
    span: Option<Span>,
    span_count: u64,
    active: BTreeMap<u64, Track>,
    risks: Fields,
    spans: Vec<SpanSummary>,
    pub(super) frames: u64,
    pub(super) tracks: u64,
    pub(super) events: u64,
    pub(super) kinds: BTreeMap<&'static str, u64>,
    frame_t: Option<u64>,
    instance_ms: Option<u64>,
    quests: HashMap<u64, String>,
    scope: Option<Scope>,
}

fn kind_name(value: &Value) -> Option<&'static str> {
    let name = value.as_str()?;
    KINDS.iter().copied().find(|k| *k == name)
}

impl Codec {
    pub(super) fn new() -> Self {
        Self {
            last_t: 0,
            highest: 0,
            interaction_id: 0,
            span: None,
            span_count: 0,
            active: BTreeMap::new(),
            risks: RISKS
                .iter()
                .map(|k| (k.to_string(), json!(false)))
                .collect(),
            spans: Vec::new(),
            frames: 0,
            tracks: 0,
            events: 0,
            kinds: BTreeMap::new(),
            frame_t: None,
            instance_ms: None,
            quests: HashMap::new(),
            scope: None,
        }
    }

    pub(super) fn is_open(&self) -> bool {
        self.span.is_some()
    }

    pub(super) fn span_count(&self) -> u64 {
        self.span_count
    }

    fn reset_span_state(&mut self) {
        self.active.clear();
        self.frame_t = None;
        self.instance_ms = None;
        self.quests.clear();
        self.scope = None;
    }

    pub(super) fn decode(&mut self, row: &Value) -> Result<(), String> {
        let map = row.as_object().ok_or(INVALID)?;
        match map.get("row").and_then(Value::as_str) {
            Some("span") => self.open_span(row),
            Some("break") => self.close_span(row),
            Some("frame") => self.expand(map),
            _ => Err(INVALID.into()),
        }
    }

    // Spans -----------------------------------------------------------------

    fn open_span(&mut self, row: &Value) -> Result<(), String> {
        let row = object(
            row,
            &[
                "row",
                "t_ms",
                "span",
                "map_id",
                "instance_ms",
                "interval_ms",
                "capabilities",
            ],
        )?;
        require(self.span.is_none())?;
        let t_ms = uint(&row["t_ms"], self.last_t).ok_or(INVALID)?;
        require(uint(&row["span"], 0) == Some(self.span_count + 1))?;
        let map_id = &row["map_id"];
        require(map_id.is_null() || uint(map_id, 1).is_some())?;
        let instance = &row["instance_ms"];
        require(instance.is_null() || uint(instance, 0).is_some())?;
        require(uint(&row["interval_ms"], 1).is_some_and(|i| i <= 60_000))?;
        let kinds = check_capabilities(&row["capabilities"])?;
        self.reset_span_state();
        self.span = Some(Span { t_ms, kinds });
        self.span_count += 1;
        self.instance_ms = instance.as_u64();
        self.last_t = t_ms;
        self.spans.push(SpanSummary {
            span: self.span_count,
            map_id: map_id.clone(),
            start_ms: t_ms,
            end_ms: None,
            end: None,
        });
        Ok(())
    }

    fn close_span(&mut self, row: &Value) -> Result<(), String> {
        let row = object(row, &["row", "t_ms", "span", "reason"])?;
        require(self.span.is_some() && uint(&row["span"], 0) == Some(self.span_count))?;
        let t_ms = uint(&row["t_ms"], self.last_t).ok_or(INVALID)?;
        let reason = row["reason"].as_str().ok_or(INVALID)?;
        let reason = BREAKS
            .iter()
            .copied()
            .find(|r| *r == reason)
            .ok_or(INVALID)?;
        self.span = None;
        self.last_t = t_ms;
        let last = self.spans.last_mut().ok_or(INVALID)?;
        last.end_ms = Some(t_ms);
        last.end = Some(reason);
        self.reset_span_state();
        Ok(())
    }

    // Frames ----------------------------------------------------------------

    /// Python `_expand`: rebuild the full scene from the previous scene.
    fn expand(&mut self, row: &Fields) -> Result<(), String> {
        require(row.keys().all(|k| FRAME_KEYS.contains(&k.as_str())))?;
        require(
            self.span.is_some()
                && row.get("span").and_then(|s| uint(s, 0)) == Some(self.span_count),
        )?;
        let now = row.get("t_ms").and_then(|t| uint(t, 0)).ok_or(INVALID)?;
        let mut left = BTreeSet::new();
        if let Some(items) = row.get("left") {
            for item in items.as_array().ok_or(INVALID)? {
                let id = uint(item, 0).ok_or(INVALID)?;
                require(self.active.contains_key(&id))?;
                left.insert(id);
            }
        }
        let mut tracks = BTreeMap::new();
        if let Some(items) = row.get("new") {
            for item in items.as_array().ok_or(INVALID)? {
                let item = object(item, &["id", "kind", "model", "profile", "state"])?;
                let id = uint(&item["id"], 1).ok_or(INVALID)?;
                let kind = kind_name(&item["kind"]).ok_or(INVALID)?;
                require(!tracks.contains_key(&id))?;
                tracks.insert(
                    id,
                    Track {
                        kind,
                        model: item["model"].clone(),
                        revision: 1,
                        checked_ms: now,
                        profile: item["profile"].clone(),
                        state: item["state"].clone(),
                    },
                );
            }
        }
        let mut edits: HashMap<u64, &Fields> = HashMap::new();
        if let Some(items) = row.get("changes") {
            for change in items.as_array().ok_or(INVALID)? {
                let change = change.as_object().ok_or(INVALID)?;
                require(
                    change
                        .keys()
                        .all(|k| matches!(k.as_str(), "id" | "state" | "profile" | "check")),
                )?;
                let id = change.get("id").and_then(|i| uint(i, 0)).ok_or(INVALID)?;
                require(self.active.contains_key(&id) && !edits.contains_key(&id))?;
                require(change.get("check").is_none_or(|c| c == &Value::Bool(true)))?;
                edits.insert(id, change);
            }
        }
        let empty = Fields::new();
        for (key, old) in &self.active {
            if left.contains(key) {
                require(!edits.contains_key(key))?;
                continue;
            }
            let change = edits.get(key).copied().unwrap_or(&empty);
            let kind = old.kind;
            let mut track = old.clone();
            if let Some(patch) = change.get("profile") {
                let patch = patch.as_object().ok_or(INVALID)?;
                require(patch.keys().all(|k| profile_has(kind, k)))?;
                let profile = track.profile.as_object_mut().ok_or(INVALID)?;
                profile.extend(patch.iter().map(|(k, v)| (k.clone(), v.clone())));
                track.revision = track.revision.checked_add(1).ok_or(INVALID)?;
                track.checked_ms = now;
            } else if change.contains_key("check") {
                track.checked_ms = now;
            }
            if let Some(patch) = change.get("state") {
                let fields = patch.as_object().ok_or(INVALID)?;
                require(fields.keys().all(|k| state_has(kind, k)))?;
                check_state(kind, patch, true)?;
                let state = track.state.as_object_mut().ok_or(INVALID)?;
                state.extend(fields.iter().map(|(k, v)| (k.clone(), v.clone())));
            }
            tracks.insert(*key, track);
        }
        let mut risks = self.risks.clone();
        if let Some(patch) = row.get("risks") {
            let patch = patch.as_object().ok_or(INVALID)?;
            risks.extend(patch.iter().map(|(k, v)| (k.clone(), v.clone())));
        }
        let stream = |name: &str| row.get(name).cloned().unwrap_or_else(|| json!([]));
        let scene = Scene {
            t_ms: now,
            instance_ms: row.get("instance_ms").filter(|v| !v.is_null()).cloned(),
            tracks,
            events: stream("events"),
            interactions: stream("interactions"),
            quests: stream("quests"),
            risks,
        };
        // Only the canonical minimal delta is accepted.
        let encoded = self.encode(scene)?;
        require(encoded.as_object() == Some(row))
    }

    /// Python `_frame`: validate one full scene and return its delta row.
    fn encode(&mut self, scene: Scene) -> Result<Value, String> {
        let span = self.span.as_ref().ok_or(INVALID)?;
        let now = scene.t_ms;
        require(now >= self.last_t && self.frame_t.is_none_or(|t| now > t))?;
        let instance = match &scene.instance_ms {
            None => None,
            Some(value) => {
                let instance = uint(value, 0).ok_or(INVALID)?;
                require(self.instance_ms.is_none_or(|previous| instance >= previous))?;
                Some(instance)
            }
        };
        let (mut new, mut changes, mut selves, mut previous_id) = (vec![], vec![], 0, 0);
        let mut current = BTreeMap::new();
        for (&key, track) in &scene.tracks {
            let kind = track.kind;
            require(key > previous_id && span.kinds.iter().any(|k| k == kind))?;
            previous_id = key;
            selves += usize::from(kind == "self");
            require(track.model.is_null() || uint(&track.model, 1).is_some())?;
            check_profile(kind, &track.profile)?;
            check_state(kind, &track.state, false)?;
            let (profile, state) = (
                track.profile.as_object().ok_or(INVALID)?,
                track.state.as_object().ok_or(INVALID)?,
            );
            match self.active.get(&key) {
                None => {
                    require(key > self.highest && track.revision == 1 && track.checked_ms == now)?;
                    new.push(json!({
                        "id": key, "kind": kind, "model": track.model,
                        "profile": track.profile, "state": track.state,
                    }));
                }
                Some(old) => {
                    require(old.kind == kind && old.model == track.model)?;
                    let (old_profile, old_state) = (
                        old.profile.as_object().ok_or(INVALID)?,
                        old.state.as_object().ok_or(INVALID)?,
                    );
                    let mut row = Fields::new();
                    row.insert("id".into(), json!(key));
                    if old.revision.checked_add(1) == Some(track.revision) {
                        require(track.checked_ms == now)?;
                        let patch = diff(profile, old_profile);
                        require(!patch.is_empty())?;
                        row.insert("profile".into(), Value::Object(patch));
                    } else {
                        require(track.revision == old.revision)?;
                        require(diff(profile, old_profile).is_empty())?;
                        require(track.checked_ms == old.checked_ms || track.checked_ms == now)?;
                        if track.checked_ms != old.checked_ms {
                            row.insert("check".into(), json!(true));
                        }
                    }
                    let patch = diff(state, old_state);
                    if !patch.is_empty() {
                        row.insert("state".into(), Value::Object(patch));
                    }
                    if row.len() > 1 {
                        changes.push(Value::Object(row));
                    }
                }
            }
            current.insert(key, track.clone());
        }
        require(selves <= 1)?;
        // Owner and target are visible in the same frame and never the track
        // itself. A casting skill is only known while casting.
        for (key, track) in &current {
            let state = track.state.as_object().ok_or(INVALID)?;
            for field in ["owner", "target"] {
                if let Some(value) = state.get(field).filter(|v| !v.is_null()) {
                    let id = value.as_u64().ok_or(INVALID)?;
                    require(id != *key && current.contains_key(&id))?;
                }
            }
            if state.get("casting_skill").is_some_and(|v| !v.is_null()) {
                require(state.get("casting") == Some(&Value::Bool(true)))?;
            }
        }
        let left: Vec<u64> = self
            .active
            .keys()
            .filter(|k| !current.contains_key(k))
            .copied()
            .collect();
        let valid = |id: u64| self.active.contains_key(&id) || current.contains_key(&id);

        let risks = &scene.risks;
        require(
            risks.len() == RISKS.len()
                && RISKS
                    .iter()
                    .all(|k| risks.get(*k).is_some_and(Value::is_boolean)),
        )?;
        // Strictly after the previous frame of the span, or at or after the
        // span start for its first frame.
        let lower = match self.frame_t {
            Some(t) => t.checked_add(1).ok_or(INVALID)?,
            None => span.t_ms,
        };
        let possibly_full = risks["possibly_full"] == Value::Bool(true);
        let event_count = check_events(&scene.events, possibly_full, lower, now, valid)?;

        let (mut scope, mut latest) = (self.scope.clone(), self.interaction_id);
        for item in ordered(&scene.interactions, lower, now)? {
            match interaction(item)? {
                Interaction::Begin {
                    interaction,
                    subject,
                    gadget,
                    offered,
                } => {
                    require(interaction > latest && (gadget || valid(subject)))?;
                    scope = Some((interaction, offered, None));
                    latest = interaction;
                }
                Interaction::Sent {
                    interaction,
                    sent,
                    offered_natively,
                } => {
                    let (id, offered, previous) = scope.take().ok_or(INVALID)?;
                    require(
                        interaction == id
                            && previous.is_none()
                            && offered_natively == offered.binary_search(&sent).is_ok(),
                    )?;
                    scope = Some((id, offered, Some(sent)));
                }
                Interaction::Response {
                    interaction,
                    for_choice,
                } => {
                    let (id, _, sent) = scope.take().ok_or(INVALID)?;
                    require(interaction == id && sent == Some(for_choice))?;
                }
            }
        }
        let mut quests = self.quests.clone();
        for item in ordered(&scene.quests, lower, now)? {
            let item = object(item, &["t_ms", "quest", "state"])?;
            let quest = uint(&item["quest"], 1).ok_or(INVALID)?;
            let state = item["state"].as_str().ok_or(INVALID)?;
            require(matches!(state, "unknown" | "active" | "completed"))?;
            require(quests.get(&quest).map(String::as_str) != Some(state))?;
            quests.insert(quest, state.to_owned());
        }

        let mut result = Fields::new();
        result.insert("row".into(), json!("frame"));
        result.insert("t_ms".into(), json!(now));
        result.insert("span".into(), json!(self.span_count));
        if let Some(instance) = instance {
            result.insert("instance_ms".into(), json!(instance));
        }
        let risk_changes = diff(risks, &self.risks);
        let streams = [
            ("new", Value::Array(new)),
            ("changes", Value::Array(changes)),
            ("left", json!(left)),
            ("events", scene.events.clone()),
            ("interactions", scene.interactions.clone()),
            ("quests", scene.quests.clone()),
            ("risks", Value::Object(risk_changes)),
        ];
        let mut first_seen = Vec::new();
        for (key, value) in streams {
            let nonempty = match &value {
                Value::Array(items) => !items.is_empty(),
                Value::Object(map) => !map.is_empty(),
                _ => true,
            };
            if key == "new" {
                first_seen = value.as_array().cloned().unwrap_or_default();
            }
            if nonempty {
                result.insert(key.into(), value);
            }
        }
        // Commit only after every check passed.
        self.highest = self
            .highest
            .max(current.keys().last().copied().unwrap_or(0));
        self.active = current;
        self.frame_t = Some(now);
        self.last_t = now;
        if instance.is_some() {
            self.instance_ms = instance;
        }
        self.scope = scope;
        self.interaction_id = latest;
        self.quests = quests;
        self.risks = scene.risks;
        self.frames += 1;
        self.tracks += first_seen.len() as u64;
        self.events += event_count as u64;
        for track in &first_seen {
            if let Some(kind) = kind_name(&track["kind"]) {
                *self.kinds.entry(kind).or_default() += 1;
            }
        }
        Ok(Value::Object(result))
    }

    // Summary ---------------------------------------------------------------

    pub(super) fn summary(&self) -> Value {
        let spans: Vec<Value> = self
            .spans
            .iter()
            .map(|s| {
                json!({
                    "end": s.end, "end_ms": s.end_ms, "map_id": s.map_id,
                    "span": s.span, "start_ms": s.start_ms,
                })
            })
            .collect();
        json!({
            "events": self.events, "frames": self.frames,
            "spans": spans, "tracks": self.tracks,
        })
    }
}
