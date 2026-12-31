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
    def test_remote_audio_is_below_receiver_and_fullscreen_works(self):
        page=self.browser.new_page(viewport={'width':800,'height':600})
        self.addCleanup(page.close); page.set_default_timeout(2000)
        page.goto('http://127.0.0.1:%d/' % self.server.server_port, wait_until='domcontentloaded')
        for width, height in ((320,568),(375,667),(390,844),(550,800),(800,480),(800,600),(1100,800)):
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
