import os
import unittest
import noaa_prototype as rx


class AudioTest(unittest.TestCase):
    def test_exact_pcm_and_stalled_or_dead_player(self):
        tap = rx.Headphones()
        pcm = b'\0\0\xff\x7f' * 512
        tap.write(pcm)
        self.assertEqual(tap.dropped, len(pcm))
        read, write = os.pipe()
        os.set_blocking(write, False)
        self.addCleanup(os.close, write)
        tap.fd = write
        tap.write(pcm)
        self.assertEqual(os.read(read, len(pcm)), pcm)
        self.assertEqual(tap.written, len(pcm))
        self.assertEqual(tap.nonzero, len(pcm)//4)
        for _ in range(1024):
            tap.write(pcm)
        self.assertGreater(tap.dropped, len(pcm))
        os.close(read)
        before = tap.dropped
        tap.write(pcm)
        self.assertEqual(tap.dropped, before + len(pcm))
    def test_stalled_tap_does_not_stop_main_sink(self):
        try:
            from gnuradio import blocks, gr
            import numpy as np
        except ImportError:
            self.skipTest('GNU Radio unavailable')
        tap = rx.Headphones()
        read, tap.fd = os.pipe()
        self.addCleanup(os.close, read)
        self.addCleanup(os.close, tap.fd)
        os.set_blocking(tap.fd, False)
        graph = gr.top_block()
        samples = [0, 1, -2, 3] * 50000
        source = blocks.vector_source_s(samples, False)
        output = blocks.vector_sink_s()
        graph.connect(source, output)
        sink = rx.make_audio_tap(gr, np, tap)
        graph.connect(source, sink)
        graph.run()
        self.assertEqual(list(output.data()), samples)
        self.assertGreater(tap.dropped, 0)
        self.assertEqual(tap.dropped + tap.written, 2 * len(samples))
