"""Тесты сборщика афиши: cd ha/events/collector && python3 -m unittest -v test_botty_events_collect"""
import datetime as dt
import unittest
from unittest import mock

import botty_events_collect as c


class Tests(unittest.TestCase):
    def test_extract_fenced_and_raw(self):
        a, ev = c.extract_events('Вот:\n```json\n{"agent":"x","events":[{"title":"A"}]}\n```')
        self.assertEqual((a, len(ev)), ("x", 1))
        a, ev = c.extract_events('прочее {"events":[{"title":"B"},{"title":"C"}]} конец')
        self.assertEqual(len(ev), 2)

    def test_prompt_has_dates_and_task(self):
        p = c.build_prompt("FORMAT", {"id": "lodz", "days": 10, "task": "ЗАДАНИЕ"}, dt.date(2026, 12, 19))
        self.assertIn("2026-12-29", p)
        self.assertIn("ЗАДАНИЕ", p)
        self.assertIn("claude-lodz", p)

    def test_enrich_drops_dead_and_sets_image(self):
        res = {"https://a.pl/1": ("ok", "https://a.pl/img.jpg"), "https://b.pl/2": ("dead", None),
               "https://c.pl/3": ("unknown", None)}
        with mock.patch.object(c, "check_link", side_effect=lambda u: res[u]):
            out, dropped = c.enrich([{"url": u} for u in res], True)
        self.assertEqual(dropped, 1)
        self.assertEqual(out[0]["image"], "https://a.pl/img.jpg")
        self.assertIs(out[1]["link_ok"], False)

    def test_og_parse(self):
        body = '<meta property="og:image" content="/img/x.jpg">'
        m = c.CONTENT_RE.search(c.OG_RE.findall(body)[0])
        self.assertEqual(m.group(1), "/img/x.jpg")


if __name__ == "__main__":
    unittest.main()
