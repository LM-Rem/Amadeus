"""Offline playback contract probe. Uses synthetic messages, no device or SDK."""
import unittest


class Cursor:
    """One active output per session. Only the coordinator may call grant and begin."""

    def __init__(self, session_id):
        self.session_id = session_id
        self.epoch = 0
        self.active = None
        self.closed = {}
        self.seen = set()

    def grant(self, device_id, epoch):
        if type(epoch) is not int or epoch <= self.epoch:
            return False
        if self.active:
            self.close()
        self.device_id = device_id
        self.epoch = epoch
        return True

    def begin(self, turn_id, duration_ms):
        if not self.epoch or self.active or not turn_id or turn_id in self.closed:
            return False
        self.active = turn_id
        self.duration = duration_ms
        self.played = 0
        return True

    def close(self):
        self.closed[self.active] = self.played
        self.active = None

    def accept(self, event):
        if not self.active or not isinstance(event, dict):
            return False
        key = event.get("event_id")
        if not isinstance(key, str) or not key or key in self.seen:
            return False
        if (type(event.get("epoch")) is not int or event["epoch"] != self.epoch
                or event.get("session_id") != self.session_id
                or event.get("device_id") != self.device_id
                or event.get("turn_id") != self.active):
            return False
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return False
        ms = payload.get("played_ms")
        if type(ms) is not int or not self.played <= ms <= self.duration:
            return False
        kind = event.get("type")
        if kind == "speech.cancel":
            reason = payload.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                return False
        elif kind != "speech.progress":
            return False
        self.seen.add(key)
        self.played = ms
        if kind == "speech.cancel":
            self.close()
        return True


def event(key, ms, **overrides):
    return {"type": "speech.progress", "event_id": key, "session_id": "s",
            "device_id": "pc", "epoch": 1, "turn_id": "t",
            "payload": {"played_ms": ms}, **overrides}


class Probe(unittest.TestCase):
    def setUp(self):
        self.out = Cursor("s")
        self.assertTrue(self.out.grant("pc", 1))
        self.assertTrue(self.out.begin("t", 1400))

    def test_duplicate_and_reordering(self):
        self.assertTrue(self.out.accept(event("a", 600)))
        self.assertFalse(self.out.accept(event("a", 700)))
        self.assertFalse(self.out.accept(event("b", 500)))
        self.assertEqual(self.out.played, 600)

    def test_cancel_closes_even_if_progress_is_in_flight(self):
        cancel = event("c", 730, type="speech.cancel")
        cancel["payload"]["reason"] = "barge_in"
        self.assertTrue(self.out.accept(cancel))
        self.assertFalse(self.out.accept(event("late", 900)))
        self.assertFalse(self.out.begin("t", 1400))
        self.assertEqual(self.out.closed, {"t": 730})
        # Only fully played aligned clauses may become conversation evidence.
        endpoints = [320, 720, 980, 1400]
        self.assertEqual([x for x in endpoints if x <= self.out.closed["t"]], [320, 720])

    def test_handoff_fences_old_epoch(self):
        self.assertTrue(self.out.accept(event("a", 400)))
        self.assertTrue(self.out.grant("phone", 2))
        self.assertFalse(self.out.grant("pc", 1))
        self.assertFalse(self.out.begin("t", 1400))
        self.assertTrue(self.out.begin("new", 1000))
        self.assertFalse(self.out.accept(event("late", 600)))
        self.assertFalse(self.out.accept(event("b", 600, device_id="phone", turn_id="new")))
        self.assertTrue(self.out.accept(event("c", 80, device_id="phone", epoch=2, turn_id="new")))
        self.assertEqual(self.out.closed, {"t": 400})

    def test_invalid_messages(self):
        bad = [event("a", x) for x in (-1, True, 2.5, 1401, None)]
        bad += [event("a", 1, **kw) for kw in [
            {"type": "speech.cancel"}, {"epoch": True}, {"session_id": "wrong"},
            {"device_id": "phone"}, {"turn_id": "old"}, {"payload": []}]]
        for item in bad:
            with self.subTest(event=item):
                self.assertFalse(self.out.accept(item))
        self.assertEqual(self.out.played, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
