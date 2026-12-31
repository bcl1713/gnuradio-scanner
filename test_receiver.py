import importlib.util
import json
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('receiver', Path(__file__).with_name('noaa_prototype.py'))
r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)

class Fake:
    def __init__(self): self.calls=[]
    def tune(self, f, m, t): self.calls.append((f,m,t)); return 123
    def power_sample(self): return (123, 4, -30.0)

class ProtocolTest(unittest.TestCase):
    def test_json_tune_and_power(self):
        rx=Fake()
        self.assertEqual(json.loads(r.command(rx, '{"op":"tune","frequency":162400000,"mode":"FM","threshold":-85}')), {'ok':True,'generation':123})
        self.assertEqual(rx.calls, [(162400000,'FM',-85)])
        self.assertEqual(json.loads(r.command(rx, '{"op":"power"}')), {'ok':True,'generation':123,'sequence':4,'power_dbfs':-30.0})

    def test_invalid_tunes_do_not_change_receiver(self):
        rx=Fake()
        for request in [
            {'op':'tune','frequency':True,'mode':'FM','threshold':-85},
            {'op':'tune','frequency':162400000,'mode':'NFM','threshold':-85},
            {'op':'tune','frequency':162400000,'mode':'FM','threshold':float('nan')},
            {'op':'tune','frequency':162400000,'mode':'FM','threshold':1},
        ]:
            self.assertFalse(json.loads(r.command(rx, json.dumps(request)))['ok'])
        self.assertEqual(rx.calls, [])

    def test_real_adapter_over_loopback_detects_repeated_sequence(self):
        import threading, sys
        sys.path.insert(0, str(Path(__file__).parent / 'controller'))
        from transport import ReceiverAdapter
        server=r.make_server(Fake(), ('127.0.0.1', 0))
        thread=threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            adapter=ReceiverAdapter(port=server.server_address[1])
            adapter.tune({'frequency':162400000,'mode':'FM'}, -85)
            self.assertEqual(adapter.power(), -30.0)
            self.assertIsNone(adapter.power())
        finally:
            server.shutdown(); server.server_close(); thread.join()

class SetterTest(unittest.TestCase):
    def test_initial_tune_rejects_zero_actual_frequency(self):
        class Source:
            def set_center_freq(self, frequency): return 0.0
        with self.assertRaises(RuntimeError): r.set_center_frequency(Source(), 162250000)

    def test_frequency_reads_companion_state_under_lock(self):
        import threading
        class Controlled(r.ReceiverControl):
            @property
            def mode(self):
                if not self.state_lock._is_owned(): raise RuntimeError('unlocked read')
                return 'AM'
            def tune(self, f, m, t): self.result = (f, m, t)
        rx = Controlled(); rx.state_lock = threading.RLock(); rx.threshold = -90
        rx.set_frequency(162425000)
        self.assertEqual(rx.result, (162425000, 'AM', -90))

    def test_numeric_failure_invalidates_power(self):
        import threading
        class Probe:
            def reset(self, generation): self.generation = generation
        class Source:
            result = 0.0
            def set_center_freq(self, value): return self.result
        class Block:
            def set_input_index(self, value): pass
            def set_threshold(self, value): pass
        rx = r.ReceiverControl()
        rx.state_lock = threading.RLock(); rx.probe = Probe(); rx.src = Source()
        rx.selector = Block(); rx.squelch = Block(); rx.generation = 1
        rx.frequency = 162400000; rx.mode = 'FM'; rx.threshold = -85
        for result in (0.0, -1.0, False, float('nan')):
            rx.src.result = result
            with self.subTest(result=result):
                with self.assertRaises(RuntimeError): rx.tune(162425000, 'FM', -85)
                self.assertIsNone(rx.probe.generation)
                self.assertEqual(rx.frequency, 162400000)
        rx.src.result = 162275000.0
        self.assertEqual(rx.tune(162425000, 'FM', -85), 2)

class GNUProbeTest(unittest.TestCase):
    def test_finite_flowgraph_reset_and_freshness(self):
        try:
            from gnuradio import gr, blocks
            import numpy as np
        except ImportError:
            self.skipTest('GNU Radio unavailable')
        import threading
        probe = r.make_power_probe(gr, np, threading.RLock())
        probe.reset(1)
        with self.assertRaises(RuntimeError): probe.sample()
        graph = gr.top_block(); graph.connect(blocks.vector_source_c([1+0j]*10000, False), probe)
        graph.run()
        generation, seq, power = probe.sample()
        self.assertEqual((generation, seq), (1,10000))
        self.assertAlmostEqual(power, 0, places=5)
        probe.reset(2)
        with self.assertRaises(RuntimeError): probe.sample()
        graph2 = gr.top_block(); graph2.connect(blocks.vector_source_c([0j], False), probe); graph2.run()
        self.assertEqual(probe.sample(), (2, 1, -200.0))

if __name__ == '__main__': unittest.main()
