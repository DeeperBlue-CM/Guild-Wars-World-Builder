"""SYN-VIEW-01-v1: render synthetic states through the PyImGui call surface."""

import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "py4gw" / "WorldBuilder"))
from gwwb_world.view import View


JOB = (12, "npc", 1, 1)


class FakeUI:
    def __init__(self, click=None, selection=None, visible=True, width=260):
        self.click = click
        self.selection = selection or {}
        self.visible = visible
        self.width = width
        self.windows = []
        self.lines = []
        self.buttons = []
        self.progress = []
        self.joins = 0

    def begin(self, name):
        self.windows.append("begin")
        return self.visible

    def end(self):
        self.windows.append("end")

    def get_content_region_avail(self):
        return self.width, 420

    def text(self, value):
        self.lines.append(value)

    text_wrapped = text

    def text_colored(self, color, value):
        self.text(value)

    def same_line(self):
        self.joins += 1

    def spacing(self):
        pass

    def separator(self):
        pass

    def button(self, label):
        key = label.split("##")[1]
        self.buttons.append(key)
        return key == self.click

    def combo(self, label, index, options):
        override = self.selection.get(label.split("##")[1])
        return options.index(override) if override else index

    def progress_bar(self, fraction, width, height, overlay):
        self.progress.append(fraction)


class ViewTests(unittest.TestCase):
    def setUp(self):
        self.view = View()
        self.state = dict(source="synthetic", shared=False, jobs={JOB: "open"},
                          current_map=None, active=None, samples=0, observations=0,
                          elapsed_ms=0, pending=None, message="", error=False)

    def frame(self, expected=None, **options):
        ui = FakeUI(**options)
        before = copy.deepcopy(self.state)
        self.assertEqual(self.view.draw(ui, self.state), expected)
        self.assertEqual(before, self.state)
        self.assertEqual(ui.windows, ["begin", "end"])
        self.assertEqual(len(set(ui.buttons)), len(ui.buttons))
        return ui

    def test_profile_detail_only_discloses_counts_and_separates_evidence(self):
        detail = dict(total=3, named=2, resolved=None, main=1, other=0, age_ms=1500,
                      current=frozenset(["burning"]), seen=frozenset(["burning", "weakness"]))
        self.state.update(active=JOB, source="py4gw-reforged", profile_detail=detail, observations=3)
        self.assertNotIn("Libellés locaux désactivés", self.frame().lines)
        ui = self.frame(click="profile-detail", width=192)
        self.assertIn("Libellés locaux désactivés", ui.lines)
        self.assertIn("Attestées au dernier relevé · brûlure", ui.lines)
        self.assertIn("Attestées plus tôt seulement · faiblesse", ui.lines)
        self.assertIn("Sans preuve sur cette visite · aveuglement, armure brisée, stupeur, maladie", ui.lines)
        self.assertIn("stop", ui.buttons)
        detail.update(total=0, age_ms=None, current=frozenset())
        self.assertIn("Aucun PNJ retenu au dernier relevé. Visibilité inconnue.", self.frame().lines)
        self.assertNotIn("Attestées plus tôt seulement · brûlure, faiblesse",
                         self.frame(click="profile-detail").lines)

    def test_collapsed_window_and_failed_host_call_are_balanced(self):
        ui = self.frame(visible=False, click="refresh")
        self.assertEqual(ui.lines + ui.buttons, [])
        ui = FakeUI()
        ui.get_content_region_avail = lambda: 1 / 0
        with self.assertRaises(ZeroDivisionError):
            self.view.draw(ui, self.state)
        self.assertEqual(ui.windows, ["begin", "end"])

    def test_empty_plan_and_error_allow_refresh_without_progress(self):
        self.state.update(jobs={}, error=True, message="Échec du chargement. " * 20)
        ui = self.frame(("refresh", None), click="refresh")
        self.assertIn("Erreur", ui.lines)
        self.assertIn(self.state["message"], ui.lines)
        self.assertEqual(ui.progress, [])
        self.assertEqual(ui.buttons, ["refresh"])

    def test_recovery_and_conflicts_survive_refresh_without_inflating_submissions(self):
        self.state.update(recovered=1, damaged_journals=2, conflicts=3, damaged_pending=4)
        ui = self.frame(("refresh", None), click="refresh")
        lines = " ".join(ui.lines)
        for message in ("récupérées au démarrage · 1", "incomplets à vérifier · 2",
                        "mises à part · 3", "invalides ignorés · 4", "Dépôts  0 / 1"):
            self.assertIn(message, lines)

    def test_reservation_and_simulated_start_on_any_map(self):
        ui = self.frame(("claim", JOB), click="claim-12-npc-1-1", selection={"status": "Libres"})
        self.assertIn("Simulation", ui.lines)
        self.assertIn("Dépôt local", ui.lines)
        self.assertIn("PNJ et miniatures", " ".join(ui.lines))
        self.state.update(jobs={JOB: "mine"}, current_map=1)
        self.frame(("start", JOB), click="start-12-npc-1-1")
        self.frame(("release", JOB), click="release-12-npc-1-1")

    def test_distinguishes_slow_callback_and_disk_without_paths(self):
        self.state.update(slowest_sample=dict(wall_ns=610000000, cpu_ns=20000000,
                                             phase="lecture de la source"),
                          slowest_write=dict(wall_ns=9805000000, cpu_ns=1000000, rotation=True))
        lines = " ".join(self.frame().lines)
        self.assertIn("610 ms (lecture de la source, CPU 20 ms)", lines)
        self.assertIn("9805 ms (rotation, CPU 1 ms)", lines)

    def test_host_map_unknown_or_different_blocks_start(self):
        self.state.update(source="py4gw-reforged", jobs={JOB: "mine"}, shared=True)
        ui = self.frame(click="start-12-npc-1-1")
        self.assertIn("Dépôt partagé", ui.lines)
        self.assertIn("Carte actuelle inconnue", ui.lines)
        self.assertNotIn("miniatures", " ".join(ui.lines))
        self.state["current_map"] = 1
        self.frame(click="start-12-npc-1-1")
        self.state["current_map"] = 12
        self.frame(("start", JOB), click="start-12-npc-1-1")

    def test_busy_and_submitted_have_no_job_actions(self):
        self.state["jobs"] = {JOB: "busy", (21, "dialogue", 1, 1): "submitted"}
        ui = self.frame()
        self.assertEqual(ui.progress, [0.5])
        self.assertEqual(ui.buttons, ["refresh"])
        self.assertIn("Réservée", ui.lines)
        self.assertIn("Déposée", ui.lines)
        ui = self.frame(selection={"status": "Déposées"})
        self.assertNotIn("Réservée", ui.lines)
        self.assertEqual(ui.progress, [0.5])

    def test_no_observation_permits_only_cancel_even_after_sampling(self):
        self.state.update(active=JOB, samples=3, elapsed_ms=65322)
        ui = self.frame(("cancel", None), click="cancel")
        self.assertEqual(ui.buttons, ["cancel"])
        self.assertIn("Durée  01:05", ui.lines)
        self.state["observations"] = 1
        ui = self.frame(("stop", None), click="stop")
        self.assertEqual(ui.buttons, ["stop"])

    def test_volume_warning_at_eighty_percent_keeps_manual_stop(self):
        self.state.update(active=JOB, samples=3, observations=4, sample_bytes=799, sample_budget=1000)
        ui = self.frame()
        self.assertEqual(ui.progress, [0.799])
        self.assertNotIn("Limite de taille proche", ui.lines)
        self.state.update(sample_bytes=800)
        ui = self.frame(("stop", None), click="stop")
        self.assertEqual(ui.progress, [0.8])
        self.assertIn("Limite de taille proche", ui.lines)
        self.assertEqual(ui.buttons, ["stop"])

    def test_pending_allows_retry_only(self):
        self.state.update(pending=JOB, message="Dépôt interrompu", error=True)
        ui = self.frame(("retry", None), click="retry")
        self.assertEqual(ui.buttons, ["retry"])
        self.assertIn(self.state["message"], ui.lines)

    def test_map_filter_tracks_id_across_refresh_and_recovers_on_removal(self):
        self.state["jobs"][(24, "gadget", 2, 1)] = "open"
        self.frame(selection={"map": "24"})
        del self.state["jobs"][JOB]
        self.state["jobs"][(48, "npc", 1, 2)] = "open"
        ui = self.frame()
        self.assertIn("claim-24-gadget-2-1", ui.buttons)
        self.assertNotIn("claim-48-npc-1-2", ui.buttons)
        del self.state["jobs"][(24, "gadget", 2, 1)]
        self.assertIn("claim-48-npc-1-2", self.frame().buttons)

    def test_reset_filters_when_no_matching_rows(self):
        ui = self.frame(selection={"status": "Mes visites"}, click="reset")
        self.assertIn("Aucune visite pour ces filtres.", ui.lines)
        self.assertIn("claim-12-npc-1-1", self.frame().buttons)

    def test_page_navigation_and_reflow_preserve_button_identity(self):
        self.state["jobs"] = {(12, "npc", 1, slot): "open" for slot in range(1, 10)}
        narrow = self.frame(width=195)
        wide = self.frame(width=520)
        self.assertEqual(narrow.buttons, wide.buttons)
        self.assertEqual(narrow.joins, 0)
        self.assertGreater(wide.joins, 0)
        self.frame(click="next")
        self.frame(click="next")
        self.assertIn("claim-12-npc-1-9", self.frame().buttons)
        self.frame(click="prev")
        self.assertIn("claim-12-npc-1-5", self.frame().buttons)
        self.state["jobs"] = {JOB: "open"}
        self.assertIn("claim-12-npc-1-1", self.frame().buttons)
