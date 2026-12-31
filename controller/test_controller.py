import tempfile
import unittest
from pathlib import Path
from scanner import Controller

class Receiver:
    def __init__(self): self.calls=[]; self.value=-120
    def tune(self, channel, threshold): self.calls.append(('tune', channel['id'], threshold))
    def power(self): self.calls.append(('power',)); return self.value

class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'settings.json'; self.rx=Receiver(); self.now=0
        self.config={'channels':[{'id':'a','frequency':162400000,'mode':'FM','bank':'wx','threshold':-80,'lockout':False},{'id':'b','frequency':118000000,'mode':'AM','bank':'air','lockout':False}], 'mode_thresholds':{'FM':-85,'AM':-90}, 'global_threshold':-80, 'banks':['wx','air'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        self.c=Controller(self.rx,self.path,self.config,clock=lambda:self.now)
    def test_stream_generation(self):
        self.rx.generation = 2**60
        self.c.select('a',self.c.revision)
        self.assertIsNone(self.c.stream_generation())
        self.now=.3
        self.assertEqual(self.c.stream_generation(),str(2**60))
        self.assertEqual(self.c.status()['spectrum_generation'],str(2**60))
        self.c.error='lost'
        self.assertIsNone(self.c.stream_generation())

    def test_spectrum_expires_and_blanks(self):
        self.c.select('a', self.c.revision)
        self.rx.audio_spectrum = dict(at=.25, id=3, silent=True, bins=[])
        self.now=.25
        self.c.tick()
        self.assertEqual(self.c.status().get('audio_spectrum'), self.rx.audio_spectrum)
        self.now=1
        self.assertIsNone(self.c.status()['audio_spectrum'])
        self.rx.audio_spectrum['at']=1
        self.c.select('b', self.c.revision)
        self.assertIsNone(self.c.status()['audio_spectrum'])

    def test_threshold_save_failure_restores_receiver_and_original_config(self):
        from unittest.mock import patch
        self.c.select('a', self.c.revision)
        with patch('scanner.os.replace', side_effect=OSError('disk failure')):
            with self.assertRaisesRegex(OSError,'disk failure'):
                self.c.set_global_threshold(-79,self.c.revision)
        self.assertEqual(self.rx.calls[-2:], [('tune','a',-79),('tune','a',-80)])
        self.assertEqual(self.c.config['channels'][0]['threshold'],-80)
        self.assertEqual(self.c.status()['channel'],'a')

    def test_threshold_adjustment_rejects_stale_action(self):
        self.c.action('scan'); self.c.tick(); revision=self.c.revision
        self.c.action('skip')
        with self.assertRaisesRegex(ValueError,'stale'):
            self.c.set_global_threshold(-79,revision)
        self.assertEqual(self.c.status()['channel'],'b')
        self.assertEqual(self.c.config['channels'][0]['threshold'],-80)
        self.assertFalse(self.path.exists())

    def test_threshold_adjustment_keeps_scanning_and_persists_global(self):
        self.c.action('scan'); self.c.tick()
        revision=self.c.revision
        self.c.set_global_threshold(-79, revision)
        s=self.c.status()
        self.assertTrue(s['scanning']); self.assertEqual(s['channel'],'a')
        self.assertEqual(s['config']['channels'][0]['threshold'],-80)
        self.assertEqual(s['config']['global_threshold'],-79)
        self.assertNotIn('threshold',s['config']['channels'][1])
        self.assertEqual(self.rx.calls[-1],('tune','a',-79))
        self.assertEqual(Controller(Receiver(),self.path).config['global_threshold'],-79)
        with self.assertRaisesRegex(ValueError,'stale'): self.c.set_global_threshold(-78,revision)

    def test_start_scan_clears_manual_channel_power_before_first_tune(self):
        self.c.select('a',self.c.revision); self.now=1; self.c.tick()
        self.assertEqual(self.c.status()['signal'],-120)
        self.c.action('scan',self.c.revision)
        status=self.c.status()
        self.assertIsNone(status['channel'])
        self.assertIsNone(status['signal'])
        self.assertTrue(status['scanning'])

    def test_retune_blanks_old_power_and_first_signal_starts_hold(self):
        self.c.action('scan'); self.c.tick(); self.assertEqual(self.rx.calls,[('tune','a',-80)])
        self.now=.249; self.c.tick(); self.assertEqual(len(self.rx.calls),1)
        self.now=.25; self.rx.value=-70; self.c.tick(); self.assertTrue(self.c.status()['signal_hold'])
        self.now=2; self.rx.value=-120; self.c.tick(); self.assertEqual(self.c.status()['channel'],'a')
        self.now=60.25; self.c.tick(); self.assertEqual(self.c.status()['channel'],'b')
    def test_skip_and_persistence(self):
        self.c.action('scan'); self.c.tick(); self.c.action('skip'); self.assertEqual(self.c.status()['channel'],'b')
        rev=self.c.status()['revision']; cfg=self.config.copy(); cfg['banks']=['wx']; self.c.configure(cfg,rev)
        loaded=Controller(Receiver(),self.path,None,clock=lambda:0)
        self.assertEqual(loaded.status()['config']['banks'],['wx'])
        with self.assertRaises(ValueError): self.c.configure(cfg,rev)
    def test_lockout_and_bank_disable_are_persisted_while_scanning(self):
        self.c.action('scan'); self.c.tick()
        cfg=self.config.copy(); cfg['channels']=[dict(ch) for ch in cfg['channels']]; cfg['channels'][0]['lockout']=True; cfg['banks']=['wx']
        self.c.configure(cfg,self.c.status()['revision'])
        self.assertFalse(self.c.status()['scanning'])
        self.assertTrue(Controller(Receiver(),self.path,None).status()['config']['channels'][0]['lockout'])
    def test_manual_hold_reports_fresh_power_without_advancing(self):
        self.c.select('a',self.c.revision)
        self.now=.249; self.c.tick(); self.assertIsNone(self.c.status()['signal'])
        self.now=.25; self.rx.value=-70; self.c.tick()
        self.assertEqual(self.c.status()['signal'],-70)
        self.now=10; self.rx.value=-91; self.c.tick()
        self.assertEqual(self.c.status()['signal'],-91)
        self.assertEqual(self.c.status()['channel'],'a')
        self.assertFalse(self.c.status()['scanning'])
        self.assertEqual([call for call in self.rx.calls if call[0]=='tune'],[('tune','a',-80)])

    def test_manual_selection_restored_on_restart_without_scan(self):
        self.c.configure(self.config,self.c.revision)
        self.c.select('a',self.c.revision)
        restored_rx=Receiver()
        restored=Controller(restored_rx,self.path,clock=lambda:0)
        self.assertEqual(restored.status()['channel'],'a')
        self.assertFalse(restored.status()['scanning'])
        self.assertEqual(restored_rx.calls,[('tune','a',-80)])

    def test_hold_receiver_failure_clears_signal_and_selection(self):
        self.c.select('a',self.c.revision); self.now=1; self.c.tick()
        self.assertEqual(self.c.status()['signal'],-120)
        def offline(): raise RuntimeError('receiver offline')
        self.rx.power=offline; self.c.tick()
        status=self.c.status()
        self.assertIsNone(status['signal']); self.assertIsNone(status['channel'])
        self.assertFalse(status['scanning']); self.assertIn('receiver offline',status['error'])

    def test_stale_power_is_not_displayed_in_hold(self):
        self.c.select('a',self.c.revision); self.now=1; self.c.tick()
        self.rx.value=None; self.now=1.1; self.c.tick()
        self.assertEqual(self.c.status()['signal'],-120)
        self.now=1.21; self.c.tick()
        self.assertIsNone(self.c.status()['signal'])
        self.assertEqual(self.c.status()['channel'],'a')

    def test_failure_stops_scanning(self):
        def fail(*args): raise RuntimeError('receiver offline')
        self.rx.tune=fail; self.c.action('scan'); self.c.tick()
        self.assertFalse(self.c.status()['scanning']); self.assertIn('receiver offline',self.c.status()['error'])

if __name__=='__main__': unittest.main()