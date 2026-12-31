import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from scanner import Controller
from api import make_server
from test_controller import Receiver

class HttpTests(unittest.TestCase):
    def test_spectrum_filter(self):
        from api import fresh_frame
        packet = ['17', 2.0, 18, [-60]*160]
        self.assertTrue(fresh_frame(packet,'17',2.1,160))
        self.assertFalse(fresh_frame(packet,'17',2.1,133))
        self.assertFalse(fresh_frame(packet,'18',2.1,160))
        self.assertFalse(fresh_frame(packet,'17',3,160))
        self.assertFalse(fresh_frame(None,None,2.1,160))

    def test_explicit_bind_accepts_exact_host_and_origin(self):
        with tempfile.TemporaryDirectory() as d:
            config={'channels':[{'id':'a','frequency':162400000,'mode':'FM','bank':'wx','lockout':True}], 'mode_thresholds':{'AM':-90,'FM':-80}, 'banks':[], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
            c=Controller(Receiver(),Path(d)/'config.json',config)
            server=make_server(c,('127.0.0.2',0)); t=threading.Thread(target=server.serve_forever); t.start()
            self.addCleanup(t.join); self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
            port=server.server_address[1]
            import http.client
            def request(host, origin=None):
                conn=http.client.HTTPConnection('127.0.0.2',port)
                headers={'Host':host}
                if origin is not None: headers['Origin']=origin
                conn.request('GET','/api/status',headers=headers)
                response=conn.getresponse(); status=response.status; response.read(); conn.close(); return status
            self.assertEqual(request(f'127.0.0.2:{port}',f'http://127.0.0.2:{port}'),200)
            self.assertEqual(request(f'evil.example:{port}'),403)
            self.assertEqual(request(f'127.0.0.2:{port}','http://evil.example'),403)
            self.assertEqual(request('127.0.0.2'),403)
            for headers in (
                {'Host':f'evil.example:{port}'},
                {'Host':f'127.0.0.2:{port}','Origin':'http://evil.example'},
                {'Host':f'127.0.0.2:{port}','Sec-Fetch-Site':'cross-site'},
            ):
                conn=http.client.HTTPConnection('127.0.0.2',port)
                headers['Content-Type']='application/json'
                conn.request('POST','/api/select',json.dumps({'channel':'a','revision':c.revision}),headers)
                response=conn.getresponse(); self.assertEqual(response.status,403); response.read(); conn.close()
            self.assertIsNone(c.status()['channel'])

    def test_wildcard_and_hostname_binds_are_rejected(self):
        for bind in ('0.0.0.0','localhost','224.0.0.1'):
            with self.subTest(bind=bind), self.assertRaises(ValueError):
                make_server(None,(bind,0))

    def test_select_manual_only_over_http(self):
        with tempfile.TemporaryDirectory() as d:
            config={'channels':[{'id':'a','frequency':162400000,'mode':'FM','bank':'wx','lockout':True}], 'mode_thresholds':{'AM':-90,'FM':-80}, 'banks':[], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
            rx=Receiver(); c=Controller(rx,Path(d)/'config.json',config)
            server=make_server(c,('127.0.0.1',0)); t=threading.Thread(target=server.serve_forever); t.start()
            self.addCleanup(t.join); self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
            base='http://127.0.0.1:'+str(server.server_address[1])
            req=Request(base+'/api/select',json.dumps({'channel':'a','revision':c.revision}).encode(),{'Content-Type':'application/json'},method='POST')
            with urlopen(req) as r: self.assertEqual(json.load(r)['channel'],'a')
            self.assertEqual(rx.calls,[('tune','a',-90)])

    def test_status_and_revision_guard(self):
        with tempfile.TemporaryDirectory() as d:
            config={'channels':[{'id':'a','frequency':162400000,'mode':'FM','bank':'wx','lockout':False}], 'mode_thresholds':{'AM':-90,'FM':-80}, 'banks':['wx'], 'hang':2,'min_hold':60,'dwell':.5,'blank':.25}
            c=Controller(Receiver(),Path(d)/'config.json',config)
            server=make_server(c,('127.0.0.1',0)); t=threading.Thread(target=server.serve_forever); t.start()
            self.addCleanup(t.join); self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
            base='http://127.0.0.1:'+str(server.server_address[1])
            with urlopen(base+'/api/status') as r: status=json.load(r)
            req=Request(base+'/api/action',json.dumps({'action':'scan','revision':status['revision']}).encode(),{'Content-Type':'application/json'},method='POST')
            with urlopen(req) as r: self.assertTrue(json.load(r)['scanning'])
            req=Request(base+'/api/config',json.dumps({'config':config,'revision':'stale'}).encode(),{'Content-Type':'application/json'},method='PUT')
            with self.assertRaises(HTTPError) as e: urlopen(req)
            self.assertEqual(e.exception.code,409); e.exception.close()

if __name__=='__main__': unittest.main()
