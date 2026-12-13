"""Build the standalone, synthetic-only replay lab. No visit or game data inputs."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile

from WorldBuilder.gwwb_world.enriched_demo import demo, replay


def canonical(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def checkpoints():
    data = demo()
    times = {row["t_ms"] for rows in (data["frames"], data["window"]["events"],
                                      data["interactions"], data["quests"]) for row in rows}
    states = []
    for instant in sorted(times):
        state = replay(data, instant)
        states.append(dict(t_ms=instant, state=state,
                           digest=sha256(canonical(state).encode("ascii")).hexdigest()))
    return dict(data=data, checkpoints=states)


def build():
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    payload = canonical(checkpoints()).replace("<", "\\u003c")
    if template.count("__SYNTHETIC__") != 1:
        raise ValueError("Invalid replay template")
    return template.replace("__SYNTHETIC__", payload).encode("utf-8")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2] / ".local"
    root.mkdir(exist_ok=True)
    file = Path(tempfile.mkdtemp(prefix="rejeu-", dir=root)) / "Rejeu.html"
    file.write_bytes(build())
    print(file)
