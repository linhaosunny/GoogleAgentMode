"""harmonyos.py — HarmonyOS（hvigorw / DevEco）平台的 detect 与关卡实现。

包含自写的 JSON5 去注释解析（oh-package*.json5 用）。
"""

import json
import os
import re
import shutil

from . import common

PLATFORM_ID = "harmonyos"

DEVECO_ROOT = "/Applications/DevEco-Studio.app"
DEVECO_HVIGORW = DEVECO_ROOT + "/Contents/tools/hvigor/bin/hvigorw"
DEVECO_TOOLS_DIR = DEVECO_ROOT + "/Contents/tools"

GATE_NOTES = {
    "compile": "hvigorw assembleHap --mode module -p product=default --no-daemon",
    "unit-test": "hvigorw test -p module=<entry模块>@default --no-daemon（模块可配置）",
    "lint": "DevEco codelinter（自动查找并缓存到 .agent/gate/codelinter.path）",
    "lockfile-integrity": "oh-package-lock.json5 的 dependencies 需覆盖 oh-package.json5",
}


def match(project):
    signals = []
    for marker in ["build-profile.json5", "oh-package.json5", "app.json5",
                   "hvigorfile.ts", "hvigorfile.js"]:
        if (project / marker).is_file():
            signals.append(marker)
    if (project / "entry").is_dir():
        signals.append("entry/")
    return signals or None


def find_hvigorw():
    path = shutil.which("hvigorw")
    if path and os.access(path, os.X_OK):
        return path
    if os.path.isfile(DEVECO_HVIGORW) and os.access(DEVECO_HVIGORW, os.X_OK):
        return DEVECO_HVIGORW
    return None


def find_codelinter(project):
    """查找 codelinter；找到后缓存到 <project>/.agent/gate/codelinter.path。"""
    cache = project / ".agent" / "gate" / "codelinter.path"
    if cache.is_file():
        cached = cache.read_text(encoding="utf-8").strip()
        if cached and os.path.isfile(cached) and os.access(cached, os.X_OK):
            return cached
    candidates = [
        DEVECO_TOOLS_DIR + "/codelinter/bin/codelinter",
        DEVECO_ROOT + "/Contents/plugins/codelinter/bin/codelinter",
        DEVECO_ROOT + "/Contents/bin/codelinter",
    ]
    result = None
    search_roots = [DEVECO_TOOLS_DIR,
                    DEVECO_ROOT + "/Contents/plugins/codelinter"]
    for search_root in search_roots:
        if result or not os.path.isdir(search_root):
            continue
        for root, dirs, files in os.walk(search_root):
            depth = root[len(search_root):].count(os.sep)
            if depth >= 4:
                dirs[:] = []
                continue
            if "codelinter" in files:
                cand = os.path.join(root, "codelinter")
                if os.access(cand, os.X_OK):
                    result = cand
                    break
    if result is None:
        for cand in candidates:
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                result = cand
                break
    if result:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(result + "\n", encoding="utf-8")
    return result


def toolchain(project):
    hvigorw = find_hvigorw()
    codelinter = find_codelinter(project)
    return {
        "hvigorw": {"available": hvigorw is not None, "path": hvigorw},
        "codelinter": {"available": codelinter is not None, "path": codelinter},
        "node": common.tool_info("node"),
    }


def _section(cfg):
    return (cfg.get("platforms") or {}).get("harmonyos") or {}


def _module(cfg):
    return _section(cfg).get("module", "entry")


def strip_json5_comments(text):
    """自写 JSON5 去注释函数：剥掉 // 与 /* */ 注释，保留字符串字面量。"""
    out = []
    i, n = 0, len(text)
    in_str = False
    str_ch = ""
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == str_ch:
                in_str = False
            i += 1
            continue
        if c in "\"'":
            in_str = True
            str_ch = c
            out.append(c)
            i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1
    return "".join(out)


def parse_json5(text):
    """去注释 + 去尾逗号后按 JSON 解析；失败抛 ValueError。"""
    cleaned = strip_json5_comments(text)
    cleaned = re.sub(r",(\s*[}\]])", r"\1", cleaned)
    return json.loads(cleaned)


def _dep_keys(data):
    deps = (data or {}).get("dependencies") or {}
    return set(deps.keys())


def _check_oh_package_pair(project, pkg_rel, lock_rel, issues,
                           require_lock_without_deps=False):
    pkg_path = project / pkg_rel
    lock_path = project / lock_rel
    if not pkg_path.is_file():
        issues.append("缺少 %s" % pkg_rel)
        return
    try:
        pkg_data = parse_json5(pkg_path.read_text(encoding="utf-8",
                                                  errors="replace"))
    except ValueError as e:
        issues.append("JSON5 解析失败（%s）: %s" % (pkg_rel, e))
        return
    deps = _dep_keys(pkg_data)
    if not lock_path.is_file():
        if deps or require_lock_without_deps:
            issues.append("缺少 %s（依赖锁缺失）" % lock_rel)
        return
    try:
        lock_data = parse_json5(lock_path.read_text(encoding="utf-8",
                                                    errors="replace"))
    except ValueError as e:
        issues.append("JSON5 解析失败（%s）: %s" % (lock_rel, e))
        return
    missing = deps - _dep_keys(lock_data)
    if missing:
        issues.append("%s 的 dependencies 未被 %s 覆盖: %s"
                      % (pkg_rel, lock_rel, ", ".join(sorted(missing))))


def compile_gate(project, cfg):
    if not (project / "build-profile.json5").is_file():
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="缺 build-profile.json5，跳过 hvigorw")
    hvigorw = find_hvigorw()
    if hvigorw is None:
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="TOOLCHAIN_MISSING: hvigorw")
    cmd = common.substitute_platform(_section(cfg)["compile"]["cmd"],
                                     project, module=_module(cfg))
    return common.run_external_gate("compile", cmd, project, cfg,
                                    extra_path=os.path.dirname(hvigorw))


def unit_test_gate(project, cfg):
    hvigorw = find_hvigorw()
    if hvigorw is None:
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="TOOLCHAIN_MISSING: hvigorw")
    cmd = common.substitute_platform(_section(cfg)["unit-test"]["cmd"],
                                     project, module=_module(cfg))
    return common.run_external_gate("unit-test", cmd, project, cfg,
                                    extra_path=os.path.dirname(hvigorw))


def lint_gate(project, cfg):
    codelinter = find_codelinter(project)
    if codelinter is None:
        return common.GateOutcome(
            common.STATUS_SKIP,
            reason="未找到 codelinter（未安装 DevEco Studio），跳过 lint")
    cmd = common.substitute_platform(_section(cfg)["lint"]["cmd"],
                                     project, module=_module(cfg))
    return common.run_external_gate("lint", cmd, project, cfg,
                                    extra_path=os.path.dirname(codelinter))


def lockfile_gate(project, cfg):
    issues = []
    _check_oh_package_pair(project, "oh-package.json5",
                           "oh-package-lock.json5", issues,
                           require_lock_without_deps=True)
    if not issues:
        entry_pkg = project / "entry" / "oh-package.json5"
        if entry_pkg.is_file():
            _check_oh_package_pair(project, "entry/oh-package.json5",
                                   "entry/oh-package-lock.json5", issues)
    if issues:
        body = ["HarmonyOS 依赖锁校验失败："] + ["  - %s" % i for i in issues]
        body += ["", "修复：执行 ohpm install 生成/更新 oh-package-lock.json5 并提交。"]
        return common.GateOutcome(common.STATUS_FAIL,
                                  reason="oh-package 依赖锁缺失/不覆盖",
                                  log="\n".join(body))
    return common.GateOutcome(common.STATUS_PASS,
                              reason="oh-package-lock.json5 覆盖全部依赖")
