import tempfile
import unittest
from pathlib import Path
from scanner import Controller

CONFIG={'channels':[{'id':'a','frequency':162400000,'mode':'FM','bank':'wx','lockout':False}], 'mode_thresholds':{'FM':-85,'AM':-90}, 'global_threshold':-80, 'banks':['wx'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}

class Receiver:
    def __init__(self): self.up=True; self.calls=[]
    def tune(self, channel, threshold):
        if not self.up: raise ConnectionError('offline')
        self.calls.append(channel['id'])
    def power(self):
        if not self.up: raise ConnectionError('offline')
        return -90

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'state'; self.rx=Receiver(); self.now=0
        self.controller=Controller(self.rx,self.path,CONFIG,clock=lambda:self.now)
    def test_scan_intent_survives_restart_and_receiver_outage(self):
        c=self.controller; c.action('scan',c.revision); c.tick()
        other=Controller(self.rx,self.path,CONFIG,clock=lambda:self.now)
        self.assertTrue(other.status()['scanning'])
        self.rx.up=False; other.tick(); self.assertIsNotNone(other.status()['error'])
        self.rx.up=True; self.now=6; other.tick()
        self.assertTrue(other.status()['scanning']); self.assertEqual(other.status()['channel'],'a')
    def test_new_manual_intent_overrides_pending_scan_recovery(self):
        c=self.controller; c.action('scan',c.revision); self.rx.up=False; c.tick()
        self.rx.up=True; c.select('a',c.revision); self.now=20; c.tick()
        self.assertFalse(c.status()['scanning']); self.assertEqual(c.status()['channel'],'a')
        other=Controller(self.rx,self.path,CONFIG,clock=lambda:self.now)
        self.assertFalse(other.status()['scanning']); self.assertEqual(other.status()['channel'],'a')
    def test_pending_recovery_respects_new_hold_and_stale_revision(self):
        c=self.controller; c.action('scan',c.revision); old=c.revision
        self.rx.up=False; c.tick(); self.assertNotEqual(old,c.revision)
        with self.assertRaisesRegex(ValueError,'stale'): c.action('hold',old)
        c.action('hold',c.revision)
        self.rx.up=True; self.now=20; c.tick()
        self.assertFalse(c.status()['scanning']); self.assertIsNone(c.status()['channel'])
        other=Controller(self.rx,self.path,CONFIG,clock=lambda:self.now)
        self.assertFalse(other.status()['scanning']); self.assertIsNone(other.status()['channel'])
    def test_failed_recovery_is_rate_limited(self):
        c=self.controller; c.action('scan',c.revision); self.rx.up=False; c.tick()
        revision=c.revision; self.now=4; c.tick(); self.assertEqual(revision,c.revision)
        self.now=5; c.tick(); self.assertNotEqual(revision,c.revision)
    def test_removed_manual_preset_does_not_reappear_after_restart(self):
        c=self.controller; c.select('a',c.revision)
        cfg=dict(CONFIG); cfg['channels']=[]
        c.configure(cfg,c.revision)
        cfg['channels']=[dict(CONFIG['channels'][0],label='Weather')]; c.configure(cfg,c.revision)
        other=Controller(self.rx,self.path,CONFIG,clock=lambda:self.now)
        self.assertIsNone(other.status()['channel'])
    def test_config_edit_during_manual_recovery_preserves_intent(self):
        c=self.controller; c.select('a',c.revision); self.rx.up=False; self.now=1; c.tick()
        cfg=dict(CONFIG); cfg['dwell']=1
        c.configure(cfg,c.revision); self.rx.up=True; self.now=7; c.tick()
        self.assertEqual(c.status()['channel'],'a'); self.assertFalse(c.status()['scanning'])
    def test_legacy_manual_survives_outage_config_edit_and_restart(self):
        self.controller.select('a',self.controller.revision)
        Path(str(self.path)+'.intent').unlink()
        self.rx.up=False
        legacy=Controller(self.rx,self.path,CONFIG,clock=lambda:self.now)
        cfg=dict(CONFIG); cfg['dwell']=1
        legacy.configure(cfg,legacy.revision)
        self.rx.up=True
        restored=Controller(self.rx,self.path,clock=lambda:self.now)
        self.assertEqual(restored.status()['channel'],'a')
    def test_hold_during_manual_outage_preserves_manual_intent(self):
        c=self.controller; c.select('a',c.revision); self.rx.up=False; self.now=1; c.tick()
        c.action('hold',c.revision); self.rx.up=True; self.now=7; c.tick()
        self.assertEqual(c.status()['channel'],'a'); self.assertFalse(c.status()['scanning'])
    def test_manual_intent_recovers_after_outage_on_startup(self):
        c=self.controller; c.select('a',c.revision); self.rx.up=False
        other=Controller(self.rx,self.path,CONFIG,clock=lambda:self.now)
        self.assertIsNotNone(other.status()['error']); self.rx.up=True; self.now=6; other.tick()
        self.assertEqual(other.status()['channel'],'a'); self.assertFalse(other.status()['scanning'])

if __name__=='__main__': unittest.main()
