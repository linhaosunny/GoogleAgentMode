#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gam Stop 关卡钩子（L2 强制钩子模板，默认关闭）。

会话结束（ZCode Stop 事件）时运行 mobile-guard 关卡 fast 级：
    - gate 退出 0 或 2（用法错误）→ exit 0 放行。
    - gate 退出 1 → 把 gate 的 stdout+stderr 原文写到 stderr（前缀一行
      `[gam] 关卡未通过，请继续修复后结束：`），然后 exit 2 请求继续会话
      （ZCode 最多允许 Stop 被要求继续 3 次）。
    - 同一项目目录连续 >=3 次失败 → 不再 exit 2，改为 exit 0 + stderr 提示，
      交给用户处理；gate 通过时清零。计数写在
      `<项目目录>/.agent/gate/stop-hook.state.json`。

硬规则：
    - **绝不向 stdout 输出任何内容**（stdout 会被 ZCode 严格 JSON 校验）。
    - 捕获自身一切异常并 fail-open（exit 0），警告写 stderr。

用法：
    python3 stop_gate.py --gate <gate 路径>
"""

import json
import os
import subprocess
import sys
from pathlib import Path

GATE_TIMEOUT_S = 120
FAIL_LIMIT = 3
STATE_FILE = os.path.join(".agent", "gate", "stop-hook.state.json")
ROLES_CONFIG_RELPATH = os.path.join(".gam", "roles.json")


def warn(message):
    sys.stderr.write("[gam] " + message + "\n")


def gate_launcher(gate):
    """gate 是 Python 脚本时用 sys.executable 启动，否则直接执行。"""
    head = b""
    try:
        with open(gate, "rb") as handle:
            head = handle.read(160)
    except OSError:
        pass
    first_line = head.split(b"\n", 1)[0] if head else b""
    is_python = gate.endswith(".py") or (
        first_line.startswith(b"#!") and b"python" in first_line
    )
    if is_python:
        return [sys.executable, gate]
    return [gate]


def load_failures(state_path):
    try:
        with open(state_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        count = int(data.get("consecutive_failures", 0))
        return count if count > 0 else 0
    except Exception:
        return 0


def save_failures(state_path, count):
    try:
        os.makedirs(os.path.dirname(state_path), exist_ok=True)
        tmp_path = state_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump({"consecutive_failures": count}, handle)
        os.replace(tmp_path, state_path)
    except Exception as exc:
        warn("stop_gate: 状态文件写入失败（%s），继续。" % exc)


def roles_config_adopted(cwd):
    """Use the worktree root when it has a Git marker; otherwise use cwd."""
    current = Path(cwd).resolve()
    root = next((ancestor for ancestor in (current, *current.parents)
                 if (ancestor / ".git").exists()), current)
    try:
        (root / ROLES_CONFIG_RELPATH).lstat()
    except FileNotFoundError:
        return False
    except OSError:
        # Let the role planner diagnose an inaccessible configuration.
        return True
    return True


def run():
    gate = None
    argv = sys.argv[1:]
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--gate":
            if index + 1 < len(argv):
                gate = argv[index + 1]
                index += 2
                continue
            warn("stop_gate: --gate 缺少参数值。")
            break
        warn("stop_gate: 忽略未知参数 %r。" % arg)
        index += 1

    if not gate:
        warn("stop_gate: 未提供 --gate，跳过关卡（fail-open）。")
        return 0
    if not os.path.isfile(gate):
        warn("stop_gate: gate 不存在（%s），跳过关卡（fail-open）。" % gate)
        return 0

    event = {}
    try:
        raw = sys.stdin.read()
    except Exception:
        raw = ""
    if raw.strip():
        try:
            data = json.loads(raw)
        except ValueError as exc:
            warn("stop_gate: 事件不是合法 JSON（%s），按空事件处理（fail-open）。" % exc)
            data = {}
        if isinstance(data, dict):
            event = data
        else:
            warn("stop_gate: 事件 JSON 不是对象，按空事件处理。")

    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        cwd = (
            os.environ.get("ZCODE_PROJECT_DIR")
            or os.environ.get("CLAUDE_PROJECT_DIR")
            or os.getcwd()
        )

    if roles_config_adopted(cwd):
        warn("stop_gate: 检测到 .gam/roles.json（角色模式），Stop 不代跑关卡；"
             "请按角色阶段显式调用 gate run 生成交接报告。"
             "（roles.json 的校验由角色入口 CLI 负责）")
        return 0

    state_path = os.path.join(cwd, STATE_FILE)
    failures = load_failures(state_path)

    command = gate_launcher(gate) + ["run", "--project", cwd, "--level", "fast"]
    try:
        proc = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=GATE_TIMEOUT_S,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        warn("stop_gate: 关卡超过 %d 秒未完成，跳过（fail-open）。" % GATE_TIMEOUT_S)
        return 0
    except OSError as exc:
        warn("stop_gate: 无法运行 gate（%s），跳过（fail-open）。" % exc)
        return 0
    except Exception as exc:
        warn("stop_gate: 运行 gate 异常（%r），跳过（fail-open）。" % exc)
        return 0

    code = proc.returncode
    if code == 0:
        save_failures(state_path, 0)  # gate 通过 → 清零。
        return 0
    if code == 2:
        warn("stop_gate: gate 用法错误（exit 2），跳过关卡（fail-open）。")
        return 0
    if code == 1:
        failures += 1
        save_failures(state_path, failures)
        if failures >= FAIL_LIMIT:
            warn("已连续 %d 次未通过关卡，停止自动重试，交给用户处理。" % FAIL_LIMIT)
            return 0
        sys.stderr.write("[gam] 关卡未通过，请继续修复后结束：\n")
        for stream in (proc.stdout, proc.stderr):
            if stream:
                sys.stderr.write(stream)
                if not stream.endswith("\n"):
                    sys.stderr.write("\n")
        return 2

    warn("stop_gate: gate 退出码异常（%d），跳过（fail-open）。" % code)
    return 0


def main():
    try:
        code = run()
    except Exception as exc:  # 兜底：任何自身异常都放行。
        try:
            warn("stop_gate: 自身异常（%r），fail-open 放行。" % exc)
        except Exception:
            pass
        code = 0
    sys.exit(code)


if __name__ == "__main__":
    main()
