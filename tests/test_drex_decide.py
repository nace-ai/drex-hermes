"""Unit tests for the Hermes drex_decide plugin, replaying real Drex responses from tests/fixtures.

Run: python3 -m unittest discover -s tests -v   (from the repo root)
Stdlib only. A stub HTTP server stands in for Drex; no network, no real key.
"""

import importlib.util
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
FIXTURES = HERE / "fixtures"

spec = importlib.util.spec_from_file_location("drex_plugin", PLUGIN / "__init__.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

FAKE_KEY = "test-key-not-real"


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


class Stub:
    """Serves queued (status, headers, body) replies and records requests."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []
        stub = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                stub.requests.append(
                    {"path": self.path, "headers": dict(self.headers), "body": json.loads(self.rfile.read(n))}
                )
                status, headers, body = stub.replies.pop(0) if stub.replies else (500, {}, "{}")
                payload = body if isinstance(body, str) else json.dumps(body)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(payload.encode())

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Base(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)
        os.environ["DREX_API_KEY"] = FAKE_KEY
        os.environ.pop("DREX_MODEL", None)
        os.environ.pop("DREX_BASE_URL", None)
        self.sleeps = []
        plugin._sleep = self.sleeps.append
        self.stubs = []

    def tearDown(self):
        for s in self.stubs:
            s.close()
        os.environ.clear()
        os.environ.update(self._env)

    def stub(self, replies):
        s = Stub(replies)
        self.stubs.append(s)
        os.environ["DREX_BASE_URL"] = s.url
        return s


class FixtureTests(Base):
    def test_fixtures_pass_through_unchanged(self):
        for name in ("noul", "choice", "score", "mixed"):
            with self.subTest(name):
                req = fixture(f"{name}.request.json")
                resp = fixture(f"{name}.response.json")
                s = self.stub([(200, {}, resp)])
                out = plugin.drex_decide({"state": req["state"], "questions": req["questions"]})
                self.assertEqual(json.loads(out), resp)
                sent = s.requests[0]
                self.assertEqual(sent["path"], "/v1/systemone")
                self.assertEqual(sent["body"], req)  # model defaults to drex-latest
                self.assertEqual(sent["headers"]["Authorization"], f"Bearer {FAKE_KEY}")
                self.assertEqual(sent["headers"]["X-Nace-Client"], "drex-hermes/0.1.0")
                self.assertEqual(sent["headers"]["User-Agent"], "drex-hermes/0.1.0")

    def test_model_precedence(self):
        req = fixture("noul.request.json")
        s = self.stub([(200, {}, {"ok": 1}), (200, {}, {"ok": 1})])
        os.environ["DREX_MODEL"] = "drex-max-v1.2"
        plugin.drex_decide({"state": req["state"], "questions": req["questions"]})
        plugin.drex_decide({"state": req["state"], "questions": req["questions"], "model": "drex-latest"})
        self.assertEqual([r["body"]["model"] for r in s.requests], ["drex-max-v1.2", "drex-latest"])

    def test_state_is_not_truncated(self):
        big = "x" * 200_000
        s = self.stub([(200, {}, {"ok": 1})])
        plugin.drex_decide({"state": big, "questions": {"a": {"type": "noul", "instructions": "q"}}})
        self.assertEqual(len(s.requests[0]["body"]["state"]), 200_000)

    def test_api_error_fixtures(self):
        cases = [
            (422, {"error": {"type": "invalid_request_error", "message": "questions: must contain at least one question"}, "request_id": "r"},
             "questions: must contain at least one question"),
            (422, {"error": {"type": "invalid_request_error", "message": "unknown model; use drex-latest"}}, "unknown model; use drex-latest"),
            (401, {"error": {"type": "authentication_error", "message": "bad key"}}, "Drex rejected the API key"),
        ]
        for status, body, expect in cases:
            with self.subTest(status=status):
                self.stub([(status, {}, body)])
                out = json.loads(plugin.drex_decide({"state": "s", "questions": {"a": {"type": "noul", "instructions": "q"}}}))
                self.assertEqual(out, {"error": expect})


class ValidationTests(Base):
    def run_bad(self, args, expect):
        s = self.stub([])
        out = json.loads(plugin.drex_decide(args))
        self.assertIn(expect, out["error"])
        self.assertEqual(s.requests, [], "no network call for invalid input")

    NOUL = {"type": "noul", "instructions": "q"}

    def test_empty_state(self):
        for st in ("", "   ", None, 5):
            self.run_bad({"state": st, "questions": {"a": self.NOUL}}, "state:")

    def test_no_questions(self):
        self.run_bad({"state": "s", "questions": {}}, "questions: must contain at least one question")
        self.run_bad({"state": "s"}, "questions: must contain at least one question")

    def test_choice_without_criteria(self):
        for crit in (None, {}, [], "x"):
            q = {"type": "choice", "instructions": "q"}
            if crit is not None:
                q["criteria"] = crit
            self.run_bad({"state": "s", "questions": {"pick": q}}, "questions.pick.criteria")

    def test_score_without_criteria(self):
        for crit in (None, [], {}, {"a": "b"}):
            q = {"type": "score", "instructions": "q"}
            if crit is not None:
                q["criteria"] = crit
            self.run_bad({"state": "s", "questions": {"sev": q}}, "questions.sev.criteria")

    def test_unknown_type_and_instructions(self):
        self.run_bad({"state": "s", "questions": {"a": {"type": "maybe", "instructions": "q"}}}, "questions.a.type")
        self.run_bad({"state": "s", "questions": {"a": {"type": "noul"}}}, "questions.a.instructions")


class KeyTests(Base):
    def test_missing_key(self):
        s = self.stub([])
        del os.environ["DREX_API_KEY"]
        out = json.loads(plugin.drex_decide({"state": "s", "questions": {"a": {"type": "noul", "instructions": "q"}}}))
        self.assertEqual(out, {"error": "DREX_API_KEY is not set"})
        self.assertEqual(s.requests, [])

    def test_key_never_in_output(self):
        self.stub([(401, {}, {"error": {"message": f"bad {FAKE_KEY}"}})])
        out = plugin.drex_decide({"state": "s", "questions": {"a": {"type": "noul", "instructions": "q"}}})
        self.assertNotIn(FAKE_KEY, out)


class RetryTests(Base):
    ARGS = {"state": "s", "questions": {"a": {"type": "noul", "instructions": "q"}}}

    def test_503_then_success(self):
        resp = fixture("noul.response.json")
        s = self.stub([(503, {}, {}), (200, {}, resp)])
        self.assertEqual(json.loads(plugin.drex_decide(self.ARGS)), resp)
        self.assertEqual(len(s.requests), 2)
        self.assertEqual(self.sleeps, [1])

    def test_gives_up_after_two_retries(self):
        s = self.stub([(500, {}, {}), (502, {}, {}), (503, {}, {}), (200, {}, {})])
        out = json.loads(plugin.drex_decide(self.ARGS))
        self.assertIn("error", out)
        self.assertEqual(len(s.requests), 3)
        self.assertEqual(self.sleeps, [1, 2])

    def test_401_does_not_retry(self):
        s = self.stub([(401, {}, {"error": {"message": "x"}}), (200, {}, {})])
        plugin.drex_decide(self.ARGS)
        self.assertEqual(len(s.requests), 1)
        self.assertEqual(self.sleeps, [])

    def test_422_does_not_retry(self):
        s = self.stub([(422, {}, {"error": {"message": "x"}}), (200, {}, {})])
        plugin.drex_decide(self.ARGS)
        self.assertEqual(len(s.requests), 1)

    def test_429_honours_retry_after(self):
        resp = fixture("noul.response.json")
        s = self.stub([(429, {"Retry-After": "7"}, {}), (200, {}, resp)])
        self.assertEqual(json.loads(plugin.drex_decide(self.ARGS)), resp)
        self.assertEqual(self.sleeps, [7.0])
        self.assertEqual(len(s.requests), 2)

    def test_network_error_retries_then_reports(self):
        os.environ["DREX_BASE_URL"] = "http://127.0.0.1:1"  # nothing listens
        out = json.loads(plugin.drex_decide(self.ARGS))
        self.assertIn("error", out)
        self.assertEqual(self.sleeps, [1, 2])

    def test_non_json_success_is_an_error_result(self):
        self.stub([(200, {}, "<html>")])
        self.assertIn("error", json.loads(plugin.drex_decide(self.ARGS)))


class RegistrationTests(unittest.TestCase):
    def test_register_declares_tool_and_skill(self):
        calls = {"tool": [], "skill": []}

        class Ctx:
            def register_tool(self, **kw):
                calls["tool"].append(kw)

            def register_skill(self, name, path, description=""):
                calls["skill"].append((name, Path(path)))

        plugin.register(Ctx())
        tool = calls["tool"][0]
        self.assertEqual(tool["name"], "drex_decide")
        self.assertEqual(tool["requires_env"], ["DREX_API_KEY"])
        self.assertEqual(tool["schema"]["name"], "drex_decide")
        self.assertTrue(calls["skill"][0][1].exists())
        # handler tolerates the extra context kwargs Hermes may inject
        os.environ.pop("DREX_API_KEY", None)
        out = json.loads(tool["handler"]({"state": "s", "questions": {"a": {"type": "noul", "instructions": "q"}}}, task_id="t"))
        self.assertIn("DREX_API_KEY", out["error"])


class ClientNameTest(unittest.TestCase):
    def test_client_names_this_package_and_its_version(self):
        import tomllib

        meta = tomllib.loads((PLUGIN / "pyproject.toml").read_text())["project"]
        self.assertEqual(plugin.CLIENT, f"{meta['name']}/{meta['version']}")


if __name__ == "__main__":
    unittest.main()
