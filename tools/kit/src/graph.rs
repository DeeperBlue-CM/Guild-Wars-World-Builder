use sha2::{Digest, Sha256};
use std::{
    env,
    error::Error,
    fs,
    path::{Path, PathBuf},
    process::Command,
};

// Only source files reviewed for indexing. No project-wide traversal.
const FILES: &[&str] = &[
    "tools/kit/src/main.rs",
    "tools/kit/src/queue.rs",
    "tools/kit/src/replay.rs",
    "tools/kit/src/visit.rs",
    "tools/kit/src/graph.rs",
    "tools/kit/tests/cli.rs",
];

type Source = (&'static str, Vec<u8>);

fn snapshot(root: &Path) -> Result<Vec<Source>, Box<dyn Error>> {
    let root = root.canonicalize()?;
    let mut files = Vec::new();
    for &name in FILES {
        let path = root.join(name);
        if path.canonicalize()? != path || !path.is_file() {
            return Err(format!("Expected regular project source: {name}").into());
        }
        files.push((name, fs::read(path)?));
    }
    Ok(files)
}

fn fingerprint(files: &[Source]) -> String {
    let mut digest = Sha256::new();
    for (name, bytes) in files {
        digest.update(name.as_bytes());
        digest.update([0]);
        digest.update(Sha256::digest(bytes));
    }
    format!("{:x}", digest.finalize())
}

fn graphify(dir: &Path, args: &[&str]) -> Result<(), Box<dyn Error>> {
    let binary = env::var_os("USERPROFILE")
        .map(PathBuf::from)
        .map(|home| home.join(".local/bin/graphify.exe"))
        .filter(|file| file.is_file())
        .unwrap_or_else(|| PathBuf::from("graphify"));
    let status = Command::new(binary)
        .current_dir(dir)
        .env("GRAPHIFY_BACKEND", "none")
        .env("PYTHONUTF8", "1")
        .args(args)
        .status()?;
    if !status.success() {
        return Err(format!("Graphify {} failed: {status}", args[0]).into());
    }
    Ok(())
}

pub fn query(root: &Path, question: &str) -> Result<(), Box<dyn Error>> {
    let files = snapshot(root)?;
    let key = fingerprint(&files);
    let cache = root.join(".local/graphs");
    let index = cache.join(&key);
    let graph = "graphify-out/graph.json";
    println!("Sources SHA-256 {key}");
    if !index.join(graph).is_file() {
        fs::create_dir_all(&cache)?;
        let tmp = tempfile::tempdir_in(&cache)?;
        let stage = tmp.path().join("code");
        for (name, bytes) in files {
            let path = stage.join(name);
            fs::create_dir_all(path.parent().ok_or("Missing source parent")?)?;
            fs::write(path, bytes)?;
        }
        graphify(&stage, &["extract", ".", "--code-only"])?;
        if !stage.join(graph).is_file() {
            return Err("Graphify did not produce an index".into());
        }
        fs::rename(stage, &index)?;
    }
    graphify(&index, &["query", question])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fingerprint_tracks_content_and_path() {
        let key = fingerprint(&[("a", vec![1])]);
        assert_eq!(key, fingerprint(&[("a", vec![1])]));
        assert_ne!(key, fingerprint(&[("a", vec![2])]));
        assert_ne!(key, fingerprint(&[("b", vec![1])]));
    }

    #[test]
    fn snapshot_excludes_unreviewed_files() {
        let tmp = tempfile::tempdir().unwrap();
        let root = tmp.path();
        assert!(snapshot(root).is_err());
        for name in
            FILES
                .iter()
                .copied()
                .chain([".env", "docs/note.md", "tools/private.rs", "raw.dat"])
        {
            let path = root.join(name);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, "synthetic").unwrap();
        }
        let files = snapshot(root).unwrap();
        assert_eq!(
            files.iter().map(|(name, _)| *name).collect::<Vec<_>>(),
            FILES
        );
    }
}
