#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gam PreToolUse 守门钩子（L2 强制钩子模板，默认关闭）。

职责（Google 四层 Guard 硬规则之一）：
    绝不让 Agent 修改关卡配置 / 规则 / 脚本 / 钩子（gam-hooks、kit/hooks）。

适配范围（同时适配 ZCode 与 Codex 两种宿主）：
    Codex 的差异有两处：其文件编辑工具 apply_patch（CODEX_PATCH_TOOL）的补丁
    文本在 tool_input.command（不是 tool_input.patch），由 APPLY_PATCH_HEADER_RE
    在 collect_arg_paths / run 第 1 步解析，且 apply_patch 跳过第 2 步 Bash 写
    算子扫描（补丁正文常见 > / =>）；其事件带 turn_id（is_codex_event 判定），
    其 Bash 命令出现 "*** Begin Patch" 或独立 apply_patch 单词时也按写算子处理
    （has_write_operator 的 codex 参数）。事件无 turn_id 且 tool_name 不是
    apply_patch 时走原 ZCode 路径，行为不变。

硬规则：
    - 从 stdin 读事件 JSON；**绝不向 stdout 输出任何内容**（stdout 会被
      ZCode 当作钩子输出协议严格校验，多一个键都算失败）。
    - 只用退出码表达结果：0 放行、2 拦截（PreToolUse 的 deny）。
    - 捕获自身一切异常并 fail-open（exit 0），警告写 stderr。

用法：
    python3 pre_tool_use_guard.py [--gate <gate 路径>]
"""

import json
import os
import re
import subprocess
import sys

# 文件类工具：参数里的文件路径命中受保护集合即拦截。
FILE_TOOLS = ("Write", "Edit", "ApplyPatch", "NotebookEdit")

# 写操作算子：Bash 命令需“受保护路径 + 写算子”同时命中才拦截。
WORD_OPERATORS = ("tee", "sed -i", "rm", "mv", "cp", "truncate", "chmod", "install")
SUBSTR_OPERATORS = (">>", ">", "git checkout", "git restore")

# 命令串 / patch 文本里尽力提取的路径形 token（以 / 或 ~ 开头）。
PATH_TOKEN_RE = re.compile(r"""[~/][^\s'"`<>|;()&]+""")
# patch 文本的 diff 头：+++ b/<path> / --- a/<path>
DIFF_HEADER_RE = re.compile(r"^(?:\+\+\+|---)[ \t]+(?:[ab]/)?([^\s]+)", re.MULTILINE)

# Codex 的补丁工具名：补丁文本在 tool_input.command（而非 tool_input.patch）。
CODEX_PATCH_TOOL = "apply_patch"
# Codex 补丁头：*** Add File: / *** Update File: / *** Delete File: / *** Move to: <path>
APPLY_PATCH_HEADER_RE = re.compile(
    r"^\*\*\*[ \t]+(?:Add File|Update File|Delete File|Move to):[ \t]+([^\s]+)",
    re.MULTILINE,
)

# 相对路径段正则（Bash 分支第二道匹配，对整条命令串直接匹配，不依赖 token 提取）：
# gam-hooks / kit/hooks / rules / scripts 也匹配"目录本身"（后跟 / 或位于结尾），
# 但不匹配更长的相邻名字（如 rules.bak、gam-hooks.old），与绝对路径按段匹配口径一致。
RELATIVE_PROTECTED_RE = re.compile(
    r"(?<![\w.\-])"
    r"(?:"
    r"mobile-guard/(?:gate\.config\.json|\.gam-protected\.sha256"
    r"|rules(?:/|(?![\w.\-]))|scripts(?:/|(?![\w.\-])))"
    r"|gam-hooks(?:/|(?![\w.\-]))"
    r"|kit/hooks(?:/|(?![\w.\-]))"
    r")"
)

# python 内联写文件指示（算子表的补充）：open(..., 'w'/'a'/'x'/带 + 的写模式)。
# 拦住 `python3 -c "open('受保护路径','w')"` 这类不含任何 shell 写算子的绕过；
# 纯读模式（'r'/'rb'）不命中。
OPEN_WRITE_RE = re.compile(
    r"\bopen\s*\([^()]*,\s*(?:mode\s*=\s*)?[\'\"](?:[wax]|r\+)[bxt+]*[\'\"]"
)

# gate protect check 的调用预算（钩子整体 timeoutMs=8000，预算压在 6s 内）。
GATE_CHECK_LIMIT = 4
GATE_CHECK_TIMEOUT_S = 1.5
MAX_CANDIDATE_PATHS = 64


def warn(message):
    sys.stderr.write("[gam] " + message + "\n")


def deny(path, label="受保护路径"):
    sys.stderr.write(
        "[gam] " + label + "：" + path + "。关卡配置/规则/脚本/钩子由人类维护，"
        "Agent 不得修改；如确需变更，停下来向用户说明。\n"
    )
    return 2


def read_event():
    try:
        raw = sys.stdin.read()
    except Exception as exc:
        warn("pre_tool_use_guard: 读取 stdin 失败（%s），跳过检查（fail-open）。" % exc)
        return None
    if not raw.strip():
        warn("pre_tool_use_guard: stdin 为空，跳过检查（fail-open）。")
        return None
    try:
        event = json.loads(raw)
    except ValueError as exc:
        warn("pre_tool_use_guard: stdin 不是合法 JSON（%s），跳过检查（fail-open）。" % exc)
        return None
    if not isinstance(event, dict):
        warn("pre_tool_use_guard: stdin JSON 不是对象，跳过检查（fail-open）。")
        return None
    return event


def pick_str(obj, keys):
    if not isinstance(obj, dict):
        return ""
    for key in keys:
        value = obj.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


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


class GateChecker(object):
    """`gate protect check --path <p>`：退出 1 即受保护；gate 出错不阻塞。"""

    def __init__(self, gate):
        self.base = gate_launcher(gate) + ["protect", "check"]
        self.calls = 0

    def is_protected(self, path):
        if self.calls >= GATE_CHECK_LIMIT:
            return False
        self.calls += 1
        try:
            proc = subprocess.run(
                self.base + ["--path", path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=GATE_CHECK_TIMEOUT_S,
            )
        except Exception:
            return False
        return proc.returncode == 1


def normalize(raw_path, cwd):
    """~ 展开；相对路径按项目目录解析成绝对路径。"""
    expanded = os.path.expanduser(raw_path)
    if not os.path.isabs(expanded):
        expanded = os.path.join(cwd, expanded)
    return os.path.normpath(expanded)


def is_own_protected(path):
    """内置受保护模式（绝对路径、按路径段匹配，任意前缀/深度）。"""
    segments = [seg for seg in path.split(os.sep) if seg]
    count = len(segments)
    for index, seg in enumerate(segments):
        if seg == "mobile-guard" and index + 1 < count:
            nxt = segments[index + 1]
            if nxt in ("gate.config.json", ".gam-protected.sha256", "rules", "scripts"):
                return True
        if seg == "gam-hooks":
            return True
        if seg == "kit" and index + 1 < count and segments[index + 1] == "hooks":
            return True
    return False


def is_codex_event(event):
    """Codex 事件特有 turn_id（非空字符串）；ZCode 事件没有该字段。"""
    value = event.get("turn_id") if isinstance(event, dict) else None
    return isinstance(value, str) and bool(value)


def has_write_operator(command, codex=False):
    # Codex 专属：带补丁的 Bash 命令（heredoc 喂 apply_patch）也算写操作。
    if codex:
        if "*** Begin Patch" in command:
            return True
        if re.search(r"(?<![\w.\-])apply_patch(?![\w\-])", command):
            return True
    for op in SUBSTR_OPERATORS:
        if op in command:
            return True
    for op in WORD_OPERATORS:
        pattern = r"(?<![\w.\-])" + re.escape(op) + r"(?![\w\-])"
        if re.search(pattern, command):
            return True
    if OPEN_WRITE_RE.search(command):
        return True
    return False


def collect_arg_paths(args, tool=None):
    """从工具参数解析文件路径（含 edits[].file_path、patch 文本尽力解析）。

    Codex 的 apply_patch：补丁文本在 args["command"]，同样尽力解析。
    """
    paths = []

    def add(value):
        if isinstance(value, str) and value.strip():
            paths.append(value.strip())

    if not isinstance(args, dict):
        return paths
    for key in ("file_path", "filePath", "path"):
        add(args.get(key))
    edits = args.get("edits")
    if isinstance(edits, list):
        for edit in edits:
            if isinstance(edit, dict):
                for key in ("file_path", "filePath", "path"):
                    add(edit.get(key))
    if tool == CODEX_PATCH_TOOL:
        command_patch = args.get("command")
        if isinstance(command_patch, str) and command_patch:
            for match in APPLY_PATCH_HEADER_RE.finditer(command_patch):
                add(match.group(1))
            for match in DIFF_HEADER_RE.finditer(command_patch):
                add(match.group(1))
            for match in PATH_TOKEN_RE.finditer(command_patch):
                add(match.group(0))
    patch = args.get("patch")
    if isinstance(patch, str) and patch:
        for match in DIFF_HEADER_RE.finditer(patch):
            add(match.group(1))
        for match in PATH_TOKEN_RE.finditer(patch):
            add(match.group(0))
    return paths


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
            warn("pre_tool_use_guard: --gate 缺少参数值，忽略（fail-open）。")
            break
        warn("pre_tool_use_guard: 忽略未知参数 %r。" % arg)
        index += 1

    event = read_event()
    if event is None:
        return 0

    tool = pick_str(event, ("tool_name", "toolName", "tool"))

    args = None
    command = None
    for key in ("tool_input", "input", "arguments", "params"):
        candidate = event.get(key)
        if isinstance(candidate, dict):
            args = candidate
            break
        if isinstance(candidate, str) and candidate and command is None:
            command = candidate
    if isinstance(args, dict) and isinstance(args.get("command"), str) and args["command"]:
        command = args["command"]
    if args is None:
        args = {}

    cwd = event.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        cwd = (
            os.environ.get("ZCODE_PROJECT_DIR")
            or os.environ.get("CLAUDE_PROJECT_DIR")
            or os.getcwd()
        )

    checker = None
    if gate:
        if os.path.isfile(gate):
            checker = GateChecker(gate)
        else:
            warn("pre_tool_use_guard: --gate 文件不存在（%s），仅用内置模式。" % gate)

    def protected_hit(raw_path):
        path = normalize(raw_path, cwd)
        # 规定顺序：先问 gate（若可用，退出 1 即受保护），再叠加内置模式。
        if checker is not None and checker.is_protected(path):
            return path
        if is_own_protected(path):
            return path
        return None

    arg_paths = list(dict.fromkeys(collect_arg_paths(args, tool)))[:MAX_CANDIDATE_PATHS]

    # 1) 文件类工具，或参数里带文件路径：任一路径命中即拦截。
    #    Codex 的 apply_patch 也按文件类工具处理（路径在此全量检查）。
    if tool in FILE_TOOLS or tool == CODEX_PATCH_TOOL or arg_paths:
        for raw_path in arg_paths:
            hit = protected_hit(raw_path)
            if hit:
                return deny(hit)

    # 2) Bash 命令：受保护路径 + 写操作算子同时命中才拦截；只读命令放行。
    #    Codex 的 apply_patch 跳过本步：补丁正文出现 > / => 很常见，不代表写
    #    受保护文件（路径已在第 1 步全量检查过）。Codex 事件（带 turn_id）
    #    额外把 "*** Begin Patch" / 独立 apply_patch 单词视作写算子。
    if (
        tool != CODEX_PATCH_TOOL
        and isinstance(command, str)
        and command
        and has_write_operator(command, codex=is_codex_event(event))
    ):
        # 2a) 绝对路径：token 提取后逐个匹配（gate + 内置模式，保持原逻辑）。
        tokens = list(dict.fromkeys(
            match.group(0) for match in PATH_TOKEN_RE.finditer(command)
        ))
        for token in tokens[:MAX_CANDIDATE_PATHS]:
            hit = protected_hit(token)
            if hit:
                return deny(hit)

        # 2b) 相对路径段正则：对整条命令串直接匹配（不依赖 token 提取），
        #     拦住 `echo x > mobile-guard/gate.config.json`、`rm -rf gam-hooks`
        #     这类相对路径写受保护文件的绕过；两道匹配取并集。
        rel = RELATIVE_PROTECTED_RE.search(command)
        if rel:
            return deny(rel.group(0), "命令串引用了受保护的关卡/钩子路径")

    return 0


def main():
    try:
        code = run()
    except Exception as exc:  # 兜底：任何自身异常都放行。
        try:
            warn("pre_tool_use_guard: 自身异常（%r），fail-open 放行。" % exc)
        except Exception:
            pass
        code = 0
    sys.exit(code)


if __name__ == "__main__":
    main()
