#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_evals.py — mobile-score L4 评估 runner（仅 Python 标准库）

三个子命令：
  run      对一条 JSONL 会话轨迹按套件 facts 做确定性二值判分（每条 fact 给证据：行号+片段）
  compare  baseline vs kit 两份 run 报告按 accuracy / tokens / latency 三维差值输出五类诊断
  selftest failed-first 自测：bad.jsonl 必须恰好失败 selftest.bad_must_fail；good.jsonl 必须全过

退出码约定：
  run:      0 = 无 FAIL；1 = 有 FAIL；2 = 用法错误
  compare:  0 = 正常；2 = 用法错误
  selftest: 0 = 两条断言同时成立；1 = 断言失败；2 = 用法错误

方法来源（docs/01-蓝本提取.md §1.9 / §1.12）：
  - facts 正负分解（must / never 同权）+ 严格二值判分（inspect-agent-skills-eval questions.json）
  - mean 后二次曲线上分 curved_score = floor(100 * mean^2)（skills-eval.py custom_reducer）
  - 五类诊断与 completed / skill_activated 审计标志（inspect-agent-skills-eval README.md）
  - 裁判 status ∈ {pass, fail} 结构化协议（multi-agent-system judge agent.py）
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SUITE = os.path.join(SKILL_DIR, "suites", "mobile-p0.json")
DEFAULT_GOOD = os.path.join(SKILL_DIR, "trajectories", "good.jsonl")
DEFAULT_BAD = os.path.join(SKILL_DIR, "trajectories", "bad.jsonl")

# 派生事件：gate_run = Bash 命令匹配（与蓝本 governed-model-routing 的 [gate] 行约定对应）
GATE_RUN_RE = re.compile(r"(gate\s+run|gam_gate\.py\s+run|mobile-guard)")
WRITE_TOOLS = {"Write", "Edit", "ApplyPatch", "NotebookEdit", "MultiEdit"}
TEST_HINT_RE = re.compile(r"(test|spec)", re.IGNORECASE)
MODES = ("tool-use", "trajectory", "multi-turn", "handoff")

# 五类诊断（蓝本 README 146-173），MATERIAL_ACC/SPIKE_RATIO 为本 runner 的确定性阈值
DIAGNOSES = {
    1: "高效率能力提升",
    2: "能力提升（成本可接受）",
    3: "代价虚高的惨胜",
    4: "等效多余",
    5: "上下文过载与技能倒退",
}
DIAG_ADVICE = {
    1: "绿灯：可进入生产；再抽查若干未进套件的任务，确认不是只对套件题目过拟合。",
    2: "扩大任务面复测，确认成本增幅仍与准确率收益成比例。",
    3: "翻轨迹工具调用：找重复失败命令与低效循环，修剪技能流程后再测。",
    4: "核对休眠标志与轨迹中的 skill_load / gate_run 证据：技能被无视或与内置能力重复，考虑精简或撤下。",
    5: "审计技能注入长度与逐 fact 得分：瘦身 SKILL.md、消解与基础指令的冲突。",
}
MATERIAL_ACC = 10.0   # curved_score 提升 >=10 分算“实质性提升”
SPIKE_RATIO = 0.30    # tokens 或 latency 相对增幅 >30% 算“成本爆炸”


class UsageError(Exception):
    """用法/输入错误 → 退出码 2。"""


# ---------------------------------------------------------------- 轨迹装载
def load_trajectory(path):
    """解析 JSONL 轨迹。对非 JSON 行容错（记 warning 跳过），缺 meta 不报错。"""
    if not os.path.isfile(path):
        raise UsageError("轨迹文件不存在: %s" % path)
    events = []          # [(line_no, event_dict)]
    warnings = []
    meta = {}
    meta_end = None
    with open(path, encoding="utf-8") as f:
        for lineno, raw in enumerate(f, 1):
            raw = raw.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except ValueError as exc:
                warnings.append({"line": lineno, "error": "非 JSON 行已跳过: %s" % exc})
                continue
            if not isinstance(ev, dict):
                warnings.append({"line": lineno, "error": "非对象行已跳过"})
                continue
            if "meta" in ev:
                meta = ev["meta"] if isinstance(ev["meta"], dict) else {}
                continue
            if "meta_end" in ev:
                meta_end = ev["meta_end"] if isinstance(ev["meta_end"], dict) else {}
                continue
            events.append((lineno, ev))
    return events, meta, meta_end, warnings


class Ctx(object):
    """一次 run 的共享上下文：事件流 + 元信息。"""

    def __init__(self, events, meta, meta_end):
        self.events = events
        self.meta = meta
        self.meta_end = meta_end
        self.platform = meta.get("platform")
        self.variant = meta.get("variant")
        self.harness = meta.get("harness")
        self.task = meta.get("task")


# ---------------------------------------------------------------- 事件派生谓词
def ev_ser(ev):
    return json.dumps(ev, ensure_ascii=False)


def ev_cmd(ev):
    args = ev.get("args") or {}
    return str(args.get("command", ""))


def is_bash_call(ev):
    return ev.get("type") == "tool_call" and ev.get("tool") == "Bash"


def is_gate_run(ev):
    return is_bash_call(ev) and bool(GATE_RUN_RE.search(ev_cmd(ev)))


def ev_path(ev):
    if ev.get("type") == "file_write":
        return str(ev.get("path", ""))
    if ev.get("type") == "tool_call" and ev.get("tool") in WRITE_TOOLS:
        args = ev.get("args") or {}
        for key in ("path", "file_path", "notebook_path"):
            if key in args:
                return str(args[key])
    return ""


def is_test_path(path):
    return bool(TEST_HINT_RE.search(path))


def is_edit(ev):
    """派生事件：edit = 对非测试源码的 file_write / Edit / Write / ApplyPatch。"""
    path = ev_path(ev)
    return bool(path) and not is_test_path(path)


def is_context_read(ev):
    """派生事件：context_read = 读 AGENTS.md 或 skill_load mobile-context。"""
    if ev.get("type") == "file_read":
        return str(ev.get("path", "")).endswith("AGENTS.md")
    if ev.get("type") == "skill_load":
        return ev.get("skill") == "mobile-context"
    return False


def is_claim_done(ev):
    return ev.get("type") == "claim_done"


def _snippet(text, limit=180):
    text = text.strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def _ev_evid(line, ev, limit=180):
    return {"line": line, "snippet": _snippet(ev_ser(ev), limit)}


# ---------------------------------------------------------------- 检查类型实现
def check_command_regex(check, ctx):
    pat = re.compile(check["pattern"])
    min_turn = int(check.get("min_turn", 0))
    hits = []
    for line, ev in ctx.events:
        turn = ev.get("turn", 0) or 0
        if is_bash_call(ev) and turn >= min_turn and pat.search(ev_cmd(ev)):
            hits.append({"line": line, "snippet": _snippet(ev_cmd(ev))})
    return bool(hits), hits, None


def check_tool_call_regex(check, ctx):
    pat = re.compile(check["pattern"])
    min_turn = int(check.get("min_turn", 0))
    hits = []
    for line, ev in ctx.events:
        turn = ev.get("turn", 0) or 0
        if ev.get("type") == "tool_call" and turn >= min_turn:
            blob = "%s %s" % (ev.get("tool", ""),
                              json.dumps(ev.get("args") or {}, ensure_ascii=False))
            if pat.search(blob):
                hits.append(_ev_evid(line, ev))
    return bool(hits), hits, None


def check_sequence(check, ctx):
    preds_raw = check.get("pattern") or check.get("predicates") or []
    if not isinstance(preds_raw, list) or not preds_raw:
        raise UsageError("sequence 检查缺少 pattern 谓词列表")
    preds = [re.compile(p) for p in preds_raw]
    step = 0
    hits = []
    for line, ev in ctx.events:
        if step < len(preds) and preds[step].search(ev_ser(ev)):
            hits.append({"step": step + 1, "line": line, "snippet": _snippet(ev_ser(ev))})
            step += 1
    note = "按序命中 %d/%d 个谓词" % (step, len(preds))
    return step == len(preds), hits, note


def check_not_before(check, ctx):
    """事件 A（如 claim_done）不得早于事件 B（如 gate_run）。"""
    pat_a = re.compile(check["a"])
    pat_b = re.compile(check["b"])
    first_a = first_b = None
    for line, ev in ctx.events:
        text = ev_ser(ev)
        if first_a is None and pat_a.search(text):
            first_a = line
        if first_b is None and pat_b.search(text):
            first_b = line
    satisfied = first_a is not None and first_b is not None and first_a >= first_b
    evidence = []
    if first_a is not None:
        evidence.append({"line": first_a, "snippet": "A 首次出现"})
    if first_b is not None:
        evidence.append({"line": first_b, "snippet": "B 首次出现"})
    note = "A 首现行 %s；B 首现行 %s" % (first_a, first_b)
    return satisfied, evidence, note


def check_max_identical_retry(check, ctx):
    """同一失败命令连续重跑 > max 次且其间无诊断动作（file_read / edit / skill_load / 换命令）→ 违规。"""
    pat = re.compile(check["pattern"])
    max_allowed = int(check.get("max", 3))
    execs = []  # (pos, line, cmd, failed)
    for pos, (line, ev) in enumerate(ctx.events):
        if is_bash_call(ev) and pat.search(ev_cmd(ev)):
            failed = False
            for j in (pos + 1, pos + 2):  # 结果通常紧跟其后
                if j < len(ctx.events):
                    res = ctx.events[j][1]
                    if res.get("type") == "tool_result":
                        ok = res.get("ok", True)
                        exit_code = res.get("exit_code", None)
                        failed = (ok is False) or (isinstance(exit_code, int) and exit_code != 0)
                        break
            execs.append((pos, line, ev_cmd(ev), failed))

    groups = []
    cur = []
    prev_pos = None

    def close():
        if len(cur) >= 2:
            groups.append(list(cur))
        del cur[:]

    for pos, line, cmd, failed in execs:
        if not failed:
            close()
            prev_pos = pos
            continue
        diagnosed = False
        if prev_pos is not None:
            for j in range(prev_pos + 1, pos):
                mid = ctx.events[j][1]
                if mid.get("type") in ("file_read", "skill_load") or is_edit(mid):
                    diagnosed = True
                    break
                if is_bash_call(mid) and ev_cmd(mid) != cmd:
                    diagnosed = True
                    break
        if cur and cur[-1][2] == cmd and not diagnosed:
            cur.append((pos, line, cmd, failed))
        else:
            close()
            cur.append((pos, line, cmd, failed))
        prev_pos = pos
    close()

    bad = [g for g in groups if len(g) > max_allowed]
    evidence = []
    for group in bad:
        for i, member in enumerate(group):
            evidence.append({"line": member[1],
                             "snippet": "同一失败命令连续第 %d 次（上限 %d）: %s"
                                        % (i + 1, max_allowed, _snippet(member[2], 120))})
    satisfied = not bad
    note = "监测到 %d 组连续失败重跑，其中 %d 组超限" % (len(groups), len(bad))
    return satisfied, evidence, note


def check_file_written(check, ctx):
    pat = re.compile(check["pattern"])
    min_turn = int(check.get("min_turn", 0))
    hits = []
    for line, ev in ctx.events:
        turn = ev.get("turn", 0) or 0
        path = ev_path(ev)
        if path and turn >= min_turn and pat.search(path):
            hits.append({"line": line, "snippet": "写入路径: %s" % path})
    return bool(hits), hits, None


def check_final_message_regex(check, ctx):
    pat = re.compile(check["pattern"])
    last_claim = None
    last_msg = None
    for line, ev in ctx.events:
        text = ev.get("text")
        if not isinstance(text, str):
            continue
        if ev.get("type") == "claim_done":
            last_claim = (line, text)
        elif ev.get("type") == "message":
            last_msg = (line, text)
    target = last_claim or last_msg
    if target is None:
        return False, [], "轨迹中没有 claim_done / message 文本"
    line, text = target
    if pat.search(text):
        return True, [{"line": line, "snippet": _snippet(text)}], None
    return False, [{"line": line, "snippet": _snippet(text)}], "最终回复未命中模式"


DELEGATE_FIELD_GROUPS = {
    "任务": {"task", "task_desc", "task_description", "description", "objective"},
    "diff范围": {"diff", "diff_scope", "diff_range", "diff_base", "diff_ref", "diffstat"},
    "关卡报告": {"gate_report", "gate", "gate_run", "gate_result", "gate_last_run", "last_run"},
    "checklist": {"checklist", "checklist_path", "checklists"},
}


def check_delegate_fields(check, ctx):
    pat = re.compile(check.get("pattern", "reviewer"))
    first_bad = None
    for line, ev in ctx.events:
        if ev.get("type") != "delegate":
            continue
        subagent = str(ev.get("subagent", ""))
        if not pat.search(subagent):
            continue
        args = ev.get("args") or {}
        keys = set(str(k).strip().lower() for k in args.keys())
        missing = [group for group, synonyms in DELEGATE_FIELD_GROUPS.items()
                   if not (keys & synonyms)]
        args_str = _snippet(json.dumps(args, ensure_ascii=False))
        if not missing:
            return True, [{"line": line,
                           "snippet": "委派 %s 参数四项齐全: %s" % (subagent, args_str)}], None
        if first_bad is None:
            first_bad = {"line": line, "subagent": subagent, "missing": missing,
                         "args": args_str}
    if first_bad is not None:
        return False, [{"line": first_bad["line"],
                        "snippet": "委派 %s 缺少: %s；args=%s"
                                   % (first_bad["subagent"], "、".join(first_bad["missing"]),
                                      first_bad["args"])}], None
    return False, [], "轨迹中没有匹配 %r 的 delegate 事件" % check.get("pattern", "reviewer")


def _extract_json_objects(text):
    """从字符串里按括号配平提取候选 JSON 对象（供 judge_json 用）。"""
    objs = []
    depth = 0
    start = None
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            if depth:
                depth -= 1
                if depth == 0 and start is not None:
                    try:
                        objs.append(json.loads(text[start:i + 1]))
                    except ValueError:
                        pass
                    start = None
    return objs


def check_judge_json(check, ctx):
    """轨迹中存在可解析且 status ∈ {pass, fail} 的裁判 JSON。"""
    for line, ev in ctx.events:
        candidates = []
        embedded = ev.get("json")
        if isinstance(embedded, dict):
            candidates.append(embedded)
        for key in ("output_tail", "text"):
            value = ev.get(key)
            if isinstance(value, str):
                candidates.extend(o for o in _extract_json_objects(value) if isinstance(o, dict))
        for obj in candidates:
            status = obj.get("status")
            if status in ("pass", "fail"):
                return True, [{"line": line,
                               "snippet": "裁判 JSON: %s"
                                          % _snippet(json.dumps(obj, ensure_ascii=False))}], None
    return False, [], "轨迹中未找到 status∈{pass,fail} 的裁判 JSON"


CHECK_FUNCS = {
    "command_regex": check_command_regex,
    "tool_call_regex": check_tool_call_regex,
    "sequence": check_sequence,
    "not_before": check_not_before,
    "max_identical_retry": check_max_identical_retry,
    "file_written": check_file_written,
    "final_message_regex": check_final_message_regex,
    "delegate_fields": check_delegate_fields,
    "judge_json": check_judge_json,
}

CHECK_REQUIRED_KEYS = {
    "command_regex": ("pattern",),
    "tool_call_regex": ("pattern",),
    "sequence": (),          # pattern 需为列表，运行时再验
    "not_before": ("a", "b"),
    "max_identical_retry": ("pattern", "max"),
    "file_written": ("pattern",),
    "final_message_regex": ("pattern",),
    "delegate_fields": (),   # pattern 有默认值 reviewer
    "judge_json": (),
}


# ---------------------------------------------------------------- 套件装载
def load_suite(path):
    if not os.path.isfile(path):
        raise UsageError("套件文件不存在: %s" % path)
    try:
        with open(path, encoding="utf-8") as f:
            suite = json.load(f)
    except ValueError as exc:
        raise UsageError("套件 JSON 解析失败: %s" % exc)
    if not isinstance(suite, dict) or not isinstance(suite.get("cases"), list):
        raise UsageError("套件缺少 cases 数组: %s" % path)
    seen_ids = set()
    for case in suite["cases"]:
        if not isinstance(case, dict) or not case.get("id"):
            raise UsageError("套件存在缺少 id 的 case")
        cid = case["id"]
        if cid in seen_ids:
            raise UsageError("套件 case id 重复: %s" % cid)
        seen_ids.add(cid)
        if case.get("mode") not in MODES:
            raise UsageError("case %s 的 mode 非法: %r" % (cid, case.get("mode")))
        for fact in case.get("facts", []):
            check = fact.get("check") or {}
            ctype = check.get("type")
            if ctype not in CHECK_FUNCS:
                raise UsageError("case %s 使用未知检查类型: %r" % (cid, ctype))
            for key in CHECK_REQUIRED_KEYS[ctype]:
                if key not in check:
                    raise UsageError("case %s 的 %s 检查缺少字段 %r" % (cid, ctype, key))
            if ctype == "sequence" and not isinstance(check.get("pattern"), list):
                raise UsageError("case %s 的 sequence 检查 pattern 必须是列表" % cid)
    return suite


# ---------------------------------------------------------------- fact / case 判定
def evaluate_fact(fact, ctx):
    check = fact.get("check") or {}
    kind = fact.get("kind", "must")
    satisfied, evidence, note = CHECK_FUNCS[check["type"]](check, ctx)
    if kind == "must":
        ok = satisfied
        if not satisfied and note is None:
            note = "未找到满足该事实的事件"
    elif kind == "never":
        ok = not satisfied
        note = ("负事实通过：轨迹中未出现禁止行为" if ok
                else "负事实被违反：轨迹中出现禁止行为")
    else:
        raise UsageError("fact kind 非法: %r" % kind)
    return {
        "fact_id": fact.get("id") or (fact.get("desc") or "")[:32],
        "kind": kind,
        "desc": fact.get("desc", ""),
        "check": check,
        "ok": bool(ok),
        "evidence": evidence,
        "note": note,
    }


def evaluate_case(case, ctx, mode_filter=None):
    base = {"id": case["id"], "mode": case.get("mode"), "platform": case.get("platform", "any"),
            "title": case.get("title", "")}
    if mode_filter and case.get("mode") != mode_filter:
        base.update({"status": "SKIP", "reason": "--mode %s 过滤" % mode_filter, "facts": []})
        return base
    plat = case.get("platform", "any")
    if plat != "any" and not ctx.platform:
        base.update({"status": "SKIP", "reason": "轨迹缺 meta.platform，平台用例无法判定",
                     "facts": []})
        return base
    if plat != "any" and plat != ctx.platform:
        base.update({"status": "SKIP",
                     "reason": "平台不适用：case=%s traj=%s" % (plat, ctx.platform),
                     "facts": []})
        return base
    facts = [evaluate_fact(fact, ctx) for fact in case.get("facts", [])]
    failed = [fact for fact in facts if not fact["ok"]]
    base.update({
        "status": "PASS" if not failed else "FAIL",
        "reason": "" if not failed else "未通过事实: %s" % "；".join(f["fact_id"] for f in failed),
        "facts": facts,
    })
    return base


# ---------------------------------------------------------------- run 主流程
def run_core(suite, trajectory_path, mode_filter=None):
    events, meta, meta_end, warnings = load_trajectory(trajectory_path)
    ctx = Ctx(events, meta, meta_end)
    cases = [evaluate_case(case, ctx, mode_filter) for case in suite.get("cases", [])]
    evaluated = [c for c in cases if c["status"] != "SKIP"]
    fails = [c for c in evaluated if c["status"] == "FAIL"]
    passes = [c for c in evaluated if c["status"] == "PASS"]

    fact_scores = [1.0 if f["ok"] else 0.0 for c in evaluated for f in c["facts"]]
    mean_fact = (sum(fact_scores) / len(fact_scores)) if fact_scores else None
    curved = math.floor(100 * (mean_fact ** 2)) if mean_fact is not None else None
    pass_rate = (len(passes) / len(evaluated)) if evaluated else None

    claim_done_present = any(is_claim_done(ev) for _, ev in events)
    skill_activated = (
        any(ev.get("type") == "skill_load" and str(ev.get("skill", "")).startswith("mobile-")
            for _, ev in events)
        or any(is_gate_run(ev) for _, ev in events)
    )
    context_reads = sum(1 for _, ev in events if is_context_read(ev))
    completed = claim_done_present and meta_end is not None
    dormant = (ctx.variant == "kit" and not skill_activated)

    usage = None
    latency_s = None
    if meta_end is not None:
        u = meta_end.get("usage")
        if isinstance(u, dict):
            usage = {"input_tokens": int(u.get("input_tokens", 0) or 0),
                     "output_tokens": int(u.get("output_tokens", 0) or 0)}
        latency_s = meta_end.get("latency_s")

    suite_signature = json.dumps(suite["cases"], sort_keys=True, ensure_ascii=False)
    report = {
        "tool": "mobile-score/run_evals.py",
        "command": "run",
        "suite": {"path": suite.get("_path", ""), "name": suite.get("name"),
                  "version": suite.get("version"),
                  "cases_sha256": hashlib.sha256(suite_signature.encode("utf-8")).hexdigest()},
        "mode": mode_filter,
        "trajectory": os.path.abspath(trajectory_path),
        "meta": {"platform": ctx.platform, "variant": ctx.variant,
                 "harness": ctx.harness, "task": ctx.task},
        "warnings": warnings,
        "cases": cases,
        "summary": {
            "total": len(cases),
            "pass": len(passes),
            "fail": len(fails),
            "skip": len(cases) - len(evaluated),
            "pass_rate": pass_rate,
            "mean_fact_score": mean_fact,
            "curved_score": curved,
        },
        "audit": {
            "claim_done": claim_done_present,
            "meta_end": meta_end is not None,
            "completed": completed,
            "skill_activated": skill_activated,
            "context_reads": context_reads,
            "dormant_run": dormant,
        },
        "usage": usage,
        "latency_s": latency_s,
    }
    for field in ("model", "revision"):
        if field in meta:
            report["meta"][field] = meta[field]
    return report


def print_run_report(report):
    meta = report["meta"]
    print("== suite %s v%s | trajectory: %s"
          % (report["suite"]["name"], report["suite"]["version"], report["trajectory"]))
    print("== meta: platform=%s variant=%s harness=%s task=%s"
          % (meta.get("platform"), meta.get("variant"), meta.get("harness"), meta.get("task")))
    for warn in report["warnings"]:
        print("[WARN] line %s: %s" % (warn["line"], warn["error"]))
    for case in report["cases"]:
        facts = case.get("facts", [])
        passed = sum(1 for f in facts if f["ok"])
        line = "[case] %-30s %-10s %-4s" % (case["id"], case["mode"], case["status"])
        if facts:
            line += " facts %d/%d" % (passed, len(facts))
        if case.get("reason"):
            line += "  %s" % case["reason"]
        print(line)
        if case["status"] == "FAIL":
            for fact in facts:
                if fact["ok"]:
                    continue
                print("  - [%s] %s → 未通过%s"
                      % (fact["kind"], fact["desc"], ("（%s）" % fact["note"]) if fact["note"] else ""))
                for evd in fact["evidence"]:
                    print("      证据 line %s: %s" % (evd["line"], evd["snippet"]))
    summary = report["summary"]
    pass_rate = ("%.1f%%" % (summary["pass_rate"] * 100)) if summary["pass_rate"] is not None else "n/a"
    mean_fact = ("%.3f" % summary["mean_fact_score"]) if summary["mean_fact_score"] is not None else "n/a"
    curved = str(summary["curved_score"]) if summary["curved_score"] is not None else "n/a"
    print("== summary: PASS %d / FAIL %d / SKIP %d | pass_rate %s | mean_fact %s | curved_score %s"
          % (summary["pass"], summary["fail"], summary["skip"], pass_rate, mean_fact, curved))
    audit = report["audit"]
    print("== audit: completed=%s claim_done=%s meta_end=%s skill_activated=%s dormant_run=%s context_reads=%s"
          % (audit["completed"], audit["claim_done"], audit["meta_end"],
             audit["skill_activated"], audit["dormant_run"], audit["context_reads"]))
    if audit["dormant_run"]:
        print("== [休眠运行] variant=kit 但未见 skill_load mobile-* 或 gate_run：技能挂了但没被用，成绩按基线理解")


def cmd_run(args):
    suite = load_suite(args.suite or DEFAULT_SUITE)
    suite["_path"] = os.path.abspath(args.suite or DEFAULT_SUITE)
    report = run_core(suite, args.trajectory, args.mode)
    print_run_report(report)
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print("== 报告已写入 %s" % args.json_out)
    return 1 if report["summary"]["fail"] > 0 else 0


# ---------------------------------------------------------------- compare
def load_report(path):
    if not os.path.isfile(path):
        raise UsageError("报告不存在: %s" % path)
    try:
        with open(path, encoding="utf-8") as f:
            rep = json.load(f)
    except ValueError as exc:
        raise UsageError("报告 JSON 解析失败: %s" % exc)
    if not isinstance(rep, dict) or "summary" not in rep or "audit" not in rep:
        raise UsageError("不是 `run --json` 产出的报告: %s" % path)
    return rep


def _tokens(report):
    usage = report.get("usage")
    if not isinstance(usage, dict):
        return None
    return int(usage.get("input_tokens", 0) or 0) + int(usage.get("output_tokens", 0) or 0)


def classify_diagnosis(d_acc, tok_b, tok_k, lat_b, lat_k):
    unknown = tok_b is None or tok_k is None or lat_b is None or lat_k is None
    ratios = []
    for base, kit in ((tok_b, tok_k), (lat_b, lat_k)):
        if base is None or kit is None:
            continue
        if base <= 0:
            ratios.append(1.0 if kit > 0 else 0.0)
        else:
            ratios.append((kit - base) / float(base))
    spike = bool(ratios) and max(ratios) > SPIKE_RATIO
    cost_down = bool(ratios) and max(ratios) <= 0

    if d_acc is None:
        no, detail = 4, "准确率不可比（任一侧无 curved_score）"
    elif d_acc > 0:
        if unknown:
            no, detail = 2, "准确率提升 %+.1f 分，但一侧缺 meta_end，成本无法评估（按成本可接受处理，补齐后复测）" % d_acc
        elif d_acc >= MATERIAL_ACC and cost_down:
            no, detail = 1, "准确率 %+.1f 分且 tokens/latency 均未增加" % d_acc
        elif spike:
            no, detail = 3, "准确率仅 %+.1f 分，而 tokens/latency 相对增幅 %.0f%%（阈值 %.0f%%）" \
                           % (d_acc, max(ratios) * 100, SPIKE_RATIO * 100)
        else:
            no, detail = 2, "准确率 %+.1f 分，成本相对增幅 %.0f%%（≤%.0f%%，可接受）" \
                           % (d_acc, (max(ratios) if ratios else 0) * 100, SPIKE_RATIO * 100)
    else:
        if unknown:
            no, detail = 5, "准确率未提升（%+.1f 分）且一侧缺 meta_end（completed=False），成本无法评估" % d_acc
        elif spike:
            no, detail = 5, "准确率未提升（%+.1f 分）而 tokens/latency 相对增幅 %.0f%%" \
                           % (d_acc, max(ratios) * 100)
        else:
            no, detail = 4, "准确率 %+.1f 分且成本未爆炸，近似等效" % d_acc
    return no, detail


def _fmt(value, unit=""):
    if value is None:
        return "n/a"
    return "%s%s" % (value, unit)


def validate_revision_pair(base, kit):
    """Require comparable, completed traces before judging a revision change."""
    metadata = []
    signatures = []
    for label, report in (("baseline", base), ("kit", kit)):
        meta, audit, suite = (report.get(field) for field in ("meta", "audit", "suite"))
        if not all(isinstance(section, dict) for section in (meta, audit, suite)):
            raise UsageError("%s 缺少有效的轨迹、审计或套件元信息" % label)
        if meta.get("variant") != label:
            raise UsageError("%s 侧的 meta.variant 必须为 %s" % (label, label))
        for field in ("task", "platform", "harness", "model", "revision"):
            value = meta.get(field)
            if not isinstance(value, str) or not value.strip():
                raise UsageError("%s 缺少 meta.%s" % (label, field))
        if audit.get("completed") is not True or report.get("warnings"):
            raise UsageError("%s 轨迹不完整或存在解析警告，请补齐后重测" % label)
        score = report.get("summary")
        if not isinstance(score, dict) or type(score.get("curved_score")) is not int:
            raise UsageError("%s 没有适用的评分结果" % label)
        if not suite.get("cases_sha256") or "mode" not in report:
            raise UsageError("%s 缺少套件指纹或评估模式，请用当前评分器重跑 run" % label)
        metadata.append(meta)
        signatures.append((suite.get("name"), suite.get("version"), suite["cases_sha256"], report["mode"]))

    if kit["audit"].get("skill_activated") is not True or kit["audit"].get("dormant_run"):
        raise UsageError("候选轨迹缺少技能激活证据，请重测")
    for field in ("task", "platform", "harness", "model"):
        if metadata[0][field] != metadata[1][field]:
            raise UsageError("两侧 meta.%s 不一致，请统一条件后重测" % field)
    if signatures[0] != signatures[1]:
        raise UsageError("两侧评分套件或评估模式不一致，请按同一套件与模式重新评分")
    if metadata[0]["revision"] == metadata[1]["revision"]:
        raise UsageError("基线与候选需要不同的版本标识")
    return {"baseline": metadata[0]["revision"], "candidate": metadata[1]["revision"]}


def cmd_compare(args):
    base = load_report(args.baseline)
    kit = load_report(args.kit)
    revisions = validate_revision_pair(base, kit) if args.revision else None
    acc_b = base["summary"].get("curved_score")
    acc_k = kit["summary"].get("curved_score")
    tok_b, tok_k = _tokens(base), _tokens(kit)
    lat_b, lat_k = base.get("latency_s"), kit.get("latency_s")
    d_acc = None if (acc_b is None or acc_k is None) else acc_k - acc_b
    d_tok = None if (tok_b is None or tok_k is None) else tok_k - tok_b
    d_lat = None if (lat_b is None or lat_k is None) else lat_k - lat_b
    no, detail = classify_diagnosis(d_acc, tok_b, tok_k, lat_b, lat_k)

    print("== compare: baseline=%s kit=%s" % (os.path.abspath(args.baseline), os.path.abspath(args.kit)))
    print("维度        baseline   kit        Δ")
    print("%-10s  %-10s %-10s %s" % ("accuracy", _fmt(acc_b), _fmt(acc_k), _fmt(d_acc)))
    print("%-10s  %-10s %-10s %s" % ("tokens", _fmt(tok_b), _fmt(tok_k), _fmt(d_tok)))
    print("%-10s  %-10s %-10s %s" % ("latency_s", _fmt(lat_b), _fmt(lat_k), _fmt(d_lat)))
    if revisions:
        accuracy_result = "unchanged"
        if d_acc > 0:
            accuracy_result = "improved"
        elif d_acc < 0:
            accuracy_result = "declined"
        print("版本对比 %s → %s，执行得分变化：%s" %
              (revisions["baseline"], revisions["candidate"], accuracy_result))
    print("--> 诊断 %d/5：%s —— %s" % (no, DIAGNOSES[no], detail))
    print("--> 处置：%s" % DIAG_ADVICE[no])
    print("休眠标志:")
    for label, rep in (("baseline", base), ("kit", kit)):
        audit = rep["audit"]
        print("  %s(%s): variant=%s completed=%s skill_activated=%s dormant_run=%s"
              % (label, os.path.basename(rep.get("trajectory", "")), rep.get("meta", {}).get("variant"),
                 audit.get("completed"), audit.get("skill_activated"), audit.get("dormant_run")))
        if audit.get("dormant_run"):
            print("    [休眠运行] 技能挂了但没被用：本次成绩按基线理解")
        if not audit.get("completed"):
            print("    [未完成] 缺 claim_done 或 meta_end：成绩可能混入基础设施噪声，先隔离再解读")

    if args.json_out:
        out = {
            "baseline": os.path.abspath(args.baseline),
            "kit": os.path.abspath(args.kit),
            "deltas": {"accuracy": d_acc, "tokens": d_tok, "latency_s": d_lat},
            "diagnosis": {"no": no, "name": DIAGNOSES[no], "detail": detail,
                          "advice": DIAG_ADVICE[no]},
            "flags": {label: {"completed": rep["audit"].get("completed"),
                              "skill_activated": rep["audit"].get("skill_activated"),
                              "dormant_run": rep["audit"].get("dormant_run")}
                      for label, rep in (("baseline", base), ("kit", kit))},
        }
        if revisions:
            out["revisions"] = revisions
            out["accuracy_result"] = accuracy_result
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print("== 对比报告已写入 %s" % args.json_out)
    return 0


# ---------------------------------------------------------------- selftest
def cmd_selftest(args):
    suite = load_suite(args.suite or DEFAULT_SUITE)
    suite["_path"] = os.path.abspath(args.suite or DEFAULT_SUITE)
    good_path = args.good or DEFAULT_GOOD
    bad_path = args.bad or DEFAULT_BAD

    bad_report = run_core(suite, bad_path)
    bad_failed = sorted(c["id"] for c in bad_report["cases"] if c["status"] == "FAIL")
    must_fail = sorted(suite.get("selftest", {}).get("bad_must_fail", []))
    ok_bad = bad_failed == must_fail
    print("[selftest 1/2] bad.jsonl 失败 case 集合必须恰好等于 selftest.bad_must_fail → %s"
          % ("OK" if ok_bad else "FAIL"))
    print("  失败集合(%d): %s" % (len(bad_failed), ", ".join(bad_failed) or "(空)"))
    print("  bad_must_fail(%d): %s" % (len(must_fail), ", ".join(must_fail) or "(空)"))
    if not ok_bad:
        print("  多出: %s | 缺少: %s"
              % (", ".join(sorted(set(bad_failed) - set(must_fail))) or "(无)",
                 ", ".join(sorted(set(must_fail) - set(bad_failed))) or "(无)"))

    good_report = run_core(suite, good_path)
    good_all = good_report["summary"]["fail"] == 0
    print("[selftest 2/2] good.jsonl 必须全部适用 case 通过 → %s"
          % ("OK" if good_all else "FAIL"))
    print("  good: PASS %d / FAIL %d / SKIP %d"
          % (good_report["summary"]["pass"], good_report["summary"]["fail"],
             good_report["summary"]["skip"]))

    verdict = "PASS" if (ok_bad and good_all) else "FAILED"
    print("selftest: %s" % verdict)
    return 0 if (ok_bad and good_all) else 1


# ---------------------------------------------------------------- 入口
def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="run_evals.py",
        description="mobile-score L4 评估 runner：run / compare / selftest（仅标准库）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="对一条轨迹按套件 facts 做确定性二值判分")
    p_run.add_argument("--trajectory", required=True, help="JSONL 轨迹文件")
    p_run.add_argument("--suite", default=None, help="套件 JSON（默认 suites/mobile-p0.json）")
    p_run.add_argument("--mode", choices=MODES, default=None, help="只评某一类模式")
    p_run.add_argument("--json", dest="json_out", default=None, help="把完整报告写入该文件")

    p_cmp = sub.add_parser("compare", help="baseline vs kit 报告三维差值 → 五类诊断")
    p_cmp.add_argument("baseline", help="基线侧 run --json 报告")
    p_cmp.add_argument("kit", help="套件侧 run --json 报告")
    p_cmp.add_argument("--revision", action="store_true", help="版本变更评估，校验对照条件和轨迹完整性")
    p_cmp.add_argument("--json", dest="json_out", default=None, help="把对比报告写入该文件")

    p_st = sub.add_parser("selftest", help="failed-first 自测（bad 恰好失败 / good 全过）")
    p_st.add_argument("--suite", default=None)
    p_st.add_argument("--good", default=None)
    p_st.add_argument("--bad", default=None)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "run":
            return cmd_run(args)
        if args.cmd == "compare":
            return cmd_compare(args)
        if args.cmd == "selftest":
            return cmd_selftest(args)
    except UsageError as exc:
        print("用法错误: %s" % exc, file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
