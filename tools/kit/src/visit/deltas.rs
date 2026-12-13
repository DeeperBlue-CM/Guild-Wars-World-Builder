//! Closed v4 deltas. Retain the current snapshot across segments,
//! never the history. An error discards the entire replay.
use super::{INVALID, Manifest, Object, Totals, present};
use serde::{Deserialize, Deserializer, de::Error};
use serde_json::{Map, Value};
use std::{collections::HashMap, num::NonZeroU64 as Id};

type Fields = Map<String, Value>;

fn require(ok: bool) -> Result<(), String> {
    if ok { Ok(()) } else { Err(INVALID.into()) }
}

// A missing stream has no items. An explicit empty stream or null is invalid.
fn nonempty<'de, T: Deserialize<'de>, D: Deserializer<'de>>(d: D) -> Result<Vec<T>, D::Error> {
    let rows = Vec::deserialize(d)?;
    if rows.is_empty() {
        return Err(D::Error::custom(INVALID));
    }
    Ok(rows)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Delta {
    t_ms: u64,
    #[serde(default, deserialize_with = "nonempty")]
    left: Vec<Id>,
    #[serde(default, deserialize_with = "nonempty")]
    changes: Vec<Object<Change>>,
    #[serde(default, deserialize_with = "nonempty")]
    events: Vec<Object<Event>>,
    #[serde(default, deserialize_with = "nonempty")]
    interactions: Vec<Object<Interaction>>,
    #[serde(default, deserialize_with = "nonempty")]
    quests: Vec<Object<Quest>>,
    #[serde(default, deserialize_with = "present")]
    risks: Option<Fields>,
}

impl Delta {
    fn check_reforged(&mut self) -> Result<(), String> {
        // A Reforged indirect effect carries its exact skill ID on disk.
        // Normalize only after verification, before minimal-delta checks.
        for Object(change) in &mut self.changes {
            if let Some(state) = &mut change.state {
                for (key, value) in state {
                    if let Some(skill) = condition_skill(key)
                        && !value.is_null()
                    {
                        require(value.as_u64() == Some(skill))?;
                        *value = Value::Bool(true);
                    }
                }
            }
        }
        // Only a local opening has evidence here. Conversation::apply also
        // checks the visible subject and the disjoint sets of choice IDs.
        for Object(item) in &self.interactions {
            require(matches!(item,
                Interaction::Begin { instance, gadget: false, context, dialogue, .. }
                if instance.get() == 1 && (context.is_some() || dialogue.is_some())
            ))?;
        }
        Ok(())
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Change {
    local_id: Id,
    #[serde(default, deserialize_with = "present")]
    model: Option<Option<Id>>,
    #[serde(default, deserialize_with = "present")]
    profile: Option<Fields>,
    #[serde(default, deserialize_with = "present")]
    state: Option<Fields>,
    #[serde(default, deserialize_with = "present")]
    check: Option<bool>,
}

fn metric(value: &Value) -> bool {
    value.is_i64() || (value.is_f64() && value.as_f64().is_some_and(f64::is_finite))
}

fn reference(value: &Value) -> bool {
    value.is_null() || value.as_u64().is_some_and(|id| id > 0)
}

fn profile_field(key: &str, value: &Value) -> bool {
    matches!(
        key,
        "name_ref"
            | "primary"
            | "secondary"
            | "level"
            | "weapon"
            | "offhand"
            | "chest"
            | "legs"
            | "head"
            | "feet"
            | "hands"
            | "costume_body"
            | "costume_head"
    ) && reference(value)
}

fn condition_skill(key: &str) -> Option<u64> {
    match key {
        "blindness" => Some(479),
        "burning" => Some(480),
        "disease" => Some(483),
        "dazed" => Some(485),
        "weakness" => Some(486),
        "cracked_armor" => Some(2077),
        _ => None,
    }
}

fn state_field(key: &str, value: &Value) -> bool {
    match key {
        "x" | "y" => metric(value),
        "z" | "orientation" | "vx" | "vy" | "hp" | "max_hp" | "hp_regen" | "energy"
        | "max_energy" | "energy_regen" => value.is_null() || metric(value),
        "bleeding" | "crippled" | "poisoned" | "deep_wound" | "conditioned" | "enchanted"
        | "hexed" | "weapon_spell" | "knocked_down" | "moving" | "attacking" | "casting"
        | "dead" => value.is_null() || value.is_boolean(),
        field if condition_skill(field).is_some() => value.is_null() || value.is_boolean(),
        "plane" => value.is_null() || value.is_u64(),
        "owner" | "allegiance" | "casting_skill" => reference(value),
        _ => false,
    }
}

// Internally absence means unknown. A null delta must remove a known value.
// Preserve the Python writer's distinction between integers, floats and ±0.0.
fn patch(old: &mut Fields, edits: Fields, allowed: fn(&str, &Value) -> bool) -> Result<(), String> {
    for (key, value) in edits {
        require(allowed(&key, &value))?;
        if value.is_null() {
            require(old.remove(&key).is_some())?;
        } else {
            if let Some(prior) = old.get(&key) {
                require(
                    prior != &value
                        || (value.is_f64()
                            && value.as_f64().map(f64::to_bits)
                                != prior.as_f64().map(f64::to_bits)),
                )?;
            }
            old.insert(key, value);
        }
    }
    Ok(())
}

#[derive(Default)]
struct Entity {
    unknown_model: bool,
    state: Fields,
    profile: Fields,
}

impl Entity {
    fn apply(&mut self, change: Change, entering: bool) -> Result<(), String> {
        require(change.model.is_some() == entering)?;
        if let Some(model) = change.model {
            self.unknown_model = model.is_none();
            require(change.profile.is_some())?;
        }
        require(
            change.check.is_none() || (change.check == Some(true) && change.profile.is_none()),
        )?;
        require(change.profile.is_some() || change.state.is_some() || change.check.is_some())?;
        if let Some(edits) = change.profile {
            require(entering || !edits.is_empty())?;
            patch(&mut self.profile, edits, profile_field)?;
        }
        if let Some(edits) = change.state {
            require(!edits.is_empty())?;
            patch(&mut self.state, edits, state_field)?;
        }
        require(self.state.contains_key("x") && self.state.contains_key("y"))?;
        require(
            !self.state.contains_key("casting_skill")
                || self.state.get("casting").and_then(Value::as_bool) == Some(true),
        )
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Event {
    t_ms: u64,
    code: u8,
    #[serde(deserialize_with = "Option::deserialize")]
    actor: Option<Id>,
    #[serde(deserialize_with = "Option::deserialize")]
    recipient: Option<Id>,
    #[serde(deserialize_with = "Option::deserialize")]
    kind: Option<String>,
    #[serde(deserialize_with = "Option::deserialize")]
    value: Option<u64>,
    #[serde(deserialize_with = "Option::deserialize")]
    unit: Option<String>,
    magnitude: Value,
}

impl Event {
    fn validate(&self, visible: &impl Fn(Id) -> bool) -> Result<(), String> {
        let code = self.code;
        require(matches!(code, 1..=8 | 13..=18 | 30..=38 | 40..=42 | 50 | 51 | 60 | 70 | 80 | 81))?;
        require(self.actor.is_some() || self.recipient.is_some())?;
        require(self.actor.is_none_or(visible) && self.recipient.is_none_or(visible))?;
        require(match code {
            6 | 17 | 40 | 41 | 60 => self.actor.is_none(),
            1 | 2 | 13 | 30..=33 | 42 => true,
            _ => self.recipient.is_none(),
        })?;
        let kind = match code {
            1..=8 | 60 | 70 | 80 | 81 => Some("skill"),
            16 => Some("disabled"),
            38 => Some("max_hp_notice"),
            40..=42 => Some("effect"),
            _ => None,
        };
        require(self.kind.as_deref() == kind)?;
        if let Some(value) = self.value {
            require(match kind {
                Some("skill" | "effect") => value > 0,
                Some("disabled") => value <= 1,
                Some(_) => true,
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
        require(self.unit.as_deref() == unit)?;
        if !self.magnitude.is_null() {
            require(unit.is_some() && metric(&self.magnitude))?;
            let n = self.magnitude.as_f64().ok_or(INVALID)?;
            require((code != 32 || n <= 0.0) && (code != 33 || n > 0.0))?;
        }
        Ok(())
    }
}

#[derive(Deserialize)]
#[serde(untagged, deny_unknown_fields)]
enum Interaction {
    Begin {
        t_ms: u64,
        interaction: Id,
        instance: Id,
        subject: Id,
        gadget: bool,
        #[serde(deserialize_with = "Option::deserialize")]
        context: Option<Id>,
        #[serde(deserialize_with = "Option::deserialize")]
        dialogue: Option<Id>,
        offered: Vec<Id>,
        inferred: Vec<Id>,
    },
    Sent {
        t_ms: u64,
        interaction: Id,
        sent: Id,
        offered_natively: bool,
    },
    Response {
        t_ms: u64,
        interaction: Id,
        #[serde(rename = "response")]
        _response: Id,
        for_choice: Id,
    },
}

#[derive(Default)]
struct Conversation {
    latest: u64,
    offered: Option<Vec<Id>>,
    sent: Option<Id>,
}

fn ascending(ids: &[Id]) -> bool {
    ids.is_sorted_by(|a, b| a < b)
}

impl Conversation {
    fn apply(&mut self, item: Interaction, visible: &impl Fn(Id) -> bool) -> Result<u64, String> {
        match item {
            Interaction::Begin {
                t_ms,
                interaction,
                subject,
                gadget,
                offered,
                inferred,
                ..
            } => {
                require(interaction.get() > self.latest && (gadget || visible(subject)))?;
                require(
                    ascending(&offered)
                        && ascending(&inferred)
                        && inferred.iter().all(|id| offered.binary_search(id).is_err()),
                )?;
                self.latest = interaction.get();
                self.offered = Some(offered);
                self.sent = None;
                Ok(t_ms)
            }
            Interaction::Sent {
                t_ms,
                interaction,
                sent,
                offered_natively,
            } => {
                let offered = self.offered.as_ref().ok_or(INVALID)?;
                require(
                    interaction.get() == self.latest
                        && self.sent.is_none()
                        && offered_natively == offered.binary_search(&sent).is_ok(),
                )?;
                self.sent = Some(sent);
                Ok(t_ms)
            }
            Interaction::Response {
                t_ms,
                interaction,
                for_choice,
                ..
            } => {
                require(interaction.get() == self.latest && self.sent == Some(for_choice))?;
                self.offered = None;
                self.sent = None;
                Ok(t_ms)
            }
        }
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Quest {
    t_ms: u64,
    quest: Id,
    state: String,
}

#[derive(Default)]
pub(super) struct Replay {
    active: HashMap<Id, Entity>,
    highest: u64,
    unknown_models: u64,
    unknown_z: u64,
    conversation: Conversation,
    quests: HashMap<Id, String>,
    risks: Fields,
}

// Strictly after the previous sample, with ties allowed within each stream.
fn clock(totals: &Totals, now: u64) -> impl FnMut(u64) -> Result<(), String> + use<> {
    let mut lower = if totals.samples == 0 {
        0
    } else {
        totals.previous + 1
    };
    move |time| {
        require((lower..=now).contains(&time))?;
        lower = time;
        Ok(())
    }
}

impl Replay {
    fn update(&mut self, left: &[Id], changes: Vec<Object<Change>>) -> Result<(), String> {
        require(ascending(left))?;
        for id in left {
            let item = self.active.remove(id).ok_or(INVALID)?;
            self.unknown_z -= u64::from(!item.state.contains_key("z"));
            self.unknown_models -= u64::from(item.unknown_model);
        }
        // A missing model cannot establish continuity across samples.
        require(self.unknown_models == 0)?;
        let mut last = 0;
        let mut owners_changed = !left.is_empty();
        for Object(change) in changes {
            let key = change.local_id;
            require(key.get() > last)?;
            last = key.get();
            let entering = !self.active.contains_key(&key);
            if entering {
                require(last > self.highest)?;
                self.highest = last;
            }
            owners_changed |= change
                .state
                .as_ref()
                .is_some_and(|s| s.contains_key("owner"));
            let entity = self.active.entry(key).or_default();
            if !entering {
                self.unknown_z -= u64::from(!entity.state.contains_key("z"));
            }
            entity.apply(change, entering)?;
            self.unknown_models += u64::from(entity.unknown_model);
            self.unknown_z += u64::from(!entity.state.contains_key("z"));
        }
        if owners_changed {
            for (id, entity) in &self.active {
                if let Some(owner) = entity
                    .state
                    .get("owner")
                    .and_then(Value::as_u64)
                    .and_then(Id::new)
                {
                    require(owner != *id && self.active.contains_key(&owner))?;
                }
            }
        }
        Ok(())
    }

    pub(super) fn absorb(
        &mut self,
        mut delta: Delta,
        totals: &mut Totals,
        manifest: &Manifest,
    ) -> Result<(), String> {
        let now = delta.t_ms;
        require(now <= manifest.duration_ms && (totals.samples == 0 || now > totals.previous))?;
        if manifest.source == "py4gw-reforged" {
            delta.check_reforged()?;
        }
        self.update(&delta.left, delta.changes)?;
        let visible = |id| self.active.contains_key(&id) || delta.left.binary_search(&id).is_ok();

        if let Some(risks) = delta.risks {
            require(!risks.is_empty())?;
            for (key, value) in risks {
                require(matches!(
                    key.as_str(),
                    "possibly_full" | "competing_reader" | "unsupported"
                ))?;
                let prior = self
                    .risks
                    .get(&key)
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                require(value.as_bool() == Some(!prior))?;
                self.risks.insert(key, value);
            }
        }
        let count = delta.events.len();
        require(
            count < 1000
                || (count == 1000
                    && self.risks.get("possibly_full").and_then(Value::as_bool) == Some(true)),
        )?;
        let mut event_clock = clock(totals, now);
        for Object(event) in delta.events {
            event_clock(event.t_ms)?;
            event.validate(&visible)?;
        }
        let mut interaction_clock = clock(totals, now);
        for Object(item) in delta.interactions {
            interaction_clock(self.conversation.apply(item, &visible)?)?;
        }
        let mut quest_clock = clock(totals, now);
        for Object(item) in delta.quests {
            quest_clock(item.t_ms)?;
            require(matches!(
                item.state.as_str(),
                "unknown" | "active" | "completed"
            ))?;
            require(self.quests.get(&item.quest) != Some(&item.state))?;
            self.quests.insert(item.quest, item.state);
        }
        totals.previous = now;
        totals.samples += 1;
        totals.observations = totals
            .observations
            .checked_add(self.active.len() as u64)
            .ok_or(INVALID)?;
        totals.unknown_z += self.unknown_z;
        Ok(())
    }
}
