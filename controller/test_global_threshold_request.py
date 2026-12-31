"""Regression for requested global threshold; uses isolated temporary state."""
import tempfile
import unittest
from pathlib import Path
from scanner import Controller

class Receiver:
    def __init__(self): self.tunes=[]
    def tune(self, channel, threshold): self.tunes.append((channel['id'], threshold))
    def power(self): return -120

class GlobalThresholdTests(unittest.TestCase):
    def test_saved_channel_override_cannot_override_global_for_scan_or_manual_selection(self):
        config={'channels':[{'id':'a','frequency':118000000,'mode':'AM','bank':'Legacy','lockout':False,'threshold':-46}, {'id':'b','frequency':162400000,'mode':'FM','bank':'Legacy','lockout':False}], 'mode_thresholds':{'AM':-45,'FM':-45}, 'banks':['Legacy'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        with tempfile.TemporaryDirectory() as d:
            rx=Receiver(); c=Controller(rx,Path(d)/'state.json',config)
            c.action('scan'); c.tick(); c.action('skip'); c.select('a',c.revision)
            self.assertEqual(rx.tunes,[('a',-45),('b',-45),('a',-45)])
            self.assertEqual(c.config['channels'][0]['threshold'],-46)

    def test_global_adjustment_retunes_and_preserves_legacy_overrides(self):
        config={'channels':[{'id':'a','frequency':118000000,'mode':'AM','bank':'Legacy','lockout':False,'threshold':-46}, {'id':'b','frequency':162400000,'mode':'FM','bank':'Legacy','lockout':False}], 'mode_thresholds':{'AM':-45,'FM':-44}, 'banks':['Legacy'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        with tempfile.TemporaryDirectory() as d:
            rx=Receiver(); c=Controller(rx,Path(d)/'state.json',config)
            c.action('scan'); c.tick(); revision=c.revision
            c.set_global_threshold(-43,revision)
            self.assertTrue(c.status()['scanning'])
            self.assertEqual(rx.tunes[-1],('a',-43))
            self.assertEqual(c.config['channels'][0]['threshold'],-46)
            c.action('skip'); self.assertEqual(rx.tunes[-1],('b',-43))
            self.assertEqual(Controller(Receiver(),Path(d)/'state.json').config['global_threshold'],-43)
            with self.assertRaisesRegex(ValueError,'stale'): c.set_global_threshold(-42,revision)

    def test_include_in_scan_can_enable_one_preset_in_a_disabled_bank(self):
        config={'channels':[{'id':'a','frequency':118000000,'mode':'AM','bank':'Legacy','lockout':False}, {'id':'b','frequency':119000000,'mode':'AM','bank':'Legacy','lockout':False}], 'mode_thresholds':{'AM':-45,'FM':-45}, 'banks':[], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        with tempfile.TemporaryDirectory() as d:
            c=Controller(Receiver(),Path(d)/'state.json',config)
            self.assertEqual(c.eligible(),[])
            new=c.status()['config']; new['channels'][0]['include_in_scan']=True
            c.configure(new,c.revision)
            self.assertEqual(c.eligible(),[0])
            self.assertEqual(c.config['banks'],[])
            self.assertFalse(c.config['channels'][0]['lockout'])

    def test_global_threshold_http_validates_and_guards_revision(self):
        from api import make_server
        import json, threading, urllib.request, urllib.error
        config={'channels':[], 'mode_thresholds':{'AM':-45,'FM':-45}, 'banks':[], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        with tempfile.TemporaryDirectory() as d:
            c=Controller(Receiver(),Path(d)/'state.json',config)
            server=make_server(c); thread=threading.Thread(target=server.serve_forever); thread.start()
            try:
                url='http://127.0.0.1:%d/api/threshold'%server.server_address[1]
                def post(body):
                    req=urllib.request.Request(url,json.dumps(body).encode(),{'Content-Type':'application/json'},method='POST')
                    try:
                        with urllib.request.urlopen(req) as r: return r.status
                    except urllib.error.HTTPError as e:
                        code=e.code; e.close(); return code
                revision=c.revision
                self.assertEqual(post({'revision':revision,'threshold':-44}),200)
                self.assertEqual(post({'revision':revision,'threshold':-43}),409)
                self.assertEqual(post({'revision':c.revision,'threshold':True}),400)
                self.assertEqual(c.config['global_threshold'],-44)
            finally:
                server.shutdown(); thread.join(); server.server_close()

    def test_edit_of_unrelated_preset_preserves_manual_selection(self):
        config={'channels':[{'id':'a','frequency':118000000,'mode':'AM','bank':'Legacy','lockout':False}, {'id':'b','frequency':119000000,'mode':'AM','bank':'Legacy','lockout':False}], 'mode_thresholds':{'AM':-45,'FM':-45}, 'banks':['Legacy'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        with tempfile.TemporaryDirectory() as d:
            c=Controller(Receiver(),Path(d)/'state.json',config)
            c.select('a',c.revision); new=c.status()['config']; new['channels'][1]['label']='changed'
            c.configure(new,c.revision)
            self.assertEqual(c.status()['channel'],'a')
            self.assertFalse(c.status()['scanning'])
            self.assertEqual(Controller(Receiver(),Path(d)/'state.json').status()['channel'],'a')

    def test_user_action_invalidates_stale_mutation_revision(self):
        config={'channels':[{'id':'a','frequency':118000000,'mode':'AM','bank':'Legacy','lockout':False}], 'mode_thresholds':{'AM':-45,'FM':-45}, 'banks':['Legacy'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        with tempfile.TemporaryDirectory() as d:
            c=Controller(Receiver(),Path(d)/'state.json',config)
            revision=c.revision
            c.select('a',revision)
            with self.assertRaisesRegex(ValueError,'stale'): c.action('scan',revision)
            self.assertEqual(c.status()['channel'],'a')
            self.assertFalse(c.status()['scanning'])

    def test_http_rejects_blank_edited_preset_name_without_changing_state(self):
        from api import make_server
        import json, threading, urllib.request, urllib.error
        config={'channels':[{'id':'a','label':'Valid','frequency':118000000,'mode':'AM','bank':'Legacy','lockout':False}], 'mode_thresholds':{'AM':-45,'FM':-45}, 'banks':['Legacy'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        with tempfile.TemporaryDirectory() as d:
            c=Controller(Receiver(),Path(d)/'state.json',config); bad=c.status()['config']; bad['channels'][0]['label']='  '
            server=make_server(c); thread=threading.Thread(target=server.serve_forever); thread.start()
            try:
                url='http://127.0.0.1:%d/api/config'%server.server_address[1]
                req=urllib.request.Request(url,json.dumps({'revision':c.revision,'config':bad}).encode(),{'Content-Type':'application/json'},method='PUT')
                with self.assertRaises(urllib.error.HTTPError) as err: urllib.request.urlopen(req)
                self.assertEqual(err.exception.code,400); err.exception.close()
                self.assertEqual(c.config['channels'][0]['label'],'Valid')
            finally:
                server.shutdown(); thread.join(); server.server_close()

    def test_api_rejects_invalid_preset_edits_without_mutating_config(self):
        from api import make_server
        import copy, json, threading, urllib.request, urllib.error
        config={'channels':[{'id':'a','label':'Valid','frequency':118000000,'mode':'AM','bank':'Legacy','lockout':False}], 'mode_thresholds':{'AM':-45,'FM':-45}, 'banks':['Legacy'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        with tempfile.TemporaryDirectory() as d:
            c=Controller(Receiver(),Path(d)/'state.json',config); original=c.status()['config']
            server=make_server(c); thread=threading.Thread(target=server.serve_forever); thread.start()
            try:
                url='http://127.0.0.1:%d/api/config'%server.server_address[1]
                for key,value in [('frequency',True),('frequency',1700000001),('mode','SSB'),('include_in_scan','yes'),('lockout',0),('label','')]:
                    bad=copy.deepcopy(original); bad['channels'][0][key]=value
                    req=urllib.request.Request(url,json.dumps({'revision':c.revision,'config':bad}).encode(),{'Content-Type':'application/json'},method='PUT')
                    with self.subTest(key=key,value=value):
                        with self.assertRaises(urllib.error.HTTPError) as err: urllib.request.urlopen(req)
                        self.assertEqual(err.exception.code,400); err.exception.close()
                        self.assertEqual(c.status()['config'],original)
                bad=copy.deepcopy(original); bad['channels'].append(copy.deepcopy(bad['channels'][0]))
                req=urllib.request.Request(url,json.dumps({'revision':c.revision,'config':bad}).encode(),{'Content-Type':'application/json'},method='PUT')
                with self.assertRaises(urllib.error.HTTPError) as err: urllib.request.urlopen(req)
                self.assertEqual(err.exception.code,400); err.exception.close()
            finally:
                server.shutdown(); thread.join(); server.server_close()

    def test_failed_edit_does_not_erase_manual_selection_file(self):
        from unittest.mock import patch
        config={'channels':[{'id':'a','label':'Valid','frequency':118000000,'mode':'AM','bank':'Legacy','lockout':False}], 'mode_thresholds':{'AM':-45,'FM':-45}, 'banks':['Legacy'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'state.json'; c=Controller(Receiver(),path,config)
            c.configure(c.status()['config'],c.revision); c.select('a',c.revision)
            selection=Path(str(path)+'.selection'); before=selection.read_bytes()
            changed=c.status()['config']; changed['channels'][0]['frequency']=119000000
            with patch('scanner.os.replace',side_effect=OSError('disk failed')):
                with self.assertRaises(OSError): c.configure(changed,c.revision)
            self.assertEqual(selection.read_bytes(),before)
            self.assertEqual(c.status()['channel'],'a')
            self.assertEqual(Controller(Receiver(),path).status()['channel'],'a')

if __name__ == '__main__': unittest.main()
