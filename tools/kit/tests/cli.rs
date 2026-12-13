use std::process::{Command, Output};

fn kit(args: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_gwwb-kit"))
        .args(args)
        .output()
        .unwrap()
}

#[test]
fn project_backlog_is_readable() {
    let output = kit(&["check"]);
    assert!(output.status.success(), "{:?}", output.stderr);
    assert!(String::from_utf8_lossy(&output.stdout).contains("M0-SCOPE"));
}

#[test]
fn focus_shows_review_dependency() {
    let output = kit(&["focus", "M1-FIXTURE"]);
    assert!(output.status.success());
    assert!(String::from_utf8_lossy(&output.stdout).contains("Depends on: M0-GATE"));
}

#[test]
fn wrong_task_returns_a_recovery_hint() {
    let output = kit(&["focus", "missing"]);
    assert!(!output.status.success());
    assert!(String::from_utf8_lossy(&output.stderr).contains("Use check"));
}

#[test]
fn refuses_missing_or_ambiguous_arguments() {
    for args in [
        vec![],
        vec!["check", "extra"],
        vec!["graph", "--graph"],
        vec!["replay"],
        vec!["replay", "a", "b"],
        vec!["focus"],
    ] {
        assert!(!kit(&args).status.success());
    }
}
