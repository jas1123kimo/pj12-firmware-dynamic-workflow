"""Validate a small Python grammar, then dispatch only registered Agent calls."""
import ast
from dataclasses import dataclass
from typing import Callable

LABELS = {
    "spec": "規格比對", "history": "歷史問題", "build": "建置候選版",
    "test": "完整測試", "boundary": "邊界診斷", "repair": "修正比較式",
    "retest": "重建與複測", "diagnose": "建置診斷", "integration": "整合風險",
    "review": "送審判定",
}
PREDICATES = {"build", "test", "boundary"}
MAX_BYTES = 4096


class Rejected(ValueError):
    """A syntax or policy error. No Agent may be called before validation."""


@dataclass(frozen=True)
class Step:
    agent: str
    line: int
    conditional: bool = False
    invert: bool = False
    yes: tuple = ()
    no: tuple = ()


def _parse(body, depth=0):
    if depth > 3:
        raise Rejected("最多三層 if")
    steps = []
    for node in body:
        is_if = isinstance(node, ast.If)
        if not (is_if or isinstance(node, ast.Expr)):
            raise Rejected(f"第 {node.lineno} 行僅允許 Agent 呼叫與 if")
        call = node.test if is_if else node.value
        invert = is_if and isinstance(call, ast.UnaryOp) and isinstance(call.op, ast.Not)
        if invert:
            call = call.operand
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                and call.func.id in LABELS and not call.args and not call.keywords):
            raise Rejected(f"第 {node.lineno} 行必須直接呼叫已登錄的無參數 Agent")
        name = call.func.id
        if is_if and name not in PREDICATES:
            raise Rejected(f"{name} 不可用於條件")
        if not is_if and name in {"build", "test"}:
            raise Rejected(f"{name} 結果必須用 if 判斷")
        steps.append(Step(name, node.lineno, is_if, invert,
                          _parse(node.body, depth + 1) if is_if else (),
                          _parse(node.orelse, depth + 1) if is_if else ()))
    return tuple(steps)


def walk(steps: tuple, invoke: Callable[[Step], bool | None]):
    """Both the dry run and the real run use the same branch semantics."""
    for step in steps:
        value = invoke(step)
        if step.conditional:
            if type(value) is not bool:
                raise RuntimeError(f"{step.agent} 缺少布林結果")
            walk(step.yes if value != step.invert else step.no, invoke)


def _check_route(route, built, passed, eligible, allow_fix):
    if len(route) != len(set(route)) or len(route) > len(LABELS):
        raise Rejected("單一路徑每位 Agent 最多呼叫一次")
    if not route or route[0] != "spec" or route[-1] != "review":
        raise Rejected("每條路徑都須由 spec 起始並以 review 結束")
    core = [n for n in route if n not in {"history", "integration"}]
    required = ["spec", "build"]
    if not built:
        required.append("diagnose")
    else:
        required.append("test")
        if not passed:
            required.append("boundary")
            if "repair" in core:
                if not (allow_fix and eligible):
                    raise Rejected("修正須獲授權，且只限單一上限錯誤")
                required.extend(["repair", "retest"])
    required.append("review")
    if core != required:
        raise Rejected("有路徑違反先後順序或缺少必要步驟，預期 " + " → ".join(required))


def validate(source: str, allow_fix: bool = False) -> tuple:
    """Check all reachable outcomes, including branches not taken by this fixture."""
    if not source.strip() or len(source.encode("utf-8")) > MAX_BYTES:
        raise Rejected("流程必須介於 1 至 4096 bytes")
    if not source.isascii() or any(ord(c) < 32 and c not in "\n\r" for c in source):
        raise Rejected("流程只接受 ASCII、空格與換行")
    if "\\" in source or "#" in source:
        raise Rejected("請勿使用續行符號或註解")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, OverflowError) as exc:
        raise Rejected("無法解析 Python 流程") from exc
    if sum(1 for _ in ast.walk(tree)) > 150:
        raise Rejected("流程過長")
    # One action per physical line keeps the displayed program and trace aligned.
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.lineno != node.end_lineno:
            raise Rejected("呼叫請寫在同一行")
    lines = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.stmt)]
    if len(lines) != len(set(lines)):
        raise Rejected("每行只允許一個步驟")
    steps = _parse(tree.body)
    # Enumerate ALL truth assignments. Even an invalid order (e.g. test before
    # build) cannot hide a call in a branch assumed impossible during checking.
    for built in (False, True):
        for passed in (False, True):
            for eligible in (False, True):
                route = []
                values = {"build": built, "test": passed, "boundary": eligible}

                def record(step):
                    route.append(step.agent)
                    return values.get(step.agent)

                walk(steps, record)
                _check_route(route, built, passed, eligible, allow_fix)
    return steps
