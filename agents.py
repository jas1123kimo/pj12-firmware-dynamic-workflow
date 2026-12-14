"""Trusted local actions. Optional AI advice never supplies a condition or verdict."""
from firmware import Candidate
from planner import EXPERTS
from engine import LABELS, Step


class Team:
    def __init__(self, candidate: Candidate, allow_fix, model, trace):
        self.dma = candidate
        self.allow_fix = allow_fix
        self.model = model
        self.trace = trace
        self.used = set()
        self.registry = {
            "spec": self.spec, "history": self.history, "integration": self.integration,
            "build": self.build, "test": self.test, "boundary": self.boundary,
            "repair": self.repair, "retest": self.retest, "diagnose": self.diagnose,
            "review": self.review,
        }

    def __call__(self, step: Step):
        name = step.agent
        if name in self.used or name not in self.registry:
            raise RuntimeError("呼叫未登錄或重複的 Agent")
        self.used.add(name)
        value, tone, note, facts = self.registry[name]()
        branch = (value != step.invert) if step.conditional else None
        event = dict(agent=name, label=LABELS[name], line=step.line, value=value,
                     branch=branch, tone=tone, note=note, facts=facts)
        self.trace["events"].append(event)
        if self.model and name in EXPERTS:
            event["advice"] = self.model.advise(name, facts)
        return value

    def spec(self):
        return None, "info", "舊版上限 4,096 bytes。R2 允許 1 至 8,192，超限須整筆拒絕。", {
            "controller": "SIM-A", "requirement": "R2", "baseline": 4096, "target": 8192}

    def history(self):
        return None, "info", "BUG-A17 曾把超限請求截短後搬移。8,193 bytes 應回傳 0。", {
            "issue": "BUG-A17", "risk": "truncation", "size": 8193, "expected": 0}

    def integration(self):
        return None, "warn", "irq.ack 仍需工程師驗證。這項整合待辦與 R2 長度測試分開追蹤。", {
            "pending": ["irq.ack"], "scope": "outside R2"}

    def build(self):
        ok = self.dma.build()
        kind = "C++ 編譯" if self.dma.cpp else "模擬建置"
        note = kind + ("成功，開始測試第 1 版。" if ok else "失敗，略過所有長度測試。")
        return ok, "ok" if ok else "bad", note, self.dma.builds[-1]

    def test(self):
        result = self.dma.test()
        prefix = f"第 {result['revision']} 版共測試 {result['count']:,} 筆，"
        if not result["failed"]:
            return True, "ok", prefix + "全部通過。", result
        row = result["examples"][0]
        detail = (f"{result['failed']} 筆失敗。輸入 {row['size']:,}，"
                  f"預期 {row['expected']:,}，實際 {row['actual']:,}。")
        return False, "bad", prefix + detail, result

    def boundary(self):
        ok = self.dma.isolated_boundary()
        note = ("只有 8,192 bytes 回傳 0，符合漏掉等號的特徵。" if ok else
                "失敗點不符合單一上限錯誤，不套用修正，交工程師複核。")
        t = self.dma.tests[-1]
        return ok, "warn", note, {"eligible": ok, "failed": t["failed"],
                                  "examples": t["examples"], "probes": t["probes"]}

    def repair(self):
        if not self.allow_fix:
            raise RuntimeError("尚未允許修正")
        self.dma.repair()
        return None, "info", "切換至第 2 版候選方案，將上限比較式從 < 改為 <=，準備重新驗證。", {
            "before": "bytes < 8192", "after": "bytes <= 8192", "revision": 2}

    def retest(self):
        if not self.dma.build():
            return False, "bad", "第 2 版重建失敗，無法複測。", self.dma.builds[-1]
        return self.test()

    def diagnose(self):
        failure = self.dma.builds[-1]
        note = ("找不到 missing_transfer，請核對函式宣告與名稱。" if
                failure["error"] == "missing_transfer" else "請檢查本次編譯紀錄。")
        return None, "warn", note, failure

    def review(self):
        ok = self.dma.ready()
        status = "ready_for_review" if ok else "hold"
        if ok:
            note = f"第 {self.dma.revision} 版符合 R2，可交工程師複核。"
        elif not self.dma.built:
            note = "建置未完成，暫停送審。"
        else:
            note = f"第 {self.dma.revision} 版仍有 {self.dma.tests[-1]['failed']} 筆失敗，暫停送審。"
        self.trace["status"] = status
        return None, "ok" if ok else "bad", note, {
            "status": status, "revision": self.dma.revision, "scope": "R2", "deploy": False}
