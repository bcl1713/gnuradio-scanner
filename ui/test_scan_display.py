"""Isolated 800x600 scanner display regression; requires Playwright Chromium.

Run: python -m unittest -v test_scan_display
No receiver, scanner settings, or production endpoint is contacted.
"""
import functools
import json
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import unittest

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
STATUS = {'revision':'fixture', 'channel':'a', 'scanning':True, 'signal_hold':False,
          'blanking':False, 'signal':-70, 'error':None, 'spectrum_generation':'one',
          'config':{'channels':[{'id':'a','label':'A','frequency':100000000,'mode':'FM','bank':'test','lockout':False},
                                {'id':'b','label':'B','frequency':101000000,'mode':'FM','bank':'test','lockout':False}],
                    'banks':['test'],'global_threshold':-80}}

class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args): pass
    def end_headers(self):
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'")
        super().end_headers()

class ScanDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(QuietHandler,directory=str(ROOT)))
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True); cls.thread.start()
        cls.pw=sync_playwright().start()
        options={'headless':True}
        if os.environ.get('CHROMIUM_EXECUTABLE'): options['executable_path']=os.environ['CHROMIUM_EXECUTABLE']
        cls.browser=cls.pw.chromium.launch(**options)
    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.pw.stop(); cls.server.shutdown(); cls.server.server_close(); cls.thread.join()
    def setUp(self):
        self.page=self.browser.new_page(viewport={'width':800,'height':600})
        self.page.add_init_script('''window.feeds=[]; window.EventSource=class {
          constructor(url){this.url=url; this.readyState=1; window.feeds.push(this)}
          close(){this.readyState=2}
          frame(v){this.onmessage?.({data:JSON.stringify(v)})}
        }''')
        self.page.route('**/api/status', lambda route: route.fulfill(status=200,content_type='application/json',body=json.dumps(STATUS)))
        self.page.goto(f'http://127.0.0.1:{self.server.server_port}/?local=1')
        self.page.wait_for_function("$('audio-state').textContent==='Scanning'")
        self.page.evaluate('busy=true')
    def tearDown(self): self.page.close()
    def test_moving_scan_has_no_stream_or_paint_and_stable_geometry(self):
        result=self.page.evaluate('''async () => {
          const s=structuredClone(latest), positions=[], start=paintedCount;
          for(let i=0;i<30;i++){
            render({...s,blanking:!!(i%2),spectrum_generation:String(i)});
            receiveFrame([String(i),0,i+1,Array(133).fill(-50)]);
            positions.push([$ ('audio-state').textContent,$('audio-state').getBoundingClientRect().width,$('presets-menu').getBoundingClientRect().x]);
            await new Promise(r=>setTimeout(r,10));
          }
          return {positions,streams:feeds.length,paints:paintedCount-start};
        }''')
        self.assertEqual(result['streams'],0); self.assertEqual(result['paints'],0)
        self.assertTrue(all(x==result['positions'][0] and x[0]=='Scanning' for x in result['positions']))
        if os.environ.get('SCANNER_TEST_SCREENSHOT'):
            self.page.screenshot(path=os.environ['SCANNER_TEST_SCREENSHOT'])
    def test_hold_resume_retune_error_stale_and_old_feed(self):
        result=self.page.evaluate('''async () => {
          const s=structuredClone(latest), wait=ms=>new Promise(r=>setTimeout(r,ms));
          const hold={...s,signal_hold:true}; render(hold); render({...hold});
          const count=feeds.length, first=feeds[0];
          first.frame(['one',0,1,Array(133).fill(-50)]); await wait(60);
          const live=$('audio-state').textContent;
          first.frame(null); const transient=$('audio-state').textContent;
          render({...hold,channel:'b',spectrum_generation:'two'});
          const retune=[$('audio-state').textContent,visual===null];
          render({...s,channel:'b',spectrum_generation:'two'});
          first.frame(['one',0,2,Array(133).fill(-50)]);
          const moving=[$('audio-state').textContent,first.readyState];
          render({...s,scanning:false,channel:'b',spectrum_generation:'two'});
          const second=feeds[1]; second.frame(['two',0,1,Array(133).fill(-40)]); await wait(60);
          const manual=$('audio-state').textContent; await wait(500);
          const stale=[$('audio-state').textContent,visual===null];
          second.frame(['two',0,2,Array(133).fill(-40)]); await wait(60);
          render({...s,scanning:false,error:'receiver failed'});
          return {count,live,transient,retune,moving,manual,stale,error:[$('audio-state').textContent,$('link').textContent,second.readyState]};
        }''')
        self.assertEqual(result,{'count':1,'live':'Live','transient':'Live','retune':['Unavailable',True],
          'moving':['Scanning',2],'manual':'Live','stale':['Unavailable',True],
          'error':['Unavailable','Controller offline',2]})
    def test_cursor_hidden_only_in_local_kiosk_and_controls_work(self):
        self.assertEqual(self.page.locator('body').evaluate('(el) => getComputedStyle(el).cursor'), 'none')
        self.assertEqual(self.page.locator('#presets-menu').evaluate('(el) => getComputedStyle(el).cursor'), 'none')
        self.page.locator('#presets-menu summary').click()
        self.assertTrue(self.page.locator('#presets-menu').evaluate('(el) => el.open'))
        self.page.goto(f'http://127.0.0.1:{self.server.server_port}/')
        self.assertNotEqual(self.page.locator('#presets-menu').evaluate('(el) => getComputedStyle(el).cursor'), 'none')

    def test_loader_hides_cursor_even_on_retry_button(self):
        html = (ROOT.parent / 'services' / 'kiosk-loading.html').read_text()
        self.page.set_content(html)
        self.assertEqual(self.page.locator('body').evaluate('(el) => getComputedStyle(el).cursor'), 'none')
        self.assertEqual(self.page.locator('#retry').evaluate('(el) => getComputedStyle(el).cursor'), 'none')

    def test_badges_keep_width(self):
        result=self.page.evaluate('''() => ['Live','Tuning','Unavailable','Scanning'].map(t=>{
          $('audio-state').textContent=t; return [$('audio-state').getBoundingClientRect().width,$('presets-menu').getBoundingClientRect().x]
        })''')
        self.assertTrue(all(x==result[0] for x in result))

if __name__=='__main__': unittest.main()
