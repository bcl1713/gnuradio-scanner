import functools, os, threading, unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parent
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args): pass

class RemoteUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(ROOT)))
        threading.Thread(target=cls.server.serve_forever,daemon=True).start()
        cls.p=sync_playwright().start()
        cls.browser=cls.p.chromium.launch(headless=True,executable_path=os.environ.get('CHROMIUM_EXECUTABLE'))
    @classmethod
    def tearDownClass(cls):
        cls.browser.close(); cls.p.stop(); cls.server.shutdown(); cls.server.server_close()
    def test_fullscreen_is_in_header_near_settings(self):
        page=self.browser.new_page(viewport={'width':320,'height':568})
        self.addCleanup(page.close)
        page.goto('http://127.0.0.1:%d/' % self.server.server_port, wait_until='domcontentloaded')
        button=page.locator('#fullscreen-toggle')
        self.assertTrue(button.evaluate("el => el.closest('.topline') !== null"))
        box=button.bounding_box()
        self.assertGreaterEqual(box['width'],44)
        self.assertGreaterEqual(box['height'],44)
        self.assertLessEqual(box['x']+box['width'],320)
        settings=page.locator('#settings-menu').bounding_box()
        self.assertLessEqual(abs(box['x']-(settings['x']+settings['width'])),12)
        self.assertEqual(page.evaluate('document.documentElement.scrollWidth'),320)

    def test_mobile_header_title_and_aligned_actions(self):
        page=self.browser.new_page(viewport={'width':320,'height':568}, is_mobile=True, has_touch=True)
        self.addCleanup(page.close)
        page.goto('http://127.0.0.1:%d/' % self.server.server_port, wait_until='domcontentloaded')
        for width,height in ((320,568),(390,844),(873,393)):
            page.set_viewport_size({'width':width,'height':height})
            title=page.locator('header h1')
            self.assertTrue(title.is_visible(), (width,height))
            self.assertLessEqual(title.evaluate('e => e.scrollWidth'),title.evaluate('e => e.clientWidth'), (width,height))
            controls=[page.locator(s).bounding_box() for s in ('#presets-menu summary','#settings-menu summary','#fullscreen-toggle')]
            self.assertTrue(all(c['width']>=44 and c['height']>=44 for c in controls))
            centers=[c['y']+c['height']/2 for c in controls]
            self.assertLessEqual(max(centers)-min(centers),1)
            for a,b in zip(controls,controls[1:]): self.assertGreaterEqual(b['x']-a['x']+0.01,12)
            icon=page.locator('#fullscreen-toggle svg').bounding_box(); button=controls[-1]
            self.assertLessEqual(abs((icon['x']+icon['width']/2)-(button['x']+button['width']/2)),1)
            self.assertLessEqual(abs((icon['y']+icon['height']/2)-(button['y']+button['height']/2)),1)
            self.assertLessEqual(title.bounding_box()['x']+title.bounding_box()['width'],controls[0]['x'])
            self.assertEqual(page.evaluate('document.documentElement.scrollWidth'),width)

    def test_remote_audio_uses_accessible_controls_without_native_overlay(self):
        page=self.browser.new_page(viewport={'width':873,'height':393}, is_mobile=True, has_touch=True)
        self.addCleanup(page.close)
        page.goto('http://127.0.0.1:%d/' % self.server.server_port, wait_until='domcontentloaded')
        self.assertTrue(page.locator('#audio-play').is_visible())
        page.wait_for_timeout(500)
        self.assertTrue(page.locator('#audio-play').is_enabled())
        self.assertTrue(page.locator('#audio-volume').is_visible())
        self.assertTrue(page.locator('#audio').is_hidden())
        for selector in ('.receiver-card','.graph'):
            a=page.locator('#audio-row').bounding_box(); b=page.locator(selector).bounding_box()
            self.assertGreaterEqual(a['y']+0.5,b['y']+b['height'])
        self.assertEqual(page.evaluate('document.documentElement.scrollWidth'),873)

    def test_remote_long_names_are_wrapped(self):
        page=self.browser.new_page(viewport={'width':350,'height':780})
        self.addCleanup(page.close)
        page.goto('http://127.0.0.1:%d/' % self.server.server_port, wait_until='domcontentloaded')
        name=page.locator('#name')
        name.evaluate("e => {e.textContent='A very long station name without spaces ' + 'x'.repeat(120)}")
        self.assertNotEqual(name.evaluate('e => getComputedStyle(e).whiteSpace'),'nowrap')
        self.assertLessEqual(name.evaluate('e => e.scrollWidth'),name.evaluate('e => e.clientWidth'))

    def test_audio_error_is_not_overwritten_by_pause_event(self):
        page=self.browser.new_page()
        self.addCleanup(page.close)
        page.goto('http://127.0.0.1:%d/' % self.server.server_port, wait_until='domcontentloaded')
        page.locator('#audio').evaluate("e => { e.dispatchEvent(new Event('error')); e.dispatchEvent(new Event('pause')); }")
        expect(page.locator('#audio-status')).to_contain_text('unavailable')

    def test_fullscreen_unsupported_shows_iphone_guidance_without_affecting_audio(self):
        page=self.browser.new_page(viewport={'width':390,'height':844})
        self.addCleanup(page.close)
        page.add_init_script("Object.defineProperty(document, 'fullscreenEnabled', {get: () => false})")
        page.goto('http://127.0.0.1:%d/' % self.server.server_port, wait_until='domcontentloaded')
        page.locator('#fullscreen-toggle').click()
        expect(page.locator('#fullscreen-status')).to_contain_text('Add to Home Screen')
        self.assertTrue(page.locator('#audio').get_attribute('src').endswith('/api/audio'))

    def test_remote_audio_is_below_receiver_and_fullscreen_works(self):
        page=self.browser.new_page(viewport={'width':800,'height':600})
        self.addCleanup(page.close); page.set_default_timeout(2000)
        page.goto('http://127.0.0.1:%d/' % self.server.server_port, wait_until='domcontentloaded')
        for width, height in ((320,568),(350,780),(375,667),(390,844),(550,800),(780,350),(873,393),(800,480),(800,600),(1100,800)):
            page.set_viewport_size({'width':width,'height':height})
            audio=page.locator('#audio-row').bounding_box(); receiver=page.locator('.receiver-card').bounding_box(); graph=page.locator('.graph').bounding_box()
            self.assertGreaterEqual(audio['y']+0.5,receiver['y']+receiver['height'], (width,height))
            self.assertGreaterEqual(audio['y']+0.5,graph['y']+graph['height'], (width,height))
            self.assertLessEqual(audio['x']+audio['width'],width)
        page.set_viewport_size({'width':390,'height':844})
        page.locator('#fullscreen-toggle').click()
        expect(page.locator('#fullscreen-toggle')).to_have_attribute('aria-pressed','true')
        page.locator('#fullscreen-toggle').click()
        expect(page.locator('#fullscreen-toggle')).to_have_attribute('aria-pressed','false')
        page.goto('http://127.0.0.1:%d/?local=1' % self.server.server_port, wait_until='domcontentloaded')
        self.assertTrue(page.locator('#fullscreen-toggle').is_hidden())

if __name__=='__main__': unittest.main()
