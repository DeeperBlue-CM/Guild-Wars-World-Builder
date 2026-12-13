"""SYN-RICH-E-01. Record through the widget controller and reopen from disk."""
import json
from pathlib import Path
import shutil
import tempfile

from WorldBuilder.gwwb_world.controller import Controller
from WorldBuilder.gwwb_world.provider import Synthetic
from WorldBuilder.gwwb_world.rich_source import RichSynthetic
from WorldBuilder.gwwb_world.atlas import build_board


def record(root, job, provider, count, *, period=500):
    now = 0
    controller = Controller(provider, root / "private", root, "e" * 32, clock=lambda: now / 1000)

    def settle():
        if controller.request:
            controller.request[1].result(timeout=360)
            controller.tick()
        if controller.error:
            raise ValueError(controller.message)

    try:
        settle()
        controller.command("claim", job)
        settle()
        controller.command("start", job)
        for tick in range(count):
            now = tick * period
            controller.tick()
            if controller.active != job:
                raise ValueError(controller.message)
        controller.command("stop")
        settle()
        if controller.jobs.get(job) != "submitted":
            raise ValueError("Incomplete recording")
    finally:
        controller.close()
    return root / "synthetic" / ("-".join(map(str, job)) + ".json")


def plan(root, jobs):
    path = root / "plan.json"
    with path.open("x", encoding="utf-8") as file:
        json.dump(dict(version=1, jobs=[dict(zip(("map_id", "category", "context", "slot"), j))
                                        for j in jobs]), file)


def build(root):
    jobs = [(16, "enemy", 1, 1), (16, "enemy", 1, 2), (12, "npc", 1, 1)]
    plan(root, jobs)
    record(root, jobs[0], RichSynthetic(), 45)
    record(root, jobs[1], RichSynthetic(), 35)
    record(root, jobs[2], Synthetic(), 3)
    output = root / "Atlas.html"
    build_board(root, "synthetic", output)
    return output


if __name__ == "__main__":
    directory = Path(__file__).resolve().parents[2] / ".local"
    directory.mkdir(exist_ok=True)
    # Keep the controller's journal on a local temporary volume, as in the
    # widget. Publish the demo plan and deposits only, never its private queue.
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        page = build(root)
        target = Path(tempfile.mkdtemp(prefix="rich-", dir=directory))
        shutil.copytree(root / "synthetic", target / "synthetic",
                        ignore=shutil.ignore_patterns("*.claim", "*.lock"))
        shutil.copyfile(root / "plan.json", target / "plan.json")
        print(shutil.copyfile(page, target / page.name))
