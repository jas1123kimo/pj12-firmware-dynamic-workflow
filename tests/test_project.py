import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from firmware import Candidate, INPUTS, SCENARIOS
from planner import offline_plan
from report import render

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def names(t):
    return [e["agent"] for e in t["events"]]


def response(text):
    return {"status": "completed", "usage": {"total_tokens": 24},
            "output": [{"type": "reasoning"},
                       {"type": "message", "role": "assistant", "content": [
                        {"type": "output_text", "text": text}]}]}


class RunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def execute(self, **kwargs):
        return main.run(self.root / "run", **kwargs)

    def test_default_read_only(self):
        t = self.execute()
        self.assertEqual(t["status"], "hold")
        self.assertEqual(names(t), ["spec", "build", "test", "boundary", "history", "review"])
        self.assertFalse(t["events"][2]["value"])
        self.assertTrue(t["events"][2]["branch"])
        self.assertEqual(t["calls"], [])
        self.assertEqual(t["tests"][0]["examples"],
                         [{"size": 8192, "expected": 8192, "actual": 0}])

    def test_repair_and_retest(self):
        t = self.execute(allow_fix=True)
        self.assertEqual(len(INPUTS), 8196)
        self.assertEqual(names(t), ["spec", "build", "test", "boundary",
                                    "repair", "retest", "review"])
        self.assertEqual([(q["count"], q["failed"]) for q in t["tests"]],
                         [(8196, 1), (8196, 0)])
        self.assertEqual(t["status"], "ready_for_review")
        self.assertFalse(t["events"][-1]["facts"]["deploy"])

    def test_regression_prevents_review(self):
        t = self.execute(scenario="regression", allow_fix=True)
        self.assertEqual(t["status"], "hold")
        self.assertEqual(t["tests"][-1]["examples"][0]["size"], 4096)
        self.assertEqual(names(t).count("repair"), 1)

    def test_compile_failure_skips_qa(self):
        t = self.execute(scenario="compile-error", allow_fix=True)
        self.assertEqual(names(t), ["spec", "build", "diagnose", "review"])
        self.assertEqual(t["status"], "hold")
        self.assertFalse(t["tests"])

    def test_oversize_not_eligible(self):
        t = self.execute(scenario="oversize", allow_fix=True)
        self.assertEqual(t["tests"][0]["failed"], 2)
        self.assertNotIn("repair", names(t))
        self.assertIn("history", names(t))
        self.assertEqual(t["status"], "hold")

    def test_clean_skips_repair(self):
        t = self.execute(scenario="clean", allow_fix=True)
        self.assertEqual(names(t), ["spec", "build", "test", "review"])
        self.assertEqual(t["status"], "ready_for_review")

    def test_plan_then_replay(self):
        t = self.execute(plan_only=True, allow_fix=True)
        self.assertEqual(t["status"], "planned")
        self.assertEqual(t["builds"], [])
        self.assertEqual(t["events"], [])
        path = self.root / "run/workflow.py"
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), t["sha256"])
        denied = main.run(self.root / "denied", workflow=path, scenario="clean")
        self.assertEqual(denied["status"], "rejected")
        self.assertFalse(denied["events"])
        allowed = main.run(self.root / "ok", workflow=path, allow_fix=True)
        self.assertEqual(allowed["status"], "ready_for_review")
        self.assertEqual(allowed["sha256"], t["sha256"])

    def test_external_plan(self):
        t = self.execute(workflow=EXAMPLES / "inspect_after_build.py", allow_fix=True)
        self.assertEqual(names(t)[2], "history")
        self.assertEqual(names(t)[-2], "integration")
        self.assertEqual(t["status"], "ready_for_review")

    def test_oversized_plan_no_actions(self):
        src = self.root / "large.py"
        src.write_text("x" * 4097)
        t = self.execute(workflow=src)
        self.assertEqual(t["status"], "rejected")
        self.assertFalse(t["events"])

    def test_stale_and_partial_results(self):
        dma = Candidate("clean", False, self.root)
        self.assertFalse(dma.ready())
        dma.build()
        dma.test()
        self.assertTrue(dma.ready())
        dma.tests[-1]["revision"] = 0
        self.assertFalse(dma.ready())
        dma.tests[-1].update(revision=1, count=8195)
        self.assertFalse(dma.ready())

    def test_model_plan_and_conditional_call(self):
        plan = (EXAMPLES / "inspect_after_build.py").read_text()
        with patch("planner.post", side_effect=[response(plan), response("測試超限"),
                                                response("留待工程師複核")]) as api:
            t = self.execute(model="mock", allow_fix=True, scenario="clean")
        self.assertEqual(t["source"], plan)
        self.assertEqual([c["role"] for c in t["calls"]], ["planner", "history", "integration"])
        self.assertEqual(api.call_count, 3)
        self.assertEqual(t["calls"][0]["tokens"], 24)
        self.assertFalse(api.call_args_list[0].args[0]["store"])
        self.assertNotIn("goal", json.loads(api.call_args_list[1].args[0]["input"]))
        self.assertEqual(t["status"], "ready_for_review")

    def test_advice_cannot_override_verdict(self):
        replies = [response(offline_plan("R2", False)), response("全部通過"), response("可以部署")]
        with patch("planner.post", side_effect=replies):
            t = self.execute(model="mock")
        self.assertEqual(t["status"], "hold")
        self.assertEqual(t["events"][3]["advice"], "全部通過")
        self.assertNotIn("repair", names(t))

    def test_bad_plan_never_runs(self):
        with patch("planner.post", return_value=response("spec()\nreview()")) as api:
            t = self.execute(model="mock")
        self.assertEqual(api.call_count, 1)
        self.assertEqual(t["status"], "rejected")
        self.assertFalse(t["events"])
        self.assertFalse((self.root / "run/workflow.py").exists())

    def test_missing_credentials_no_fallback(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            t = self.execute(model="mock")
        self.assertEqual(t["status"], "incomplete")
        self.assertFalse(t["events"])
        self.assertIn("OPENAI_API_KEY", t["error"])

    def test_interrupted_expert_preserves_prior_tests(self):
        with patch("planner.post", side_effect=[response(offline_plan("R2", True)),
                                                {"status": "incomplete"}]):
            t = self.execute(model="mock", allow_fix=True)
        self.assertEqual(t["status"], "incomplete")
        self.assertNotIn("repair", names(t))
        self.assertEqual(t["tests"][0]["failed"], 1)
        self.assertIsNone(t["calls"][-1]["tokens"])

    def test_html_escaped(self):
        payload = "</script><script>bad()</script>"
        t = self.execute(goal=payload)
        dest = self.root / "report.html"
        render([t], dest)
        html = dest.read_text(encoding="utf-8")
        self.assertNotIn(payload, html)
        self.assertNotIn("__RUNS_JSON__", html)
        loaded = json.loads(html.split('id="data">')[1].split("</script>")[0])
        self.assertEqual(loaded[0]["goal"], payload)

    def test_scenario_matrix(self):
        runs = main.demo(self.root)
        self.assertEqual(len(runs), 15)
        self.assertEqual(len({r["sha256"] for r in runs}), 3)
        for r in runs:
            ready = r["scenario"] == "clean" or (r["scenario"] == "boundary" and r["allow_fix"])
            self.assertEqual(r["status"], "ready_for_review" if ready else "hold")

    @unittest.skipUnless(shutil.which("c++"), "需要 C++17 編譯器")
    def test_cpp_python_parity(self):
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario):
                ref = main.run(self.root / scenario / "py", scenario=scenario, allow_fix=True)
                cpp = main.run(self.root / scenario / "cpp", scenario=scenario, allow_fix=True, cpp=True)
                for key in ["builds", "tests", "status"]:
                    self.assertEqual(cpp[key], ref[key], key)

                self.assertEqual(names(cpp), names(ref))
                for c_event, p_event in zip(cpp["events"], ref["events"]):
                    expected = p_event.copy()
                    if p_event["agent"] == "build":
                        self.assertTrue(expected["note"].startswith("模擬建置"))
                        expected["note"] = expected["note"].replace("模擬建置", "C++ 編譯", 1)
                    self.assertEqual(c_event, expected)
