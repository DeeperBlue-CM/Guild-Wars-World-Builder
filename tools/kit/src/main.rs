mod graph;
mod queue;
mod replay;
mod session;
mod visit;

use std::{env, error::Error, path::Path, process::ExitCode};

fn run(args: &[String]) -> Result<(), Box<dyn Error>> {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../..")
        .canonicalize()?;
    match args {
        [cmd, file] if cmd == "visit" => {
            print!("{}", visit::read_path(Path::new(file))?);
        }
        [cmd, file] if cmd == "session" && !file.starts_with('-') => {
            print!("{}", session::read_path(Path::new(file), false)?);
        }
        [cmd, flag, file] if cmd == "session" && flag == "--allow-partial" => {
            print!("{}", session::read_path(Path::new(file), true)?);
        }
        [cmd, file] if cmd == "replay" => {
            let input = std::fs::File::open(file).map_err(|_| "Cannot open synthetic session")?;
            print!("{}", replay::read(input)?);
        }
        [cmd] if cmd == "check" => {
            let tasks = queue::load(&root)?;
            println!(
                "{} proposed tasks, references and dependencies OK",
                tasks.len()
            );
            for task in tasks {
                println!("{}  {}", task.id, task.title);
            }
        }
        [cmd, id] if cmd == "focus" => {
            let tasks = queue::load(&root)?;
            let task = tasks
                .iter()
                .find(|t| t.id == *id)
                .ok_or_else(|| format!("Unknown task {id}. Use check to list IDs."))?;
            println!("{}", task.focus());
        }
        [cmd, question]
            if cmd == "graph" && !question.trim().is_empty() && !question.starts_with('-') =>
        {
            graph::query(&root, question)?;
        }
        _ => {
            return Err(
                "Usage: gwwb-kit check | focus <ID> | replay <file> | visit <file> | session [--allow-partial] <manifest> | graph \"<question>\"".into(),
            );
        }
    }
    Ok(())
}

fn main() -> ExitCode {
    match run(&env::args().skip(1).collect::<Vec<_>>()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("gwwb-kit: {error}");
            ExitCode::FAILURE
        }
    }
}
