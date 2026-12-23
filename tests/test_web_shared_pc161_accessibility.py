"""Cross-surface invariants: preserve shared controls' real DOM and accessible relationships."""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import unittest

from amadeus.web_live_replication import _shared_index


class Surface(HTMLParser):
    def __init__(self, raw):
        super().__init__()
        self.ids = {}
        self.counts = Counter()
        self.refs = set()
        self.styles = []
        self.feed(raw)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.counts[a["id"]] += 1
            self.ids[a["id"]] = tag, a
        for k in ("aria-controls", "aria-labelledby", "aria-describedby", "for"):
            if k in a:
                self.refs.update(a[k].split())
        if tag == "link" and a.get("rel") == "stylesheet":
            self.styles.append(a.get("href"))


class CrossSurface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.cloud = Surface((root / "clients/live_ui/index.html").read_text(encoding="utf-8"))
        cls.local = [Surface(_shared_index(v).decode("utf-8")) for v in (False, True)]

    def test_no_duplicate_ids_or_dangling_accessibility_reference(self):
        for s in [self.cloud, *self.local]:
            self.assertEqual([i for i, count in s.counts.items() if count > 1], [])
            self.assertEqual(s.refs - set(s.ids), set())

    def test_core_slots_preserve_semantics_css_class_and_label(self):
        for i in ("login-form", "device-name", "password", "stage-app", "avatar-stage", "caption-box",
                  "btn-agenda", "btn-history", "btn-settings", "btn-private", "chat-form", "chat-input",
                  "chat-send", "modal-agenda", "agenda-title", "agenda-date", "modal-history", "modal-settings"):
            tag, attrs = self.cloud.ids[i]
            for s in self.local:
                self.assertIn(i, s.ids)
                t, a = s.ids[i]
                with self.subTest(i=i):
                    self.assertEqual(t, tag)
                    for k in ("class", "role", "type", "aria-controls", "aria-label", "autocomplete"):
                        if i == "btn-settings" and k == "aria-label":
                            self.assertEqual(a[k], "本机模型与同步设置")
                        else:
                            self.assertEqual(a.get(k), attrs.get(k))

    def test_cloud_style_precedes_pc_specific_additions(self):
        self.assertEqual(self.cloud.styles, ["/live.css"])
        for s in self.local:
            self.assertEqual(s.styles, ["/live.css", "/pc_shared157.css"])


if __name__ == "__main__":
    unittest.main()
