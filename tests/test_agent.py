"""The two-agent loop against a local fake model server (no key, no internet)."""

import copy
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent.gate import check
from agent.llm import LLM
from agent.loop import parse_store, run
from agent.settings import Settings, load

SAMPLE = json.loads((Path(__file__).resolve().parent.parent / "store.sample.json").read_text(encoding="utf-8"))
GOOD = {**SAMPLE, "name": "Tea & Co's"}


def quiet(*_):
    pass


class AgentTests(unittest.TestCase):
    usage = (10, 5)  # tokens the fake model reports for each call

    def llm(self, replies, **limits):
        replies = iter(replies)

        self.calls = 0
        usage = {"prompt_tokens": self.usage[0], "completion_tokens": self.usage[1]}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(handler):
                self.calls += 1
                handler.rfile.read(int(handler.headers["Content-Length"]))
                status, text = next(replies)
                if status == "slow":
                    time.sleep(3)
                    return
                body = json.dumps({"choices": [{"message": {"content": text}}],
                                   "usage": usage}).encode()
                handler.send_response(status)
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                handler.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return LLM(Settings("test", f"http://127.0.0.1:{server.server_address[1]}", "fake", **limits), retry_wait=0)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)

    def broken(self, **changes):
        store = copy.deepcopy(GOOD)
        store["products"][0].update(changes)
        return {gap["check"] for gap in check(store)}

    def test_gate(self):
        self.assertEqual(check(SAMPLE), [])
        self.assertIn("products[0].svg", self.broken(svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 750"><script>alert(1)</script><rect/><rect/></svg>'))
        self.assertIn("products[0].name", self.broken(name="<b>x</b>"))
        self.assertIn("products[0].price", self.broken(price="free"))
        for junk in (None, [], {}, {"products": [1] * 8, "theme": 3, "hero": []}):
            self.assertTrue(check(junk))

    def test_blocks_then_approves_a_working_store(self):
        bad = {**GOOD, "theme": {"accent": "#ffffff", "accentDark": "#ffffff"}}
        llm = self.llm([(200, json.dumps(bad)), (200, "use a darker colour"), (503, ""), (200, f"```json\n{json.dumps(GOOD)}\n```")])
        report = run("tea shop", llm, self.out, say=quiet)  # includes the real shop and dashboard audit
        self.assertEqual((report["verdict"], len(report["rounds"])), ("approved", 2))
        self.assertTrue((self.out / "store.json").is_file())
        self.assertEqual(report["tokens"], {"input": 30, "output": 15})

    def test_failed_audit_blocks(self):
        report = run("x", self.llm([(200, json.dumps(GOOD))], max_rounds=1), self.out, say=quiet, audit=lambda f: (f.name == "store.sample.json", "broken"))
        self.assertEqual((report["verdict"], report["rounds"][0]["gaps"][0]["check"]), ("blocked", "live-audit"))
        self.assertFalse((self.out / "store.json").exists())

    def test_broken_verifier_does_not_blame_the_model(self):
        report = run("x", self.llm([(200, json.dumps(GOOD))]), self.out, say=quiet, audit=lambda _: (False, "broken"))
        self.assertIn("Verifier cannot run", report["stopped"])

    def test_model_cannot_approve_itself(self):
        self.assertEqual(run("x", self.llm([(200, "APPROVED")], max_rounds=1), self.out, say=quiet)["verdict"], "blocked")

    def test_bad_key_is_reported(self):
        self.assertIn("401", run("x", self.llm([(401, "no")]), self.out, say=quiet)["stopped"])

    def test_stops_at_the_round_limit(self):
        drafts = [{**GOOD, "name": "<" * n} for n in range(1, 9)]  # different drafts, different gaps
        for n, draft in enumerate(drafts):
            draft["theme"] = {"accent": "#ffffff", "accentDark": "#ffffff"} if n % 2 else GOOD["theme"]
        replies = [reply for draft in drafts for reply in ((200, json.dumps(draft)), (200, "advice"))]
        report = run("x", self.llm(replies, max_rounds=5), self.out, say=quiet)
        self.assertEqual((len(report["rounds"]), report["verdict"]), (5, "blocked"))
        self.assertIn("round limit", report["stopped"])
        self.assertEqual(self.calls, 9)  # 5 drafts and 4 reviews, never more

    def test_stops_when_the_coder_repeats_itself(self):
        bad = json.dumps({**GOOD, "name": "<b>"})
        report = run("x", self.llm([(200, bad), (200, "advice"), (200, bad)]), self.out, say=quiet)
        self.assertIn("already blocked", report["stopped"])

    def test_stops_before_passing_the_token_limit(self):
        self.usage = (1_000, 1_500)
        report = run("x", self.llm([(200, f"junk {n}") for n in range(20)], max_total_tokens=6_000), self.out, say=quiet)
        self.assertIn("token limit", report["stopped"])
        self.assertLessEqual(sum(report["tokens"].values()), 6_000)

    def test_slow_model_times_out_and_retries(self):
        llm = self.llm([("slow", ""), ("slow", "")], request_timeout=0.4, max_retries=1)
        started = time.monotonic()
        report = run("x", llm, self.out, say=quiet)
        self.assertLess(time.monotonic() - started, 2.5)
        self.assertIn("tried 2 times", report["stopped"])

    def test_time_limit(self):
        report = run("x", self.llm([("slow", "")] * 5, max_minutes=0.01, max_retries=5), self.out, say=quiet)
        self.assertIn("time limit", report["stopped"])

    def test_config_limits_are_enforced(self):
        config = self.out / "config.txt"
        base = "LLM_API_KEY=k\nLLM_MODEL=m\nLLM_BASE_URL=https://example.com\n"
        config.write_text(base + "MAX_ROUNDS=99\nMAX_TOTAL_TOKENS=999999999\n", encoding="utf-8")
        settings = load(config)
        self.assertEqual((settings.max_rounds, settings.max_total_tokens), (5, 500_000))
        config.write_text(base + "MAX_ROUNDS=many\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            load(config)

    def test_store_id_is_a_safe_file_name(self):
        self.assertRegex(parse_store('{"name": "../../Évil"}')["id"], r"^[a-z0-9-]+$")


if __name__ == "__main__":
    unittest.main()
