"""SYN-PACED-G-01. Exercise the packaged widget against 100 synthetic NPCs at wall pace."""
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter, sleep
from types import SimpleNamespace as NS
from unittest.mock import patch
from zipfile import ZipFile

from test_package import load
from test_rich_reforged import base, living
from test_widget import FOLDER, fake_library

sys.path.insert(0, str(FOLDER.parent))
import package_pilot
import pilot


def run(root):
    host = fake_library()
    people = {i: living(i, allegiance=1, weapon_item_type=27, weapon_item_id=i+1000)
              for i in range(1, 101)}
    clock = [0]
    host.AgentArray = NS(GetAllyArray=lambda: list(people), GetNPCMinipetArray=lambda: [])
    host.Agent.GetAgentByID = base
    host.Agent.GetLivingAgentByID = people.get
    host.Agent.GetEncNameByID = lambda k: [k, 3, 0, 0]
    host.PyItem = NS(PyItem=lambda i: NS(
        item_id=i, agent_item_id=i, item_type=NS(ToInt=lambda: 27), equipped=1,
        is_inventory_item=False, is_storage_item=False, is_offered_in_trade=False,
        model_file_id=7100+i))
    host.PySystem = NS(get_tick_count64=lambda: 100000 + clock[0])
    host.PyAgentEvents = NS(is_enabled=lambda: True, peek_events=lambda: [])
    host.Skill = NS(GetID={"Blind": 479, "Burning": 480, "Disease": 483,
                          "Dazed": 485, "Weakness": 486, "Cracked_Armor": 2077}.get)
    host.Effects = NS(GetEffects=lambda n: [NS(skill_id=480)] if n <= 6 and clock[0] < 5000 else [])
    sys.modules["Py4GWCoreLib"] = host
    sys.modules["Py4GWCoreLib.native_src.internals.string_table"] = NS(
        _decode_codepoints_segment=lambda words: "Fictif " + str(words[0]))
    home = root / "GWWB"
    board = home / "plans" / pilot.SOURCE
    board.parent.mkdir(parents=True)
    pilot.prepare(board, [12], local_names=True)
    (home / "settings.json").write_bytes((board / "settings.example.json").read_bytes())
    with ZipFile(BytesIO(package_pilot.build())) as kit:
        kit.extractall(root / "kit")
    widget = load("rehearsal", root / "kit/Widgets/WorldBuilder/GWWB.py")
    widget.on_enable()
    job = (12, "npc", 1, 1)
    times = []
    try:
        controller = widget._app.controller

        def drain():
            while controller.request:
                controller.request[1].result(timeout=30)
                widget.update()
                assert not controller.error

        drain()
        controller.command("claim", job)
        drain()
        controller.command("start", job)
        start = perf_counter()
        for i in range(71):
            sleep(max(0, start + i * 0.51 - perf_counter()))
            clock[0] = int((perf_counter() - start) * 1000)
            if i == 30:
                people[1].weapon_item_id = 2500
            before = perf_counter()
            widget.update()
            times.append((perf_counter() - before)*1000)
            assert controller.active == job and not controller.error
        controller.command("stop")
        drain()
        assert controller.jobs[job] == "submitted"
        controller.command("atlas")
        drain()
        page = (controller.directory / "Atlas.html").read_text(encoding="utf-8")
        payload = json.loads(page.split('<script id="data" type="application/json">')[1].split("</script>")[0])
        assert len(payload["private_names"][payload["digests"][0]]) == 100
        assert b"Fictif" not in next((board / pilot.SOURCE).glob("*.gws")).read_bytes()
        row = pilot.report(board)["missions"][0]
        assert row["status"] == "verified" and row["named_revisions"] == 101
        assert row["slot_revisions"]["weapon"] == 101 and row["positive_observations"]["burning"] > 0
        assert row["samples"] == controller.last_write["durable"]
        assert row["observations"] == 100*row["samples"]
        print(json.dumps(dict(samples=row["samples"], duration_ms=row["duration_ms"],
                              observations=row["observations"], revisions=row["named_revisions"],
                              burning=row["positive_observations"]["burning"],
                              max_interval_ms=row["max_interval_ms"], peak_ms=round(max(times), 3),
                              over_period=sum(t > 500 for t in times), writer=controller.last_write)))
    finally:
        widget.on_disable()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp), patch.dict(sys.modules):
        run(Path(tmp))
