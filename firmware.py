"""Independent test oracle plus Python simulator and optional trusted C++ fixture."""
import shutil
import subprocess
from pathlib import Path

SCENARIOS = {
    "boundary": "上限漏等號", "clean": "首次全通過", "compile-error": "編譯失敗",
    "oversize": "超限被截短", "regression": "修正後回歸失敗",
}
LIMIT = 8192
INPUTS = (*range(-1, LIMIT + 2), 2_147_483_647)
CPP = Path(__file__).resolve().parent / "firmware" / "dma.cpp"
DEFINES = {"compile-error": "BROKEN_BUILD", "oversize": "TRUNCATE_OVERSIZE",
           "boundary": "EXCLUDE_LIMIT", "regression": "REGRESSION", "clean": "CLEAN"}


def transfer(n, variant):
    if variant == "oversize" and n > LIMIT:
        return LIMIT
    if variant == "regression" and n == 4096:
        return 0
    within = n < LIMIT if variant == "boundary" else n <= LIMIT
    return n if n > 0 and within else 0


class Candidate:
    def __init__(self, scenario, cpp, workdir):
        if scenario not in SCENARIOS:
            raise ValueError("未知測試情境")
        self.scenario = scenario
        self.cpp = cpp
        self.workdir = Path(workdir)
        self.revision = 1
        self.built = False
        self.builds = []
        self.tests = []

    @property
    def variant(self):
        if self.scenario == "regression":
            return "boundary" if self.revision == 1 else "regression"
        return self.scenario if self.revision == 1 else "clean"

    @property
    def binary(self):
        return self.workdir / f"candidate-{self.revision}"

    def build(self):
        if self.cpp:
            compiler = shutil.which("c++")
            if not compiler:
                raise ValueError("找不到 c++，請先安裝 C++17 編譯器或移除 --cpp")
            cmd = [compiler, "-std=c++17", "-D" + DEFINES[self.variant], str(CPP),
                   "-o", str(self.binary)]
            proc = subprocess.run(cmd, capture_output=True, timeout=25)
            self.built = proc.returncode == 0
            log = proc.stderr.decode(errors="replace")
            (self.workdir / f"build-{self.revision}.log").write_text(log, encoding="utf-8")
            reason = "missing_transfer" if "missing_transfer" in log else "compiler_error"
        else:
            self.built = self.variant != "compile-error"
            reason = "missing_transfer"
        self.builds.append(dict(revision=self.revision, ok=self.built,
                                error=None if self.built else reason))
        return self.built

    def test(self):
        if not self.built:
            raise RuntimeError("尚未完成建置")
        if self.cpp:
            proc = subprocess.run([str(self.binary.resolve())], check=True,
                                  capture_output=True, timeout=5, text=True)
            pairs = [tuple(map(int, row.split())) for row in proc.stdout.splitlines()]
            if any(len(p) != 2 for p in pairs) or tuple(p[0] for p in pairs) != INPUTS:
                raise ValueError("測試輸入的順序或筆數有誤")
        else:
            pairs = [(n, transfer(n, self.variant)) for n in INPUTS]
        failures, probes = [], []
        for n, value in pairs:
            expected = n if 1 <= n <= LIMIT else 0
            row = dict(size=n, expected=expected, actual=value)
            if value != expected:
                failures.append(row)
            if LIMIT - 1 <= n <= LIMIT + 1:
                probes.append(row)
        result = dict(revision=self.revision, count=len(pairs), failed=len(failures),
                      examples=failures[:5], probes=probes)
        self.tests.append(result)
        return result

    def isolated_boundary(self):
        t = self.tests[-1]
        return (self.revision == t["revision"] == 1 and t["count"] == len(INPUTS)
                and t["failed"] == 1
                and t["examples"] == [dict(size=LIMIT, expected=LIMIT, actual=0)])

    def repair(self):
        if not self.isolated_boundary():
            raise RuntimeError("不符合修正條件")
        self.revision += 1
        self.built = False

    def ready(self):
        if not self.built or not self.tests or not self.builds:
            return False
        last, build = self.tests[-1], self.builds[-1]
        return (build["ok"] and last["revision"] == build["revision"] == self.revision
                and last["count"] == len(INPUTS) and last["failed"] == 0)
