import json
import shutil
import subprocess
import unittest
from pathlib import Path

UTIL = Path(__file__).resolve().parent.parent / "cloudwall" / "web" / "js" / "util.js"
LINUX = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36"


def browser(ua=LINUX, touches=16, brands=("Chromium", "Not(A:Brand")):
    return {"userAgent": ua, "maxTouchPoints": touches, "userAgentData": {"brands": [{"brand": b, "version": "1"} for b in brands]}}


@unittest.skipUnless(shutil.which("node"), "needs Node")
class CarTest(unittest.TestCase):
    def test_a_tesla_is_known_by_name_or_by_its_screen(self):
        cases = {
            "names itself": (dict(browser(LINUX + " Tesla/2026.26.100.1", 10), userAgentData=None), True),
            "names nothing": (browser(), True),
            "another made-up brand": (browser(brands=("Not_A Brand", "Chromium")), True),
            "a third": (browser(brands=("Not.A/Brand", "Chromium")), True),
            "a Linux PC's touchscreen": (browser(touches=10), False),
            "no touch": (browser(touches=0), False),
            "Google Chrome": (browser(brands=("Chromium", "Google Chrome", "Not(A:Brand")), False),
            "Windows": (browser(LINUX.replace("X11; Linux x86_64", "Windows NT 10.0; Win64; x64")), False),
            "Android": (browser(LINUX.replace("X11; Linux x86_64", "Linux; Android 10; K")), False),
            "says no brands": (dict(browser(), userAgentData=None), False),
        }
        script = (f"import {{ isTesla }} from {json.dumps(UTIL.as_uri())};"
                  f"console.log(JSON.stringify({json.dumps([c[0] for c in cases.values()])}.map((n) => isTesla(n))));")
        out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(dict(zip(cases, json.loads(out.stdout))), {k: v[1] for k, v in cases.items()})


if __name__ == "__main__":
    unittest.main()
