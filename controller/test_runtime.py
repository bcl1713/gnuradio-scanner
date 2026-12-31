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
                    page.goto(base+'/?local=1&fps=1'); page.get_by_text('Controller online').wait_for()
                    page.set_viewport_size({'width':800,'height':600})
                    plot=page.locator('#audio-spectrum').bounding_box()
                    self.assertGreaterEqual(plot['height'],350)
                    self.assertLessEqual(plot['y']+plot['height'],600)
                    for selector in ['#threshold-down','#threshold-up','#scan','#hold','#skip','#chart-audio','#chart-rf']:
                        box=page.locator(selector).bounding_box()
                        self.assertGreaterEqual(box['height'],44,selector)
                        self.assertLessEqual(box['y']+box['height'],600,selector)
                    self.assertFalse(page.locator('#fps').evaluate('(el) => el.hidden'))
                    self.assertNotIn('uncalibrated',page.locator('.meter-head').inner_text().lower())
                    self.assertIn('dBFS',page.locator('.meter-scale').inner_text())
                    self.assertEqual(page.locator('#presets-menu .graph-message').count(),0)
                    visibility=page.evaluate('''() => {
                        busy=true; const s=structuredClone(latest);
                        s.channel=s.config.channels[0].id; s.scanning=true; render(s);
                        const scanning={hidden:$('recent').hidden,text:$('recent').textContent};
                        s.scanning=false; render(s); const holding=$('recent').hidden;
                        offline('test'); const offlineHidden=$('recent').hidden;
                        busy=false; render(s);
                        return {scanning,holding,offlineHidden};
                    }''')
                    self.assertFalse(visibility['scanning']['hidden'])
                    self.assertIn('sampled',visibility['scanning']['text'])
                    self.assertTrue(visibility['holding'])
                    self.assertTrue(visibility['offlineHidden'])
                    # Real rectangle geometry: both feeds at kiosk and mobile widths.
                    for width,height in ((800,600),(800,480),(375,800)):
                        page.set_viewport_size({'width':width,'height':height})
                        for source in (133,160):
                            rects=page.evaluate('''source => {
                              stream.close(); busy=true; chart=source===160?'rf':'audio';
                              latest={channel:'test',spectrum_generation:'test',blanking:false};
                              lastGeneration='test'; pending=['test',0,1,aggregateBins(Array.from({length:source},(_,i)=>-100+i/2)),source];
                              lastArrival=performance.now(); nextPaint=0;
                              const rects=[], old=ctx.rect; ctx.rect=function(...args){rects.push(args); return old.apply(this,args)};
                              paint(); ctx.rect=old;
                              return {rects:rects.slice(0,rects.length/2), width:canvas.width, css:canvas.getBoundingClientRect().width};
                            }''',source)
                            bars=rects['rects']; self.assertEqual(len(bars),32)
                            self.assertEqual(rects['width'],rects['css'])
                            self.assertTrue(all(r[2]==bars[0][2] and r[0]==round(r[0]) for r in bars))
                            pitch=bars[1][0]-bars[0][0]
                            self.assertEqual(pitch-bars[0][2],1)
                            self.assertTrue(all(bars[i+1][0]-bars[i][0]==pitch for i in range(31)))
                            self.assertLessEqual(abs(bars[0][0]-(rects['width']-bars[-1][0]-bars[-1][2])),1)
                    grouped=page.evaluate('''() => [133,160].map(n=>{
                      const result=[];
                      for(let i=0;i<n;i++){const bins=Array(n).fill(-100);bins[i]=42;const b=aggregateBins(bins);result.push(b.indexOf(42));}
                      return {result, last:aggregateBins([...Array(n-1).fill(-100),42]).at(-1)};
                    })''')
                    for n,g in zip((133,160),grouped):
                        self.assertEqual(g['last'],42)
                        self.assertEqual(g['result'],[next(k for k in range(32) if (k*n)//32 <= i < ((k+1)*n)//32) for i in range(n)])
                    page.reload(); page.get_by_text('Controller online').wait_for()
                    for width,height in ((800,480),(375,800)):
                        page.set_viewport_size({'width':width,'height':height})
                        for threshold in (-48,-119,-11,-130,0):
                            info=page.evaluate('''value=>{
                              busy=true; const s=structuredClone(latest); s.config.global_threshold=value; render(s);
                              const marker=$('threshold-marker').getBoundingClientRect(), label=$('threshold-marker-label').getBoundingClientRect(), track=$('signal-meter').getBoundingClientRect();
                              return {marker:marker.x+marker.width/2, left:label.left,right:label.right,trackLeft:track.left,trackRight:track.right,text:$('threshold-marker-label').textContent};
                            }''',threshold)
                            self.assertGreaterEqual(info['left'],info['trackLeft']-.1)
                            self.assertLessEqual(info['right'],info['trackRight']+.6)
                            if threshold==-48: self.assertAlmostEqual((info['left']+info['right'])/2,info['marker'],delta=1)
                            if threshold < -120: self.assertIn('below scale',info['text'].lower())
                            if threshold > -10: self.assertIn('above scale',info['text'].lower())
                        for sel in ('#link','#audio-state','#detail','.meter-head','.meter-scale','.spectrum-axis'):
                            self.assertGreaterEqual(page.locator(sel).evaluate('(e)=>parseFloat(getComputedStyle(e).fontSize)'),14,sel)
                        self.assertLessEqual(page.evaluate('document.documentElement.scrollWidth'),width)
                        for sel in ('#threshold-down','#threshold-up'):
                            self.assertGreaterEqual(page.locator(sel+' .threshold-icon').evaluate('(e)=>parseFloat(getComputedStyle(e).fontSize)'),20)
                            self.assertEqual(page.locator(sel+' .threshold-caption').inner_text(),'Threshold')
                    page.goto(base+'/'); page.get_by_text('Controller online').wait_for()
                    page.set_viewport_size({'width':800,'height':480})
                    page.evaluate("$('audio-status').textContent='Tap play to listen'")
                    for selector in ('#audio-row','#audio-status'):
                        box=page.locator(selector).bounding_box()
                        self.assertLessEqual(box['y']+box['height'],468,selector)
                    self.assertGreaterEqual(page.locator('.audio-label').evaluate('(e)=>parseFloat(getComputedStyle(e).fontSize)'),14)
                    page.goto(base+'/?local=1&fps=1'); page.get_by_text('Controller online').wait_for()
                    page.set_viewport_size({'width':800,'height':600})
                    page.locator('#presets-menu summary').click()
                    page.get_by_role('button', name='Select NOAA').click()
                    page.wait_for_function("() => latest && latest.channel === 'legacy-0' && !latest.scanning")
                    page.locator('#presets-menu summary').click()
                    page.get_by_role('button',name='Raise global threshold').click()
                    page.wait_for_function("() => latest.config.global_threshold === -89")
                    self.assertEqual(json.loads((Path(d)/'state.json').read_text())['global_threshold'],-89)
                    page.get_by_role('button',name='Lower global threshold').click()
                    page.wait_for_function("() => latest.config.global_threshold === -90")
                    box=page.locator('#threshold-up').bounding_box()
                    page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2)
                    page.mouse.down(); page.wait_for_timeout(800); page.mouse.up()
                    page.wait_for_timeout(300)
                    after_hold=page.evaluate('latest.config.global_threshold')
                    self.assertGreaterEqual(after_hold,-87)
                    page.wait_for_timeout(400)
                    self.assertEqual(page.evaluate('latest.config.global_threshold'),after_hold)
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
                        receiveFrame(['test',0,2,Array.from({length:160},(_,i)=>i<80?-20:-80)]);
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
