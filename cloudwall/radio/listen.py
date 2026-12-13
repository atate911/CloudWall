import selectors
import socket
import time

from .segment import Segmenter, decode


def listen(ports, on_call, stop, segmenter=None, host="127.0.0.1", clock=time.time):
    """ports: {port: channel}. on_call(transmission) runs on this thread."""
    seg = segmenter or Segmenter()
    sel = selectors.DefaultSelector()
    socks = []
    try:
        for port, channel in ports.items():
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind((host, port))
            s.setblocking(False)
            sel.register(s, selectors.EVENT_READ, channel)
            socks.append(s)
        while not stop.is_set():
            calls = []
            for key, _ in sel.select(timeout=0.2):
                while True:
                    try:
                        payload = key.fileobj.recv(65536)
                    except BlockingIOError:
                        break
                    calls += seg.feed(key.data, clock(), decode(payload))
            calls += seg.flush(clock())
            for tx in calls:
                on_call(tx)
        for tx in seg.flush(float("inf")):
            on_call(tx)
    finally:
        sel.close()
        for s in socks:
            s.close()
