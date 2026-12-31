"""Periodic controller tick worker; receiver operations must use timeouts."""
import threading


class Scheduler:
    def __init__(self, controller, interval=.05):
        if interval <= 0:
            raise ValueError('interval must be positive')
        self.controller, self.interval = controller, interval
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self.stopped.is_set():
            self.controller.tick()
            self.stopped.wait(self.interval)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stopped.set()
        self.thread.join()
