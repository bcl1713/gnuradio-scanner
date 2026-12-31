import json
import socketserver
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from pathlib import Path

from scanner import Controller, migrate_legacy
from transport import ReceiverAdapter

class Receiver(socketserver.ThreadingTCPServer):
    allow_reuse_address = True

class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        req=json.loads(self.rfile.readline())
        out={'ok':True,'generation':1}
        if req['op']=='power': out.update(sequence=self.server.sequence,power_dbfs=-100)
        self.wfile.write((json.dumps(out)+'\n').encode())

class RuntimeTest(unittest.TestCase):
    def test_repeated_sequence_waits_then_fails_closed(self):
        with Receiver(('127.0.0.1',0), Handler) as server:
            server.sequence=1
            threading.Thread(target=server.serve_forever,daemon=True).start()
            adapter=ReceiverAdapter(port=server.server_address[1], stale_timeout=.08)
            adapter.tune({'frequency':123700000,'mode':'AM'},-90)
            self.assertEqual(adapter.power(),-100)
            self.assertIsNone(adapter.power())
            time.sleep(.1)
            with self.assertRaisesRegex(RuntimeError,'fresh'): adapter.power()
            server.shutdown()

    def test_runtime_serves_ui_and_migrates_without_changing_legacy(self):
        from runtime import create_runtime
        with tempfile.TemporaryDirectory() as d, Receiver(('127.0.0.1',0), Handler) as receiver:
            receiver.sequence=1
            threading.Thread(target=receiver.serve_forever,daemon=True).start()
            legacy=Path(d)/'legacy.json'; raw=b'[ {"name":"NOAA","frequency":162400000,"mode":"FM","scan":false} ]\n'; legacy.write_bytes(raw)
            server,scheduler=create_runtime(('127.0.0.2',0), Path(d)/'state.json', legacy, Path(__file__).parent.parent/'ui', receiver.server_address[1])
            scheduler.start(); threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                base='http://127.0.0.2:'+str(server.server_address[1])
                opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(base+'/') as r: self.assertIn(b'<html',r.read().lower())
                with opener.open(base+'/api/status') as r: status=json.load(r)
                for headers in ({'Origin':'http://evil.example'}, {'Host':'evil.example'}):
                    with self.assertRaises(urllib.error.HTTPError) as err:
                        opener.open(urllib.request.Request(base+'/api/status',headers=headers))
                    self.assertEqual(err.exception.code,403)
                    err.exception.close()
                self.assertTrue(status['config']['channels'][0]['lockout'])
                self.assertEqual(legacy.read_bytes(),raw)
                self.assertIsNone(status['channel'])
                self.assertTrue((Path(d)/'state.json').exists())
                from playwright.sync_api import sync_playwright
                with sync_playwright() as pw:
                    cached=Path.home()/'.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux64/chrome-headless-shell'
                    browser=pw.chromium.launch(headless=True, args=['--no-proxy-server'], **({'executable_path':str(cached)} if cached.exists() else {}))
                    page=browser.new_page(); errors=[]
                    page.on('pageerror',lambda error: errors.append(str(error)))
                    page.goto(base+'/?local=1'); page.get_by_text('Controller online').wait_for()
                    page.locator('#presets-menu summary').click()
                    page.get_by_role('button', name='Select NOAA').click()
                    page.wait_for_function("() => latest && latest.channel === 'legacy-0' && !latest.scanning")
                    page.locator('#presets-menu summary').click()
                    page.get_by_role('button',name='Raise global threshold').click()
                    page.wait_for_function("() => latest.config.global_threshold === -89")
                    self.assertEqual(json.loads((Path(d)/'state.json').read_text())['global_threshold'],-89)
                    page.get_by_role('button',name='Lower global threshold').click()
                    page.wait_for_function("() => latest.config.global_threshold === -90")
                    page.locator('#settings-menu summary').click()
                    page.locator('#setting-dwell').fill('1.2')
                    page.locator('#settings-form button').click()
                    page.locator('#scan-settings-message').get_by_text('Saved by controller').wait_for()
                    page.locator('#settings-menu summary').click()
                    page.locator('#presets-menu summary').click()
                    page.get_by_label('Include NOAA in scan').check()
                    page.wait_for_function("() => latest && latest.config.dwell === 1.2 && latest.config.channels[0].include_in_scan")
                    self.assertEqual(errors,[])
                    # Exercise smoothing and animation independently of incoming frames.
                    result=page.evaluate('''async () => {
                        busy=true; stream.close(); chart='rf'; clearPlot();
                        latest={channel:'a',spectrum_generation:'test',blanking:false};
                        lastGeneration=null; lastId=0;
                        receiveFrame(['test',0,1,Array(160).fill(-80)]);
                        await new Promise(r=>setTimeout(r,110));
                        receiveFrame(['test',0,2,Array.from({length:160},(_,i)=>i%2?-80:-20)]);
                        await new Promise(r=>setTimeout(r,45));
                        const first=visual.smooth[0], count=paintedCount, distinct=distinctCount;
                        await new Promise(r=>setTimeout(r,90));
                        const second=visual.smooth[0], later=paintedCount, laterDistinct=distinctCount;
                        await new Promise(r=>setTimeout(r,300));
                        return {first,second,count,later,distinct,laterDistinct,label:$('audio-state').textContent,cleared:visual===null};
                    }''')
                    self.assertGreater(result['second'],result['first'])
                    self.assertGreater(result['later']-result['count'],1)
                    self.assertGreater(result['laterDistinct']-result['distinct'],1)
                    self.assertEqual(result['label'],'Unavailable')
                    self.assertTrue(result['cleared'])
                    result=page.evaluate('''() => {
                        resetVisual();
                        const first=visualFrame([-60,-40],1000);
                        const initial=[...first.smooth,...first.peak];
                        const second=visualFrame([-20,-80],1100);
                        const next=[...second.smooth,...second.peak];
                        const later=visualFrame([-60,-80],2100);
                        const decayed=[...later.peak];
                        resetVisual();
                        return {initial,next,decayed,reset:[...visualFrame([-90,-90],2200).smooth],bounds:bounds([-60,-50],[-30,-25])};
                    }''')
                    self.assertEqual(result['initial'],[-60,-40,-60,-40])
                    self.assertTrue(-60 < result['next'][0] < -20)
                    self.assertTrue(-80 < result['next'][1] < -40)
                    self.assertEqual(result['next'][2:],[-20,-40])
                    self.assertLess(result['decayed'][1],-40)
                    self.assertEqual(result['reset'],[-90,-90])
                    self.assertEqual(result['bounds'],[-63.5,-21.5])
                    browser.close()
                restored=Controller(ReceiverAdapter(port=receiver.server_address[1]),Path(d)/'state.json')
                self.assertEqual(restored.config['dwell'],1.2)
                self.assertTrue(restored.config['channels'][0]['include_in_scan'])
            finally:
                server.shutdown(); server.server_close(); scheduler.stop(); receiver.shutdown()
