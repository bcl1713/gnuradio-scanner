import importlib.util
import pathlib
import unittest
from unittest import mock
p=pathlib.Path(__file__).resolve().parents[1]/'headphone_volume.py'
spec=importlib.util.spec_from_file_location('headphone_volume',p)
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class VolumeTests(unittest.TestCase):
    def test_requires_specific_headphones_sink_not_hdmi(self):
        self.assertTrue(m.has_headphones(' * 56. alsa_output.platform-3f00b840.mailbox.stereo-fallback [vol: 0.78]'))
        self.assertFalse(m.has_headphones(' * 45. alsa_output.platform-3f902000.hdmi.hdmi-stereo [vol: 1.00]'))
    def test_identifies_exact_live_card_and_route(self):
        objects=[{'id':9,'type':'PipeWire:Interface:Device','info':{'props':{'device.name':'alsa_card.platform-3f00b840.mailbox'},'params':{'Route':[{'index':2,'device':4,'name':'analog-output','direction':'Output','props':{'channelVolumes':[0.1,0.1]}}]}}}]
        self.assertEqual(m.find_route(objects),(9,2,4,2))
        objects[0]['info']['props']['device.name']='other'
        self.assertIsNone(m.find_route(objects))
    def test_repair_marks_only_headphone_route_saved_at_max(self):
        import json
        obj=[{'id':9,'type':'PipeWire:Interface:Device','info':{'props':{'device.name':m.CARD},'params':{'Route':[{'index':2,'device':4,'name':'analog-output','direction':'Output','props':{'channelVolumes':[0.1,0.1]}}]}}}]
        calls=[]
        def command(*args):
            calls.append(args)
            return json.dumps(obj) if args==('/usr/bin/pw-dump',) else ''
        with mock.patch.object(m,'ready',return_value=True), mock.patch.object(m,'command',side_effect=command): m.repair()
        routes=[x for x in calls if x[:2]==('/usr/bin/pw-cli','set-param')]
        self.assertEqual(len(routes),2)
        self.assertEqual(routes[-1][2:4],('9','Route'))
        route=json.loads(routes[-1][4]); self.assertEqual(route['device'],4)
        self.assertTrue(route['save']); self.assertEqual(route['props']['channelVolumes'],[1.0,1.0])
    def test_persisted_route_must_match_headphone_at_full_volume(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'.local/state/wireplumber/default-routes'; p.parent.mkdir(parents=True)
            with mock.patch.object(m.pathlib.Path,'home',return_value=pathlib.Path(d)):
                p.write_text('[default-routes]\n'+m.ROUTE_KEY+'={"mute":false,"channelVolumes":[0.064,0.064]}\n')
                self.assertFalse(m.persisted_max())
                p.write_text('[default-routes]\n'+m.ROUTE_KEY+'={"mute":false,"channelVolumes":[1.0,1.0]}\n')
                self.assertTrue(m.persisted_max())
                p.write_text('[default-routes]\n'+m.ROUTE_KEY+'={"mute":true,"channelVolumes":[1.0,1.0]}\n')
                self.assertFalse(m.persisted_max())
    def test_late_volume_reset_restarts_stability_period(self):
        now=[0]; events=[]
        def clock(): return now[0]
        def sleep(n): now[0]+=n
        def check(): return not (3 <= now[0] < 5)
        def repair(): events.append(now[0])
        self.assertTrue(m.stabilize(check,repair,stable_for=4,timeout=15,clock=clock,sleep=sleep))
        self.assertGreaterEqual(now[0],9)
        self.assertTrue(events)
    def test_deadline_is_bounded(self):
        clock=iter([0,0,1,2])
        with mock.patch.object(m.time,'monotonic',side_effect=lambda:next(clock)), mock.patch.object(m.time,'sleep'):
            self.assertFalse(m.wait_for(lambda:False,1))
if __name__=='__main__': unittest.main()
