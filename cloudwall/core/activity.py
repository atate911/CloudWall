"""API requests are spent only while a screen is open."""
import threading
import time


class Activity:
    def __init__(self, idle_after=90):
        self.idle_after = idle_after
        self.last = 0.0
        self._wake = threading.Event()

    def touch(self):
        was_idle = self.idle()
        self.last = time.time()
        if was_idle:
            self._wake.set()

    def idle(self):
        return time.time() - self.last > self.idle_after

    def sleep(self, seconds):
        self._wake.wait(seconds)
        self._wake.clear()
