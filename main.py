"""PJ12 CLI. Default: no network, no changes to source files."""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from agents import Team
from firmware import Candidate, SCENARIOS
from planner import DEFAULT_GOAL, Model, offline_plan
from report import render
from engine import MAX_BYTES, Rejected, validate, walk

PROFILES = {
    "允許一次修正": (DEFAULT_GOAL, True),
    "只做診斷": (DEFAULT_GOAL, False),
    "加查歷史與整合": ("先查 BUG-A17 歷史，再驗證 R2，最後檢查整合風險。", True),
}


def read_plan(path):
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise Rejected("流程超過 4096 bytes")
    return raw.decode("utf-8")


def run(folder, *, scenario="boundary", goal=DEFAULT_GOAL, allow_fix=False,
        cpp=False, model=None, workflow=None, plan_only=False, profile="本次執行"):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    client = Model(model) if model else None
    dma = Candidate(scenario, cpp, folder)
    source_kind = "file" if workflow else ("openai" if client else "offline")
    trace = dict(profile=profile, scenario=scenario, case=SCENARIOS[scenario],
                 goal=goal if not workflow else "重播既有流程",
                 allow_fix=allow_fix, backend="C++17" if cpp else "Python",
                 generator=source_kind, model=model, calls=client.calls if client else [],
                 builds=dma.builds, tests=dma.tests, events=[], status="incomplete")
    try:
        if not goal.strip() or len(goal) > 500:
            raise ValueError("目標長度應為 1 至 500 個字元")
        if workflow:
            source = read_plan(Path(workflow))
        elif client:
            source = client.plan(goal, allow_fix)
        else:
            source = offline_plan(goal, allow_fix)
        steps = validate(source, allow_fix)
        data = source.encode("utf-8")
        trace.update(source=source, sha256=hashlib.sha256(data).hexdigest())
        (folder / "workflow.py").write_bytes(data)
        if plan_only:
            trace["status"] = "planned"
        else:
            walk(steps, Team(dma, allow_fix, client, trace))
    except Rejected as exc:
        trace.update(status="rejected", error=str(exc))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        trace.update(status="incomplete", error=str(exc))
    (folder / "trace.json").write_text(
        json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return trace


def demo(folder, cpp=False):
    runs = []
    for profile, (goal, allow_fix) in PROFILES.items():
        for scenario in SCENARIOS:
            dest = folder / f"{len(runs) + 1:02}-{scenario}"
            runs.append(run(dest, scenario=scenario, goal=goal, allow_fix=allow_fix,
                            cpp=cpp, profile=profile))
    return runs


def main(argv=None):
    parser = argparse.ArgumentParser(description="PJ12 • SIM-A 動態韌體審查")
    parser.add_argument("--goal", help="設定審查目標")
    parser.add_argument("--scenario", choices=SCENARIOS, help="測試情境，預設 boundary")
    parser.add_argument("--allow-fix", action="store_true", help="允許切換一次模擬修正版")
    parser.add_argument("--cpp", action="store_true", help="實際編譯內附的 C++17 範例")
    parser.add_argument("--model", help="用指定 OpenAI 模型規劃及提供專家建議")
    parser.add_argument("--plan-only", action="store_true", help="只產生並驗證流程")
    parser.add_argument("--workflow", type=Path, help="載入並重新驗證既有流程")
    parser.add_argument("--demo", action="store_true", help="離線比較 3 個任務和 5 個情境")
    parser.add_argument("--out", type=Path, default=Path("output"), help="輸出根目錄")
    args = parser.parse_args(argv)
    if args.demo and (args.goal is not None or args.scenario or args.allow_fix or args.model
                      or args.workflow or args.plan_only):
        parser.error("--demo 只可搭配 --cpp 或 --out")
    if args.workflow and args.goal is not None:
        parser.error("既有流程毋須 --goal")
    if args.model is not None and not args.model.strip():
        parser.error("請指定模型名稱")
    args.out.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=args.out, prefix="run-"))
    if args.demo:
        runs = demo(folder, args.cpp)
    else:
        runs = [run(folder, scenario=args.scenario or "boundary",
                    goal=args.goal if args.goal is not None else DEFAULT_GOAL,
                    allow_fix=args.allow_fix, cpp=args.cpp, model=args.model,
                    workflow=args.workflow, plan_only=args.plan_only)]
    failed = False
    for trace in runs:
        if not args.demo and "source" in trace:
            print(trace["source"].rstrip(), "\n")
            for event in trace["events"]:
                print(f"L{event['line']:02} {event['label']} · {event['note']}")
                if "advice" in event:
                    print("    AI 建議 ·", event["advice"])
        print(trace["profile"], "/", trace["case"], "→", trace["status"])
        if "error" in trace:
            print(trace["error"], file=sys.stderr)
            failed = True
    print("輸出目錄", folder.resolve())
    if not failed and not args.plan_only:
        render(runs, folder / "report.html")
        print("互動報告", (folder / "report.html").resolve())
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
