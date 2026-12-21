import json
import unittest
from email.message import Message

from cloudwall.serve import teslalab


class Request:
    def __init__(self, body=None, foreign=False):
        self.body, self.foreign, self.headers = body, foreign, Message()
        self.headers["User-Agent"] = "Tesla/2026.26"
        self.headers["Cookie"] = "secret"

    def _foreign(self):
        return self.foreign

    def _body(self, limit):
        return self.body

    def _send(self, code, body):
        self.answer = json.loads(json.dumps(body))
        return code


class TeslaLabTest(unittest.TestCase):
    def setUp(self):
        teslalab._reports.clear()
        self.addCleanup(teslalab._reports.clear)

    def test_a_report_is_kept_once_per_run_newest_first(self):
        for run, n in (("aaaaaa", 1), ("bbbbbb", 1), ("aaaaaa", 2)):
            self.assertEqual(teslalab.post(Request({"run": run, "n": n})), 200)
        r = Request()
        teslalab.get(r)
        self.assertEqual([(x["run"], x["n"]) for x in r.answer["reports"]], [("aaaaaa", 2), ("bbbbbb", 1)])

    def test_only_so_many_are_kept(self):
        for i in range(teslalab.KEEP + 3):
            teslalab.post(Request({"run": f"run{i:04d}"}))
        self.assertEqual(len(teslalab._reports), teslalab.KEEP)

    def test_a_private_header_is_named_not_shown(self):
        r = Request()
        teslalab.get(r)
        self.assertEqual(r.answer["headers"], {"shown": {"User-Agent": "Tesla/2026.26"}, "others": ["Cookie"]})
        self.assertNotIn("secret", json.dumps(r.answer))

    def test_another_sites_page_and_a_bad_report_are_refused(self):
        self.assertEqual(teslalab.post(Request({"run": "aaaaaa"}, foreign=True)), 403)
        for body in (None, {}, {"run": "../x"}, {"run": ["aaaaaa"]}):
            self.assertEqual(teslalab.post(Request(body)), 400)
        self.assertEqual(teslalab._reports, {})


if __name__ == "__main__":
    unittest.main()
