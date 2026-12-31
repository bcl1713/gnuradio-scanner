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
        self.config={'channels':[{'id':'a','frequency':162400000,'mode':'FM','bank':'wx','threshold':-80,'lockout':False},{'id':'b','frequency':118000000,'mode':'AM','bank':'air','lockout':False}], 'mode_thresholds':{'FM':-85,'AM':-90}, 'banks':['wx','air'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        self.c=Controller(self.rx,self.path,self.config,clock=lambda:self.now)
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
    def test_failure_stops_scanning(self):
        def fail(*args): raise RuntimeError('receiver offline')
        self.rx.tune=fail; self.c.action('scan'); self.c.tick()
        self.assertFalse(self.c.status()['scanning']); self.assertIn('receiver offline',self.c.status()['error'])

if __name__=='__main__': unittest.main()
