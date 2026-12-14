from pathlib import Path
import unittest

from engine import Rejected, validate, walk
from planner import offline_plan

FIX = offline_plan("R2", True)
READ = offline_plan("R2", False)
EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "inspect_after_build.py"


class EngineTests(unittest.TestCase):
    def test_reject_unsupported_syntax_even_if_not_reached(self):
        for statement in ("import sys", "x = 3", "while True: pass", "for x in []: pass",
                          "obj.test()", "history(7)", "foo()", "print('a')", "pass",
                          "history(*[])", "lambda: history()", "if True: history()",
                          "if test() or build(): history()", "history(); integration()",
                          "history(\n        )", "try: history()\n        finally: review()"):
            with self.subTest(statement=statement), self.assertRaises(Rejected):
                validate(FIX.replace("history()", statement), True)

    def test_all_paths_even_if_clean(self):
        for src in [FIX.replace("diagnose()", "history()"),
                    FIX.replace("retest()", "history()"),
                    FIX.replace("if boundary()", "if not boundary()"),
                    FIX.replace("if not test()", "if test()"),
                    FIX.replace("else:\n    diagnose()", ""),
                    FIX.replace("spec()", "review()"),
                    FIX + "history()\n", FIX.replace("review()", "spec()"),
                    READ.replace("history()", "boundary()"),
                    READ.replace("    if not test():", "    test()\n    if not test():"),
                    "spec()\nreview()\n", "spec()\nif spec():\n    review()"]:
            with self.subTest(src=src), self.assertRaises(Rejected):
                validate(src, True)

    def test_limits(self):
        for src in ["", "  ", "\x00", "\n" * 4097 + READ, READ + "# end",
                    READ.replace("test()", "test(\\\n)"), "spec()\n" * 120,
                    READ.replace("history()", "未知()"), READ.replace("    ", "\t")]:
            with self.subTest(src=src), self.assertRaises(Rejected):
                validate(src)

    def test_permission_checked_on_replay(self):
        with self.assertRaises(Rejected):
            validate(FIX)
        validate(FIX, True)
        validate(READ)
        validate(READ, True)

    def test_alternative_branch_shape(self):
        steps = validate(EXAMPLE.read_text(), True)
        reached = []

        def call(s):
            reached.append(s.agent)
            return s.agent != "build"

        walk(steps, call)
        self.assertEqual(reached, ["spec", "build", "diagnose", "review"])

    def test_non_boolean_guard_rejected(self):
        with self.assertRaises(RuntimeError):
            walk(validate(READ), lambda step: "false")

    def test_goal_changes_source_and_order(self):
        source = offline_plan("先查 BUG-A17 再檢查整合", True)
        self.assertLess(source.index("history()"), source.index("build()"))
        self.assertGreater(source.index("integration()"), source.index("retest()"))
        self.assertNotEqual(source, FIX)
        validate(source, True)
        self.assertNotIn("repair()", offline_plan("只診斷", True))
