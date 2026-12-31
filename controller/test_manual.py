import tempfile
import unittest
from pathlib import Path
from scanner import Controller
from test_controller import Receiver

class ManualTests(unittest.TestCase):
    def test_legacy_manual_only_preserved(self):
        from scanner import migrate_legacy
        config=migrate_legacy([{'name':'NOAA','frequency':162400000,'mode':'FM','scan':False}])
        self.assertTrue(config['channels'][0]['lockout'])
        self.assertEqual(config['channels'][0]['label'],'NOAA')
        with tempfile.TemporaryDirectory() as d:
            rx=Receiver(); c=Controller(rx,Path(d)/'state',config)
            c.select(config['channels'][0]['id'],c.revision)
            self.assertEqual(c.status()['channel'],config['channels'][0]['id'])

    def test_manual_selection_of_locked_out_channel_with_revision(self):
        with tempfile.TemporaryDirectory() as d:
            config={'channels':[{'id':'wx','frequency':162400000,'mode':'FM','bank':'weather','lockout':True}], 'mode_thresholds':{'FM':-85,'AM':-90}, 'banks':[], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
            rx=Receiver(); c=Controller(rx,Path(d)/'settings.json',config)
            c.select('wx',c.revision)
            self.assertEqual(rx.calls,[('tune','wx',-90)])
            self.assertEqual(c.status()['channel'],'wx')
            self.assertFalse(c.status()['scanning'])
            with self.assertRaisesRegex(ValueError,'stale revision'): c.select('wx','old')
