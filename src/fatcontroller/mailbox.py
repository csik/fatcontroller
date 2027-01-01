"""Sending to another process without ever waiting for it."""
import collections
import threading

LIMIT = 1000


class Mailbox:
    """Messages with the same key replace each other while they wait, so when a
    stuck process recovers it gets the latest fader position, not every one."""

    def __init__(self, conn):
        self.conn = conn
        self.waiting = collections.deque()
        self.by_key = {}
        self.changed = threading.Condition()
        self.closed = False
        self.thread = threading.Thread(target=self._deliver, daemon=True)
        self.thread.start()

    def put(self, message, key=None):
        with self.changed:
            if key is not None and key in self.by_key:
                self.by_key[key][1] = message
                return
            if len(self.waiting) >= LIMIT:
                old_key, _ = self.waiting.popleft()
                self.by_key.pop(old_key, None)
            entry = [key, message]
            self.waiting.append(entry)
            if key is not None:
                self.by_key[key] = entry
            self.changed.notify()

    def close(self):
        """Deliver what is waiting, then stop."""
        with self.changed:
            self.closed = True
            self.changed.notify()

    def _deliver(self):
        while True:
            with self.changed:
                while not self.waiting:
                    if self.closed:
                        return
                    self.changed.wait()
                key, message = self.waiting.popleft()
                self.by_key.pop(key, None)
            try:
                self.conn.send(message)
            except (OSError, ValueError):
                return  # The other end has gone
