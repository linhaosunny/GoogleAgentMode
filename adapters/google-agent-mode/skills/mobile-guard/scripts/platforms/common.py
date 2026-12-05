"""common.py — mobile-guard 通用工具与通用（跨平台）关卡实现。

仅依赖 Python 3.9+ 标准库。所有外部命令经 ``run_cmd`` 执行：
带超时、超时 kill 整个进程树、合并 stdout/stderr。
"""

import fnmatch
import hashlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import time
from pathlib import Path, PurePosixPath

SCRIPT_DIR = Path(__file__).resolve().parent          # .../scripts/platforms
SKILL_DIR = SCRIPT_DIR.parent.parent                  # .../mobile-guard
CONFIG_PATH = SKILL_DIR / "gate.config.json"
RULES_PATH = SKILL_DIR / "rules" / "secrets.patterns.json"
MANIFEST_PATH = SKILL_DIR / ".gam-protected.sha256"

STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"
STATUS_SKIP = "SKIP"

LOG_TAIL_LINES = 40          # FAIL 时在关卡下打印的原始日志行数
REPORT_MAX_LOG_LINES = 2000  # 报告（last-run.json）中最多保留的日志行数

MANIFEST_HEADER = (
    "# mobile-guard 受保护文件 sha256 清单\n"
    "# 由 `gate protect init` 生成；仅人类在评审后执行。\n"
)


class UsageError(Exception):
    """用法/配置错误 → CLI 退出码 2。"""


class GateOutcome(object):
    """单个关卡的一次执行结果。"""

    def __init__(self, status, reason="", log="", cmd=None, exit_code=None,
                 duration_ms=0):
        self.status = status
        self.reason = reason
        self.log = log
        self.cmd = cmd
        self.exit_code = exit_code
        self.duration_ms = duration_ms

    def log_tail(self):
        lines = self.log.splitlines()
        return "\n".join(lines[-REPORT_MAX_LOG_LINES:])

    def display_log(self):
        lines = self.log.splitlines()
        return "\n".join(lines[-LOG_TAIL_LINES:])


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def load_json(path):
    import json
    try:
        with open(str(path), "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise UsageError("配置文件不存在: %s" % path)
    except ValueError as e:
        raise UsageError("JSON 解析失败 %s: %s" % (path, e))


def load_config():
    return load_json(CONFIG_PATH)


def timeout_for(cfg, gate_id):
    timeouts = cfg.get("timeouts") or {}
    return int(timeouts.get(gate_id, timeouts.get("default", 120)))


def substitute(cmd, mapping):
    """替换配置 cmd 里的 ${PROJECT}/${SCHEME}/${MODULE}/${DEVICE} 占位符。

    值一律做 shell 引号处理，避免设备名/路径中的括号、空格破坏命令。
    若占位符本身被模板的单引号包裹（如 'platform=iOS Simulator,name=${DEVICE}'），
    则把整段引号内容合并成一个正确引用的 shell 词，避免嵌套单引号。
    """
    out = cmd
    for key, value in mapping.items():
        token = "${" + key + "}"
        if token not in out:
            continue
        # 占位符被单引号包裹 → 整段合并引用
        pattern = re.compile(r"'[^']*" + re.escape(token) + r"[^']*'")
        out = pattern.sub(
            lambda m, v=str(value), t=token: shlex.quote(m.group(0)[1:-1].replace(t, v)),
            out)
        # 普通占位符 → 单值引用
        out = out.replace(token, shlex.quote(str(value)))
    return out


def substitute_platform(cmd, project, scheme=None, module=None, device=None):
    """平台关卡 cmd 的占位符统一替换（四占位符契约）。

    ${PROJECT}/${SCHEME}/${MODULE}/${DEVICE}：平台解析出值的替换，没有值的
    原样保留（在返回的 cmd 里可见）。值一律经 substitute 做 shell 引号处理。
    """
    mapping = {"PROJECT": str(project)}
    if scheme:
        mapping["SCHEME"] = str(scheme)
    if module:
        mapping["MODULE"] = str(module)
    if device:
        mapping["DEVICE"] = str(device)
    return substitute(cmd, mapping)


def tool_info(name):
    path = shutil.which(name)
    return {"available": path is not None, "path": path}


def run_cmd(cmd_argv, cwd, timeout, extra_path=None):
    """执行命令；返回 (exit_code, 合并输出, timed_out)。

    start_new_session=True 建立独立进程组，超时时 killpg 杀掉整棵进程树。
    """
    env = None
    if extra_path:
        env = dict(os.environ)
        env["PATH"] = extra_path + os.pathsep + env.get("PATH", "")
    proc = subprocess.Popen(
        cmd_argv,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        env=env,
        start_new_session=True,
        universal_newlines=True,
        errors="replace",
    )
    try:
        out, _ = proc.communicate(timeout=max(1, int(timeout)))
        return proc.returncode, out or "", False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            out, _ = proc.communicate(timeout=10)
        except Exception:
            out = ""
        return 124, out or "", True


def run_external_gate(gate_id, cmd, project, cfg, cwd=None, extra_path=None):
    """跑一条外部命令型关卡：exit 0 → PASS，否则 FAIL，超时 → FAIL(TIMEOUT)。"""
    timeout = timeout_for(cfg, gate_id)
    started = time.time()
    code, out, timed_out = run_cmd(
        ["/bin/sh", "-c", cmd], cwd=(cwd or project), timeout=timeout,
        extra_path=extra_path)
    duration_ms = int((time.time() - started) * 1000)
    if timed_out:
        reason = "TIMEOUT(%ss): 已 kill 进程树" % timeout
        return GateOutcome(STATUS_FAIL, reason=reason, log=out, cmd=cmd,
                           exit_code=124, duration_ms=duration_ms)
    if code == 0:
        return GateOutcome(STATUS_PASS, reason="exit 0", log=out, cmd=cmd,
                           exit_code=0, duration_ms=duration_ms)
    return GateOutcome(STATUS_FAIL, reason="exit %s" % code, log=out, cmd=cmd,
                       exit_code=code, duration_ms=duration_ms)


def sha256_file(path):
    h = hashlib.sha256()
    with open(str(path), "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_scan_files(project, exclude_dir_names=None, exclude_file_globs=None):
    """遍历项目文件；剪掉排除目录与隐藏目录、排除匹配 glob 的文件。"""
    exclude_dir_names = set(exclude_dir_names or [])
    exclude_file_globs = list(exclude_file_globs or [])
    for root, dirs, files in os.walk(str(project)):
        dirs[:] = sorted(
            d for d in dirs
            if d not in exclude_dir_names and not d.startswith(".")
        )
        for name in sorted(files):
            if any(fnmatch.fnmatch(name, g) for g in exclude_file_globs):
                continue
            yield Path(root) / name


def read_text_safe(path, max_bytes):
    """读文本文件；过大或二进制返回 (None, 原因)。"""
    try:
        size = path.stat().st_size
    except OSError as e:
        return None, "stat-failed: %s" % e
    if size > max_bytes:
        return None, "too-large"
    try:
        with open(str(path), "rb") as f:
            head = f.read(8192)
        if b"\x00" in head:
            return None, "binary"
        with open(str(path), "r", encoding="utf-8", errors="replace") as f:
            return f.read(), None
    except OSError as e:
        return None, "read-failed: %s" % e


# ---------------------------------------------------------------------------
# 受保护文件清单（protect init / protected-config-integrity）
# ---------------------------------------------------------------------------

def protected_relpaths():
    """受保护文件相对路径列表：gate.config.json、rules/**、scripts/**。

    排除清单本身与 __pycache__/*.pyc。
    """
    paths = [SKILL_DIR / "gate.config.json"]
    for base in ("rules", "scripts"):
        for p in sorted((SKILL_DIR / base).rglob("*")):
            if not p.is_file():
                continue
            parts = p.parts
            if "__pycache__" in parts or p.suffix == ".pyc":
                continue
            paths.append(p)
    return paths


def write_manifest():
    lines = [line for line in MANIFEST_HEADER.splitlines()]
    count = 0
    for p in protected_relpaths():
        rel = p.relative_to(SKILL_DIR).as_posix()
        lines.append("%s  %s" % (sha256_file(p), rel))
        count += 1
    MANIFEST_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return count


def verify_manifest():
    """校验清单；返回 None=清单不存在，否则返回问题列表（空列表=通过）。"""
    if not MANIFEST_PATH.is_file():
        return None
    problems = []
    with open(str(MANIFEST_PATH), "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 1)
            if len(parts) != 2:
                problems.append("清单行无法解析: %s" % line)
                continue
            digest, rel = parts[0], parts[1].strip()
            target = SKILL_DIR / rel
            if not target.is_file():
                problems.append("受保护文件缺失: %s" % rel)
                continue
            if sha256_file(target) != digest:
                problems.append("哈希不符（文件被改动）: %s" % rel)
    return problems


# ---------------------------------------------------------------------------
# 通用关卡 1：protected-config-integrity
# ---------------------------------------------------------------------------

def protected_config_integrity_gate(project, cfg):
    started = time.time()
    try:
        problems = verify_manifest()
    except Exception as e:  # 清单读不出来 = 配置不可信
        return GateOutcome(STATUS_FAIL,
                           reason="受保护清单读取失败: %s" % e,
                           duration_ms=int((time.time() - started) * 1000))
    if problems is None:
        return GateOutcome(
            STATUS_SKIP,
            reason="受保护清单不存在：请由人类执行 `gate protect init` 生成",
            duration_ms=int((time.time() - started) * 1000))
    if problems:
        body = ["关卡配置被篡改："] + ["  - %s" % p for p in problems]
        body += ["", "修复：恢复被篡改的受保护文件；或由人类评审后执行 `gate protect init` 重建清单。"]
        return GateOutcome(STATUS_FAIL, reason="关卡配置被篡改",
                           log="\n".join(body),
                           duration_ms=int((time.time() - started) * 1000))
    return GateOutcome(STATUS_PASS, reason="受保护文件校验通过",
                       duration_ms=int((time.time() - started) * 1000))


# ---------------------------------------------------------------------------
# 通用关卡 2：secrets-scan（规则只来自 rules/secrets.patterns.json）
# ---------------------------------------------------------------------------

def _parse_gradle_properties(path, rel, deny_keys):
    out = []
    text, _ = read_text_safe(path, 1024 * 1024)
    if text is None:
        return out
    for idx, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("!") or "=" not in s:
            continue
        key, value = s.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key in deny_keys and value:
            out.append("%s:%d [gradle-properties-password] %s=***（非空密码硬编码）"
                       % (rel, idx, key))
    return out


def _parse_env_file(path, rel, deny_key_names):
    out = []
    text, _ = read_text_safe(path, 1024 * 1024)
    if text is None:
        return out
    for idx, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, value = s.split("=", 1)
        ku = key.strip().upper()
        value = value.strip()
        if not value or value.startswith("${"):
            continue
        if any(ku == n or ku.endswith("_" + n) for n in deny_key_names):
            out.append("%s:%d [env-secret] %s=***（.env 中非空密钥值）"
                       % (rel, idx, key.strip()))
    return out


def secrets_scan_gate(project, cfg):
    started = time.time()
    rules = load_json(RULES_PATH)

    scan = rules.get("scan") or {}
    allow_marker = scan.get("allow_marker", "gam-allow")
    max_bytes = int(scan.get("max_file_bytes", 2 * 1024 * 1024))
    exclude_dirs = scan.get("exclude_dir_names") or []
    exclude_globs = scan.get("exclude_file_globs") or []

    patterns = []
    for item in rules.get("patterns") or []:
        try:
            patterns.append((item["id"], re.compile(item["regex"])))
        except (re.error, KeyError) as e:
            raise UsageError("secrets 规则无效（%s）: %s" % (item.get("id"), e))

    extra = rules.get("extra_rules") or {}
    forbidden_globs = extra.get("forbidden_files") or []
    gp_cfg = extra.get("gradle_properties") or {}
    gp_names = set(gp_cfg.get("file_names") or [])
    gp_deny = gp_cfg.get("deny_keys") or []
    env_globs = (extra.get("env_files") or {}).get("file_globs") or []
    env_deny = [k.upper() for k in
                (extra.get("env_files") or {}).get("deny_key_names") or []]

    findings = []
    scanned = skipped = 0
    for path in iter_scan_files(project, exclude_dirs, exclude_globs):
        rel = path.relative_to(project).as_posix()
        for g in forbidden_globs:
            if fnmatch.fnmatch(path.name, g):
                findings.append("%s [forbidden-file] 命中敏感文件规则: %s"
                                % (rel, g))
                break
        if path.name in gp_names:
            findings.extend(_parse_gradle_properties(path, rel, gp_deny))
        if any(fnmatch.fnmatch(path.name, g) for g in env_globs):
            findings.extend(_parse_env_file(path, rel, env_deny))

        text, why = read_text_safe(path, max_bytes)
        if text is None:
            skipped += 1
            continue
        scanned += 1
        for idx, line in enumerate(text.splitlines(), 1):
            if allow_marker in line:
                continue
            for rule_id, pattern in patterns:
                if pattern.search(line):
                    snippet = line.strip()
                    if len(snippet) > 200:
                        snippet = snippet[:200] + "…"
                    findings.append("%s:%d [%s] %s" % (rel, idx, rule_id, snippet))

    duration_ms = int((time.time() - started) * 1000)
    if findings:
        body = ["secrets-scan 命中 %d 处：" % len(findings)] + \
               ["  " + f for f in findings]
        body += ["", "修复：改为从环境变量/密钥管理服务读取；确认是占位符的行可加 `gam-allow` 注释豁免。"]
        return GateOutcome(STATUS_FAIL,
                           reason="命中 %d 处密钥/敏感项" % len(findings),
                           log="\n".join(body), duration_ms=duration_ms)
    return GateOutcome(STATUS_PASS,
                       reason="扫描 %d 个文件（跳过 %d），无命中" % (scanned, skipped),
                       duration_ms=duration_ms)


# ---------------------------------------------------------------------------
# 通用关卡 3：test-modification
# ---------------------------------------------------------------------------

TEST_DIR_SEGMENTS = {
    "test", "tests", "__tests__", "androidtest", "androidunittest",
    "ohostest", "xctestcases",
}
TEST_NAME_SUFFIXES = (
    "tests.swift", "test.swift", "test.kt", "test.java", "tests.m",
    "tests.mm", "test.ets", "test.ts", "test.tsx", "test.js", "test.jsx",
    "test.mjs", "test.cjs", "spec.ts", "spec.tsx", "spec.js", "spec.mjs",
)
TEST_SKIP_MARKERS = [
    "XCTSkip", "@Ignore", "@Disabled", "it.skip(", "xit(",
    "describe.skip(", "test.skip(", ".only(", "@focus",
]


def is_test_path(rel_path):
    parts = PurePosixPath(rel_path.replace("\\", "/")).parts
    low = [p.lower() for p in parts]
    if any(seg in TEST_DIR_SEGMENTS for seg in low[:-1]):
        return True
    name = low[-1]
    if name.endswith(TEST_NAME_SUFFIXES):
        return True
    if ".test." in name or ".spec." in name or "_test." in name:
        return True
    return False


def _git_or_skip(project):
    git = shutil.which("git")
    if git is None:
        return None, GateOutcome(STATUS_SKIP, reason="TOOLCHAIN_MISSING: git")
    code, out, _ = run_cmd([git, "rev-parse", "--is-inside-work-tree"],
                           cwd=project, timeout=30)
    if code != 0 or out.strip() != "true":
        return git, GateOutcome(STATUS_SKIP, reason="非 git 仓库")
    return git, None


def _scan_added_lines(diff_text):
    """从 unified diff 提取新增行中带跳过/禁用标记的命中。"""
    hits = []
    current_file = None
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[len("+++ b/"):]
            continue
        if line.startswith("---") or line.startswith("+++") or \
           line.startswith("@@"):
            continue
        if line.startswith("+"):
            added = line[1:]
            for marker in TEST_SKIP_MARKERS:
                if marker in added:
                    snippet = added.strip()
                    if len(snippet) > 160:
                        snippet = snippet[:160] + "…"
                    hits.append((current_file or "未知文件", snippet, marker))
                    break
    return hits


def test_modification_gate(project, cfg):
    started = time.time()
    git, skip = _git_or_skip(project)
    if skip is not None:
        skip.duration_ms = int((time.time() - started) * 1000)
        return skip

    code, names_head, _ = run_cmd([git, "diff", "--name-only", "HEAD"],
                                  cwd=project, timeout=60)
    names_index = ""
    if code != 0:
        # 空仓库（无 HEAD）：只看暂存区
        code, names_index, _ = run_cmd([git, "diff", "--name-only", "--cached"],
                                       cwd=project, timeout=60)
        if code != 0:
            return GateOutcome(STATUS_SKIP, reason="git diff 不可用（空仓库）",
                               duration_ms=int((time.time() - started) * 1000))
    else:
        _, names_index, _ = run_cmd([git, "diff", "--name-only", "--cached"],
                                    cwd=project, timeout=60)
    diff_code, diff_text, _ = run_cmd([git, "diff", "HEAD"], cwd=project,
                                      timeout=120)
    if diff_code != 0:
        diff_code, diff_text, _ = run_cmd([git, "diff", "--cached"],
                                          cwd=project, timeout=120)

    changed = []
    for block in (names_head, names_index):
        for line in block.splitlines():
            line = line.strip()
            if line and line not in changed:
                changed.append(line)

    duration_ms = int((time.time() - started) * 1000)
    test_files = [c for c in changed if is_test_path(c)]
    hint = []
    if test_files:
        hint.append("提示：检测到测试文件改动（确认是真实修复，而非绕过关卡）：")
        hint += ["  - %s" % t for t in test_files]
    hint_text = "\n".join(hint)

    if not changed:
        reason = "无未提交改动"
        return GateOutcome(STATUS_PASS, reason=reason, log=hint_text,
                           duration_ms=duration_ms)

    hits = _scan_added_lines(diff_text) if diff_code == 0 else []
    if hits:
        body = ["以下新增行包含跳过/禁用测试的标记："]
        body += ["  %s [+%s] 命中标记 %s" % (f, text, m)
                 for (f, text, m) in hits]
        body += ["", "修复：删除 skip/.only/@focus，让测试真实执行并在代码上修复问题。"]
        return GateOutcome(STATUS_FAIL,
                           reason="测试改动引入跳过/禁用标记（%d 处）" % len(hits),
                           log="\n".join(body), duration_ms=duration_ms)
    if test_files:
        return GateOutcome(STATUS_PASS,
                           reason="测试文件有改动，未发现跳过/禁用标记",
                           log=hint_text, duration_ms=duration_ms)
    return GateOutcome(STATUS_PASS,
                       reason="%d 个文件改动，不含测试文件" % len(changed),
                       duration_ms=duration_ms)
