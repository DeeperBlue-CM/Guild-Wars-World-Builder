"""SYN-MODE-SWITCH: never start on a mode change, never promote a synthetic file."""
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch
from test_widget import create, fake_library, settle, FakeUI, JOB

class SwitchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.real=self.home/'plans'/'py4gw-reforged'
        self.real.mkdir(parents=True)
        self.plan=self.real/'plan.json'
        self.plan.write_text(json.dumps(dict(version=1,jobs=[
            dict(map_id=m,category=c,context=ctx,slot=1)
            for m in [12,13] for c in ['npc','enemy'] for ctx in (1,2)])))
        self.host=fake_library()
        p=patch.dict(sys.modules,Py4GWCoreLib=self.host)
        p.start()
        self.addCleanup(p.stop)

    def start(self):
        app=create(self.home)
        self.addCleanup(lambda:app.controller.close())
        settle(app)
        return app

    def click(self,app,key):
        ui=FakeUI(click=key)
        ui.set_next_window_size=lambda *args:None
        app.draw(ui)
        self.assertIn(key,ui.buttons)
        app.update()
        return ui

    def test_explicit_real_then_record_and_stop(self):
        app=self.start()
        old=app.controller
        self.assertEqual(len(old.jobs),5)
        self.click(app,"real-local")
        settle(app)
        self.assertTrue(old.closed)
        self.assertEqual(app.snapshot['source'],'py4gw-reforged')
        self.assertEqual(len(app.snapshot['jobs']),8)
        self.assertIsNone(app.snapshot['active'])
        self.assertFalse((self.home/'settings.json').exists())
        self.click(app,'record-npc')
        settle(app)
        self.assertEqual(app.snapshot['active'],JOB)
        app.update()
        self.assertGreater(app.snapshot['observations'],0)
        self.click(app,'stop')
        while app.controller.request: settle(app)
        self.assertEqual(app.controller.jobs[JOB],"submitted")
        self.assertEqual(len(list((self.real/'py4gw-reforged').glob('*.json'))),1)
        self.assertFalse(list((old.root/'synthetic').glob('*.json')))

    def status(self):
        return json.loads((self.home/'widget-status.json').read_text())['state']

    def test_no_plan_explicit_pilot(self):
        self.plan.unlink()
        self.real.rmdir()
        self.real.parent.rmdir()
        app=self.start()
        self.assertFalse(self.plan.exists())
        self.click(app,'real-local')
        settle(app)
        self.assertEqual(self.status(),'real_pilot')
        self.assertEqual(app.snapshot['source'],'py4gw-reforged')
        self.assertEqual(set(app.controller.jobs), {
            (m,c,n,1) for m in [280,430] for n in (1,2) for c in ('npc','enemy')})
        self.assertFalse(app.controller.shared)
        self.assertFalse(app.controller.provider.local_names)
        self.assertIsNone(app.controller.active)
        self.assertFalse((self.home/'settings.json').exists())

    def test_missing_plan_with_existing_data_does_not_reset(self):
        self.plan.unlink()
        (self.real/'py4gw-reforged').mkdir()
        app=self.start()
        self.click(app,'real-local')
        self.assertTrue(app.snapshot['error'])
        self.assertEqual(app.snapshot['source'],'synthetic')
        self.assertIsNone(app.snapshot['active'])
        self.assertFalse(self.plan.exists())
        self.assertEqual(self.status(),'plan_invalid')

    def test_corrupt_plan_is_never_replaced(self):
        self.plan.write_bytes(b'PRIVATE_INVALID')
        app=self.start()
        self.click(app,'real-local')
        self.assertEqual(self.status(),'plan_invalid')
        self.assertEqual(self.plan.read_bytes(),b'PRIVATE_INVALID')
        self.assertEqual(app.controller.source,'synthetic')

    def test_denied_plan_never_publishes_or_leaks_exception(self):
        app=self.start()
        with patch("gwwb_world._plan",side_effect=PermissionError('PRIVATE_ERROR')):
            self.click(app,'real-local')
        self.assertEqual(self.status(),'plan_access')
        self.assertNotIn('PRIVATE_ERROR',app.controller.message)
        self.assertEqual(app.controller.source,'synthetic')

    def test_host_exception_cannot_look_like_a_plan_error(self):
        app=self.start()
        with patch("gwwb_world.rich_reforged.RichReforged",side_effect=RuntimeError('PRIVATE')):
            self.click(app,'real-local')
        self.assertEqual(self.status(),'provider_runtime')
        self.assertNotIn('PRIVATE',app.controller.message)
        self.assertEqual(app.controller.source,'synthetic')

    def test_direct_config_and_wrong_map(self):
        (self.home/'settings.json').write_text(json.dumps(dict(source='py4gw-reforged',team_folder=None)))
        app=self.start()
        self.assertEqual(app.snapshot['source'],'py4gw-reforged')
        self.host.Map.GetMapID=lambda:13
        self.click(app,'record-npc')
        self.assertIsNone(app.controller.active)
        self.assertIsNone(app.controller.request)
        self.assertEqual(app.controller.jobs[JOB],"open")

    def test_existing_settings_not_misclassified_by_exists(self):
        p=self.home/'settings.json'
        p.write_text(json.dumps(dict(source='py4gw-reforged',team_folder=None)))
        exists=Path.exists
        with patch.object(Path,'exists',lambda self:False if self==p else exists(self)):
            app=self.start()
        self.assertEqual(app.snapshot['source'],'py4gw-reforged')
        self.assertFalse((self.home/'plans'/'synthetic').exists())

    def test_changing_maps_while_waiting_does_not_start(self):
        app=self.start()
        self.click(app,'real-local')
        settle(app)
        self.click(app,'record-enemy')
        self.host.Map.GetMapID=lambda:13
        settle(app)
        self.assertIsNone(app.controller.active)
        self.assertIsNone(app.start_after_claim)
        self.host.Map.GetMapID=lambda:12
        app.update()
        self.assertIsNone(app.controller.active)

    def test_unavailable_host_does_not_claim(self):
        app=self.start()
        with patch.dict(sys.modules,Py4GWCoreLib=None):
            self.click(app,"real-local")
        self.assertEqual(self.status(),'host_import')
        self.assertEqual(app.controller.source,"synthetic")
        self.assertIsNone(app.controller.active)
        self.assertTrue(app.controller.error)
        self.assertFalse((self.real/'py4gw-reforged').exists())
