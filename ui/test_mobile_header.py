import functools
import http.server
import pathlib
import threading
import unittest

from playwright.sync_api import sync_playwright


class MobileHeaderTest(unittest.TestCase):
    def test_header_items_share_one_unclipped_row(self):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(pathlib.Path(__file__).parent))
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for width, height in [(320, 568), (360, 800), (800, 360)]:
                with self.subTest(width=width):
                    page = browser.new_page(viewport={'width': width, 'height': height}, is_mobile=True, has_touch=True)
                    page.goto(f'http://127.0.0.1:{server.server_port}/', wait_until='domcontentloaded')
                    page.wait_for_timeout(500)
                    items = page.locator('#link, #audio-state, #presets-menu > summary, #settings-menu > summary, #fullscreen-toggle')
                    boxes = [items.nth(i).bounding_box() for i in range(items.count())]
                    self.assertEqual(len(boxes), 5)
                    self.assertTrue(all(boxes), boxes)
                    centers = [b['y'] + b['height']/2 for b in boxes]
                    self.assertLess(max(centers)-min(centers), 2, boxes)
                    ordered = sorted(boxes, key=lambda b: b['x'])
                    self.assertTrue(all(a['x']+a['width'] <= b['x']+0.1 for a,b in zip(ordered, ordered[1:])), boxes)
                    self.assertTrue(all(b['x'] >= 0 and b['x']+b['width'] <= width for b in boxes), boxes)
                    self.assertTrue(all(b['height'] >= 44 for b in boxes[2:]), boxes)
                    self.assertEqual(page.locator('#link').get_attribute('data-compact'), 'Offline')
                    self.assertIn('Controller offline', page.locator('#link').get_attribute('aria-label'))
                    self.assertEqual(page.locator('#presets-menu summary').get_attribute('aria-label'), 'Presets')
                    self.assertEqual(page.locator('#settings-menu summary').get_attribute('aria-label'), 'Settings')
                    page.locator('#audio-state').evaluate("e => {e.textContent='A very long unusual spectrum status';}")
                    page.wait_for_timeout(20)
                    self.assertEqual(page.locator('#audio-state').get_attribute('data-compact'), 'Status')
                    self.assertIn('very long unusual', page.locator('#audio-state').get_attribute('aria-label'))
                    page.close()

if __name__ == '__main__':
    unittest.main()
