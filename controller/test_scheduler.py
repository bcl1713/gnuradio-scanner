import threading
import unittest
from scheduler import Scheduler


class SchedulerTests(unittest.TestCase):
    def test_scheduler_ticks_and_stops(self):
        class Controller:
            def __init__(self): self.ticked = threading.Event()
            def tick(self): self.ticked.set()
        c = Controller()
        scheduler = Scheduler(c, interval=.01)
        scheduler.start()
        self.assertTrue(c.ticked.wait(1))
        scheduler.stop()
        self.assertFalse(scheduler.thread.is_alive())
