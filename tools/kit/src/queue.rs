use serde::Deserialize;
use std::{
    collections::{BTreeMap, BTreeSet},
    error::Error,
    fs,
    path::Path,
};

#[derive(Deserialize)]
struct Backlog {
    tasks: Vec<Task>,
}

#[derive(Deserialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Task {
    pub id: String,
    pub title: String,
    needs: Vec<String>,
    docs: Vec<String>,
    accept: String,
}

impl Task {
    pub fn focus(&self) -> String {
        let deps = if self.needs.is_empty() {
            "none".into()
        } else {
            self.needs.join(", ")
        };
        format!(
            "{}  {}\nDepends on: {deps}\nAcceptance: {}\ndocs/brief/{}",
            self.id,
            self.title,
            self.accept,
            self.docs.join("\ndocs/brief/")
        )
    }
}

pub fn load(root: &Path) -> Result<Vec<Task>, Box<dyn Error>> {
    let file = fs::read(root.join("docs/backlog.json"))?;
    let backlog: Backlog = serde_json::from_slice(&file)?;
    let mut documents = BTreeSet::new();
    for entry in fs::read_dir(root.join("docs/brief"))? {
        let entry = entry?;
        if entry.file_type()?.is_file() && entry.path().extension().is_some_and(|s| s == "md") {
            documents.insert(
                entry
                    .file_name()
                    .into_string()
                    .map_err(|_| "Non-UTF8 brief name")?,
            );
        }
    }
    Ok(order_tasks(backlog.tasks, &documents)?)
}

fn order_tasks(tasks: Vec<Task>, docs: &BTreeSet<String>) -> Result<Vec<Task>, String> {
    if tasks.is_empty() {
        return Err("Empty backlog".into());
    }
    let mut pending = BTreeMap::new();
    for task in tasks {
        let id = task.id.clone();
        if id.trim().is_empty() || task.title.trim().is_empty() || task.accept.trim().is_empty() {
            return Err(format!("Incomplete ID, title or acceptance for {id}"));
        }
        if task.docs.is_empty() || task.docs.iter().any(|name| !docs.contains(name)) {
            return Err(format!("{id}: missing document"));
        }
        if pending.insert(id.clone(), task).is_some() {
            return Err(format!("Duplicate task {id}"));
        }
    }
    for task in pending.values() {
        for dep in &task.needs {
            if !pending.contains_key(dep) {
                return Err(format!("{}: unknown dependency {dep}", task.id));
            }
        }
    }
    // A small planning queue. Emit each ready layer in ID order.
    let mut ordered = Vec::new();
    while !pending.is_empty() {
        let ready: Vec<_> = pending
            .values()
            .filter(|t| t.needs.iter().all(|id| !pending.contains_key(id)))
            .map(|t| t.id.clone())
            .collect();
        if ready.is_empty() {
            return Err(format!(
                "Cycle blocks {:?}",
                pending.keys().collect::<Vec<_>>()
            ));
        }
        ordered.extend(ready.iter().filter_map(|id| pending.remove(id)));
    }
    Ok(ordered)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn task(id: &str, needs: &[&str]) -> Task {
        Task {
            id: id.into(),
            title: "Synthetic".into(),
            needs: needs.iter().map(|s| s.to_string()).collect(),
            docs: vec!["a.md".into()],
            accept: "Verify provenance".into(),
        }
    }

    fn validate(tasks: Vec<Task>) -> Result<Vec<Task>, String> {
        order_tasks(tasks, &BTreeSet::from(["a.md".into(), "b.md".into()]))
    }

    #[test]
    fn dependencies_precede_consumers() {
        let result = validate(vec![task("A", &["B"]), task("B", &[])]).unwrap();
        assert_eq!(result[0].id, "B");
        assert_eq!(result[1].id, "A");
    }

    #[test]
    fn focus_only_shows_relevant_inputs() {
        let output = task("A", &["B"]).focus();
        assert!(output.contains("docs/brief/a.md") && !output.contains("b.md"));
        assert!(output.contains("Verify provenance") && output.contains("Depends on: B"));
    }

    #[test]
    fn rejects_empty_or_duplicate_tasks() {
        assert!(validate(vec![]).is_err());
        assert!(
            validate(vec![task("A", &[]), task("A", &[])])
                .unwrap_err()
                .contains("Duplicate")
        );
        let mut incomplete = task("A", &[]);
        incomplete.accept = " ".into();
        assert!(
            validate(vec![incomplete])
                .unwrap_err()
                .contains("acceptance")
        );
    }

    #[test]
    fn rejects_unknown_dependency() {
        assert!(
            validate(vec![task("A", &["B"])])
                .unwrap_err()
                .contains("unknown dependency B")
        );
    }

    #[test]
    fn rejects_cycles() {
        for tasks in [
            vec![task("A", &["A"])],
            vec![task("A", &["B"]), task("B", &["A"])],
        ] {
            assert!(validate(tasks).unwrap_err().contains("Cycle"));
        }
    }

    #[test]
    fn rejects_missing_or_external_document() {
        for docs in [vec![], vec!["../a.md".into()], vec!["c.md".into()]] {
            let mut item = task("A", &[]);
            item.docs = docs;
            assert!(validate(vec![item]).unwrap_err().contains("document"));
        }
    }
}
