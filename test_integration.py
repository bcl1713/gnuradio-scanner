import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

import noaa_prototype as r
sys.path.insert(0, str(Path(__file__).parent / 'controller'))
from runtime import create_runtime

class FullStackTest(unittest.TestCase):
    def test_synthetic_flowgraph_scheduler_http(self):
        try:
            from gnuradio import gr, blocks, analog, filter
            from gnuradio.filter import firdes
            import numpy as np
        except ImportError:
            self.skipTest('GNU Radio unavailable')
        class Synthetic(gr.hier_block2):
            def __init__(self):
                gr.hier_block2.__init__(self, 'synthetic RF', gr.io_signature(0,0,0), gr.io_signature(1,1,gr.sizeof_gr_complex))
                self.tone = analog.sig_source_c(960000, analog.GR_COS_WAVE, 150000, .1)
                self.connect(self.tone, blocks.throttle(gr.sizeof_gr_complex, 960000), self)
            def set_center_freq(self, value):
                self.tone.set_amplitude(.1 if value == 162250000 else 0.000001)
                return float(value)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); ui=Path(__file__).parent/'ui'
            legacy=root/'legacy.json'; legacy.write_text(json.dumps([
                {'name':'quiet','frequency':162425000,'mode':'FM','scan':True},
                {'name':'signal','frequency':162400000,'mode':'FM','scan':True}]))
            receiver=r.make_receiver(str(root/'audio.raw'), Synthetic())
            rs=r.make_server(receiver, ('127.0.0.1',0)); rt=threading.Thread(target=rs.serve_forever,daemon=True)
            receiver.start(); rt.start()
            server,scheduler=create_runtime(('127.0.0.1',0),root/'state.json',legacy,ui,rs.server_address[1])
            ht=threading.Thread(target=server.serve_forever,daemon=True); ht.start(); scheduler.start()
            base='http://127.0.0.1:%d' % server.server_address[1]
            def get():
                with urllib.request.urlopen(base+'/api/status', timeout=2) as f: return json.load(f)
            try:
                initial=get()
                browser_code = '''from playwright.sync_api import sync_playwright
import sys
from pathlib import Path
with sync_playwright() as p:
    cached=Path.home()/'.cache/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux64/chrome-headless-shell'
    browser=p.chromium.launch(headless=True,args=['--no-proxy-server'],**({'executable_path':str(cached)} if cached.exists() else {}))
    page=browser.new_page(); errors=[]; page.on('pageerror',lambda e: errors.append(str(e)))
    page.goto(sys.argv[1]+'/?local=1'); page.get_by_text('Controller online').wait_for()
    page.locator('#scan').click()
    page.wait_for_function("() => latest && latest.channel === 'legacy-1' && latest.signal_hold", timeout=8000)
    print('browser scan hold:',page.evaluate('JSON.stringify({channel:latest.channel,signal:latest.signal,hold:latest.signal_hold})'))
    assert not errors, errors
    browser.close()
'''
                result=subprocess.run(['python','-c',browser_code,base],capture_output=True,text=True,timeout=15)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                print(result.stdout.strip())
                seen=[]; deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    status=get(); seen.append((status['channel'],status['signal'],status['signal_hold'],status['error']))
                    if status['channel']=='legacy-1' and status['signal_hold']: break
                    time.sleep(.05)
                self.assertEqual(status['channel'],'legacy-1',seen)
                self.assertTrue(status['signal_hold'],seen)
                self.assertGreater(status['signal'],-85)
                self.assertIsNone(status['error'])
                print('synthetic scan:',seen[-1], 'observations:',len(seen))
            finally:
                scheduler.stop(); server.shutdown(); server.server_close(); ht.join()
                rs.shutdown(); rs.server_close(); rt.join(); receiver.stop(); receiver.wait()

if __name__=='__main__': unittest.main()
