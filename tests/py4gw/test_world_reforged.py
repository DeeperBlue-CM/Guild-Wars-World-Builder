"""SYN-WORLD-REFORGED-01. Host doubles shaped like the Py4GW Reforged surface.

Checks the universal source against the privacy contract: the local
character is recorded, other players never are, unknown stays unknown.
"""
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools" / "py4gw"
sys.path.insert(0, str(TOOLS))
from WorldBuilder.gwwb_world.reforged_events import ReforgedEvents  # noqa: E402
from WorldBuilder.gwwb_world.world_reforged import ReforgedWorld  # noqa: E402
from WorldBuilder.gwwb_world.world_recorder import WorldRecorder  # noqa: E402
from WorldBuilder.gwwb_world.world_store import load_session  # noqa: E402

SELF, HERO, HENCH, PLAYER, NPC, FOE, MERC, CHEST, DROP = 10, 11, 12, 13, 14, 15, 16, 30, 31


def living(native, allegiance, *, login=0, player=False, hp=1.0, model=100, **extra):
    record = NS(agent_id=native, login_number=login, is_player=player, is_npc=not player,
                agent_model_type=0x3000 if player else 0x2000, allegiance=allegiance, player_number=model + native,
                hp=hp, max_hp=500, energy=0.5, max_energy=25, hp_pips=0.0, energy_regen=0.0, level=20,
                primary=0, secondary=0, owner=0, skill=0, is_casting=False, is_dead=False,
                is_moving=False, is_attacking=False, is_knocked_down=False, is_bleeding=False,
                is_crippled=False, is_poisoned=False, is_deep_wounded=False, is_conditioned=False,
                is_enchanted=False, is_hexed=False, is_weapon_spelled=False)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


class Host:
    def __init__(self):
        self.t = 0
        self.map_id = 430
        self.ready = True
        self.positions = {}
        self.livings = {
            SELF: living(SELF, 1, login=3, player=True),
            HERO: living(HERO, 1), HENCH: living(HENCH, 1), MERC: living(MERC, 1),
            PLAYER: living(PLAYER, 1, login=4, player=True),
            NPC: living(NPC, 6), FOE: living(FOE, 3, hp=0.5),
        }
        self.groups = {1: [SELF, HERO, HENCH, MERC, PLAYER], 2: [], 3: [FOE], 4: [], 5: [], 6: [NPC]}
        self.gadgets, self.items = [CHEST], [DROP]
        self.target = FOE
        self.queue = []
        self.fail = False

    # Map
    def IsMapReady(self):
        return self.ready

    def IsMapLoading(self):
        return not self.ready

    def GetMapID(self):
        return self.map_id

    def GetInstanceUptime(self):
        return 10_000 + self.t

    def GetMapName(self, map_id):
        return "Fictional Plains"

    # Arrays
    def _group(self, allegiance):
        if self.fail:
            raise RuntimeError("private host text")
        return list(self.groups[allegiance])

    def GetAllyArray(self):
        return self._group(1)

    def GetNeutralArray(self):
        return self._group(2)

    def GetEnemyArray(self):
        return self._group(3)

    def GetSpiritPetArray(self):
        return self._group(4)

    def GetMinionArray(self):
        return self._group(5)

    def GetNPCMinipetArray(self):
        return self._group(6)

    def GetGadgetArray(self):
        return list(self.gadgets)

    def GetItemArray(self):
        return list(self.items)

    # Agents
    def GetAgentByID(self, native):
        x = float(native * 10 + (self.t / 10 if native == SELF else 0))
        kind = dict(is_living_type=native in self.livings, is_gadget_type=native in self.gadgets,
                    is_item_type=native in self.items)
        return NS(agent_id=native, pos=NS(x=x, y=-5.0, zplane=0), z=0.0, rotation_angle=0.5,
                  velocity=NS(x=0.0, y=0.0), **kind)

    def GetLivingAgentByID(self, native):
        return self.livings.get(native)

    def GetModelID(self, native):
        return 900

    def GetGadgetID(self, native):
        return 77

    def GetItemAgentItemID(self, native):
        return 5

    def GetAttributes(self, native):
        return [NS(attribute_id=0, level_base=10, level=12), NS(attribute_id=3, level_base=8, level=8)]

    # Native agent module
    controlled = SELF

    def get_controlled_character_id(self):
        return self.controlled

    def get_target_id(self):
        return self.target

    # Clock and events
    def get_tick_count64(self):
        return 1_000_000 + self.t

    def is_enabled(self):
        return True

    def peek_events(self):
        return list(self.queue)


def skillbar_for(host):
    def make():
        skills = [NS(id=NS(id=100 + i), get_recharge=0 if i else 2500, adrenaline_a=0) for i in range(8)]
        return NS(agent_id=SELF, skills=skills)
    return make


def party():
    return NS(heroes=[NS(agent_id=HERO, hero_id=5), NS(agent_id=MERC, hero_id=30)],
              henchmen=[NS(agent_id=HENCH)])


def raw(tick, code, agent, value, target, magnitude=0.0):
    return (tick, code, agent, value, target, magnitude)


class WorldReforgedTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.host = Host()
        events = ReforgedEvents.from_host(self.host, self.host)
        self.world = ReforgedWorld(self.host, self.host, self.host, native_agent=self.host,
                                   skillbar=skillbar_for(self.host), party=party, events=events,
                                   item_api=NS(PyItem=lambda i: NS(model_file_id=4242)), system=self.host)
        self.recorder = WorldRecorder(self.world, self.home, clock=lambda: self.host.t / 1000)
        self.addCleanup(self.recorder.close)

    def run_until(self, end, step=500, hook=None):
        while self.host.t < end:
            self.host.t += step
            if hook:
                hook(self.host.t)
            self.recorder.tick()

    def save(self):
        self.recorder.stop()
        while self.recorder.saving is not None:
            self.recorder.saving.result(timeout=10)
            self.recorder.tick()
        self.assertIsNotNone(self.recorder.last_saved, self.recorder.message)
        return load_session(self.recorder.last_saved["path"], allow_partial=True)

    def test_records_self_and_world_never_other_players(self):
        self.recorder.start()
        self.run_until(2000)
        record, rows = self.save()
        scenes = [r for r in rows if r.get("row") not in ("span", "break")]
        kinds = {t["kind"] for s in scenes for t in s["tracks"]}
        self.assertEqual(kinds, {"self", "ally", "enemy", "npc_minipet", "gadget", "item"})
        allies = {t["profile"]["role"] for s in scenes for t in s["tracks"] if t["kind"] == "ally"}
        self.assertEqual(allies, {"hero", "henchman", "mercenary"})
        self.assertTrue(all(len([t for t in s["tracks"] if t["kind"] == "ally"]) == 3 for s in scenes))
        me = [t for t in scenes[0]["tracks"] if t["kind"] == "self"][0]
        foe = [t for t in scenes[0]["tracks"] if t["kind"] == "enemy"][0]
        self.assertEqual(me["state"]["target"], foe["id"])
        self.assertEqual(me["profile"]["skillbar"], [100 + i for i in range(8)])
        self.assertEqual(me["profile"]["attributes"], [[0, 10, 12], [3, 8, 8]])
        self.assertEqual(me["state"]["recharge"][0], 2500)
        # Profession 0 from the host is unknown, never 'no profession'.
        self.assertIsNone(foe["profile"]["primary"])
        item = [t for t in scenes[0]["tracks"] if t["kind"] == "item"][0]
        self.assertEqual(item["model"], 4242)
        self.assertIn(record["summary"]["spans"][0]["map_id"], (430,))

    def test_map_change_and_loading_break_without_link(self):
        self.recorder.start()

        def hook(t):
            if t == 1500:
                self.host.ready = False
            if t == 2500:
                self.host.ready, self.host.map_id = True, 431
        self.run_until(3500, hook=hook)
        record, rows = self.save()
        self.assertEqual([(s["map_id"], s["end"]) for s in record["summary"]["spans"]],
                         [(430, "loading"), (431, "stop")])

    def blank(self, on):
        """A host read that lists no agent at all, the controlled character included."""
        host = self.host
        if on:
            self._kept = (host.groups, host.gadgets, host.items, host.livings.pop(SELF))
            host.groups, host.gadgets, host.items = {k: [] for k in host.groups}, [], []
        else:
            host.groups, host.gadgets, host.items, host.livings[SELF] = self._kept

    def test_empty_host_read_is_skipped_and_every_track_continues(self):
        # SYN-INCOMPLETE-01: one empty read in a ready map, as seen in field recordings.
        self.recorder.start()

        def hook(t):
            if t == 1500:
                self.blank(True)
            if t == 2000:
                self.blank(False)
        self.run_until(3000, hook=hook)
        self.assertEqual(self.recorder.state()["incomplete"], 1)
        record, rows = self.save()
        self.assertEqual([s["end"] for s in record["summary"]["spans"]], ["stop"])
        scenes = [r for r in rows if r.get("row") is None]
        self.assertTrue(all(any(t["kind"] == "self" for t in s["tracks"]) for s in scenes))
        ids = [sorted(t["id"] for t in s["tracks"]) for s in scenes]
        self.assertTrue(all(i == ids[0] for i in ids), "a track was split by the empty read")
        self.assertNotIn(1500, [s["t_ms"] for s in scenes])

    def test_a_long_empty_read_ends_the_span_once(self):
        self.recorder.start()

        def hook(t):
            if t == 1500:
                self.blank(True)
            if t == 4000:
                self.blank(False)
        self.run_until(5500, hook=hook)
        self.assertGreater(self.recorder.state()["incomplete"], 1)
        record, rows = self.save()
        self.assertEqual([s["end"] for s in record["summary"]["spans"]], ["gap", "stop"])
        scenes = [r for r in rows if r.get("row") is None]
        self.assertTrue(all(any(t["kind"] == "self" for t in s["tracks"]) for s in scenes))

    def test_an_empty_read_after_loading_is_not_written(self):
        # SYN-INCOMPLETE-02: after a map load the host lists nothing and the
        # controlled character is still unknown. No empty frame is written.
        self.recorder.start()

        def hook(t):
            if t == 1500:
                self.host.ready = False
            if t == 2500:
                self.host.ready, self.host.map_id = True, 431
                self.blank(True)
                self.host.controlled = 0
            if t == 3000:
                self.blank(False)
                self.host.controlled = SELF
        self.run_until(4500, hook=hook)
        self.assertGreaterEqual(self.recorder.state()["incomplete"], 1)
        record, rows = self.save()
        self.assertEqual([(s["map_id"], s["end"]) for s in record["summary"]["spans"]],
                         [(430, "loading"), (431, "stop")])
        scenes = [r for r in rows if r.get("row") is None]
        self.assertTrue(all(any(t["kind"] == "self" for t in s["tracks"]) for s in scenes))
        self.assertTrue(any(s["span"] == 2 for s in scenes))

    def test_a_partial_read_without_the_player_after_loading_is_not_written(self):
        # SYN-INCOMPLETE-03: after a map load the host lists some agents but
        # not the player, and does not name the controlled character yet.
        self.recorder.start()

        def hook(t):
            if t == 1500:
                self.host.ready = False
            if t == 2500:
                self.host.ready, self.host.map_id = True, 431
                self._groups = self.host.groups
                self.host.groups = {k: [n for n in v if n != SELF] for k, v in self.host.groups.items()}
                self.host.controlled = 0
            if t == 3000:
                self.host.groups, self.host.controlled = self._groups, SELF
        self.run_until(4500, hook=hook)
        self.assertGreaterEqual(self.recorder.state()["incomplete"], 1)
        record, rows = self.save()
        self.assertEqual([(s["map_id"], s["end"]) for s in record["summary"]["spans"]],
                         [(430, "loading"), (431, "stop")])
        scenes = [r for r in rows if r.get("row") is None]
        self.assertTrue(all(any(t["kind"] == "self" for t in s["tracks"]) for s in scenes))
        second = [s for s in scenes if s["span"] == 2]
        self.assertTrue(second and len({len(s["tracks"]) for s in second}) == 1, "a partial crowd was written")

    def test_a_host_that_never_names_the_player_is_still_recorded(self):
        # Without a controlled character id there is no player to require.
        self.host.controlled = 0
        self.recorder.start()
        self.run_until(2000)
        self.assertEqual(self.recorder.state()["incomplete"], 0)
        _, rows = self.save()
        scenes = [r for r in rows if r.get("row") is None]
        self.assertGreater(len(scenes), 2)
        self.assertFalse(any(t["kind"] == "self" for s in scenes for t in s["tracks"]))

    def test_source_failure_is_a_break_not_a_crash(self):
        self.recorder.start()

        def hook(t):
            self.host.fail = t == 1000
        self.run_until(2500, hook=hook)
        record, _ = self.save()
        self.assertIn("source_error", [s["end"] for s in record["summary"]["spans"]])

    def test_events_bind_to_stable_tracks_and_drop_players(self):
        self.recorder.start()

        def hook(t):
            if t == 1500:
                base = 1_000_000
                self.host.queue = [raw(base + 1200, 1, FOE, 57, SELF), raw(base + 1300, 30, SELF, 0, FOE, 0.1),
                                   raw(base + 1300, 30, SELF, 0, FOE, 0.1), raw(base + 1400, 1, PLAYER, 9, FOE)]
        self.run_until(2500, hook=hook)
        _, rows = self.save()
        events = [e for r in rows if r.get("row") not in ("span", "break") for e in r["events"]]
        codes = [e["code"] for e in events]
        self.assertEqual(codes.count(30), 2)
        self.assertEqual(codes.count(1), 1)  # The other player's skill is filtered.

    def test_full_group_is_flagged_as_a_risk(self):
        """At the 300-entry cap more agents may exist: the frame says so, nothing is invented."""
        crowd = list(range(1000, 1300))
        for native in crowd:
            self.host.livings[native] = living(native, 3)
        self.recorder.start()

        def hook(t):
            self.host.groups[3] = [FOE] + crowd[:-1] if t >= 1000 else [FOE]
        self.run_until(2000, hook=hook)
        _, rows = self.save()
        scenes = [r for r in rows if r.get("row") not in ("span", "break")]
        flagged = [s["t_ms"] for s in scenes if s["risks"]["array_full"]]
        self.assertFalse(scenes[0]["risks"]["array_full"])
        self.assertEqual(flagged, [s["t_ms"] for s in scenes[1:]])
        self.assertTrue(all(len([k for k in s["tracks"] if k["kind"] == "enemy"]) == 300
                            for s in scenes if s["t_ms"] in flagged))

    def test_no_name_or_string_reaches_the_file(self):
        self.recorder.start()
        self.run_until(1500)
        self.save()
        for path in (self.home / "sessions").rglob("*"):
            if path.is_file() and path.suffix in (".json", ".gws"):
                data = path.read_bytes()
                self.assertNotIn(b"Fictional", data)
                self.assertNotIn(b"private host text", data)


if __name__ == "__main__":
    unittest.main()
