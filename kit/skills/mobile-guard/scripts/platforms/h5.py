"""h5.py — H5 / Node.js 平台的 detect 与关卡实现。"""

import json
import shlex
import shutil

from . import common
from .common import is_test_path

PLATFORM_ID = "h5"

ESLINT_CONFIGS = [
    ".eslintrc", ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json",
    ".eslintrc.yml", ".eslintrc.yaml", "eslint.config.js",
    "eslint.config.mjs", "eslint.config.cjs",
]

GATE_NOTES = {
    "compile": "npm run build → node_modules/.bin/tsc --noEmit → node --check 入口 js",
    "unit-test": "vitest / jest（npx --no-install），否则 node --test *.test.js",
    "lint": "npx --no-install eslint .（需 eslint 配置且本地安装 eslint）",
    "lockfile-integrity": "package-lock.json 与 package.json 依赖一致性",
}


def match(project):
    if (project / "package.json").is_file():
        signals = ["package.json"]
        if (project / "node_modules").is_dir():
            signals.append("node_modules/")
        return signals
    return None


def toolchain(project):
    return {
        "node": common.tool_info("node"),
        "npm": common.tool_info("npm"),
    }


def _section(cfg):
    return (cfg.get("platforms") or {}).get("h5") or {}


def _load_pkg(project):
    path = project / "package.json"
    try:
        with open(str(path), "r", encoding="utf-8") as f:
            return json.load(f), None
    except FileNotFoundError:
        return None, "package.json 不存在"
    except ValueError as e:
        return None, "package.json 解析失败: %s" % e


def _entry_scripts(project):
    entries = []
    for pattern in ["*.js", "*.mjs"]:
        for p in sorted(project.glob(pattern)):
            if p.is_file():
                entries.append(p)
    src = project / "src"
    if src.is_dir():
        for pattern in ["*.js", "*.mjs"]:
            for p in sorted(src.glob(pattern)):
                if p.is_file():
                    entries.append(p)
    return entries


def _test_files(project):
    files = []
    for p in common.iter_scan_files(project):
        rel = p.relative_to(project).as_posix()
        suffix = p.suffix.lower()
        if suffix in (".js", ".mjs", ".cjs") and is_test_path(rel):
            files.append(p)
    return sorted(files)


def compile_gate(project, cfg):
    pkg, err = _load_pkg(project)
    if err:
        return common.GateOutcome(common.STATUS_FAIL, reason=err)
    scripts = pkg.get("scripts") or {}
    if scripts.get("build"):
        if not common.tool_info("npm")["available"]:
            return common.GateOutcome(common.STATUS_SKIP,
                                      reason="TOOLCHAIN_MISSING: npm")
        cmd = common.substitute_platform(_section(cfg)["compile"]["cmd"],
                                         project)
        return common.run_external_gate("compile", cmd, project, cfg)
    tsc = project / "node_modules" / ".bin" / "tsc"
    if tsc.exists():
        cmd = "%s --noEmit" % shlex.quote(str(tsc))
        return common.run_external_gate("compile", cmd, project, cfg)
    entries = _entry_scripts(project)
    if not entries:
        return common.GateOutcome(
            common.STATUS_SKIP,
            reason="无 scripts.build / 本地 tsc / JS 入口，跳过编译检查")
    node = shutil.which("node")
    if not node:
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="TOOLCHAIN_MISSING: node")
    logs = []
    failed = False
    for entry in entries:
        cmd = "%s --check %s" % (shlex.quote(node), shlex.quote(str(entry)))
        outcome = common.run_external_gate("compile", cmd, project, cfg)
        rel = entry.relative_to(project).as_posix()
        logs.append("$ node --check %s → %s" % (rel, outcome.status))
        if outcome.status == common.STATUS_FAIL:
            failed = True
            logs.append(outcome.log)
    if failed:
        return common.GateOutcome(common.STATUS_FAIL,
                                  reason="存在语法检查失败的入口 js",
                                  log="\n".join(logs))
    return common.GateOutcome(common.STATUS_PASS,
                              reason="node --check 通过（%d 个入口）" % len(entries),
                              log="\n".join(logs))


def unit_test_gate(project, cfg):
    if not common.tool_info("node")["available"]:
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="TOOLCHAIN_MISSING: node")
    pkg, err = _load_pkg(project)
    if err:
        return common.GateOutcome(common.STATUS_FAIL, reason=err)
    dev = pkg.get("devDependencies") or {}
    deps = pkg.get("dependencies") or {}
    section = _section(cfg)
    if "vitest" in dev or "vitest" in deps:
        cmd = section["unit-test-vitest"]["cmd"]
    elif "jest" in dev or "jest" in deps:
        cmd = section["unit-test-jest"]["cmd"]
    else:
        files = _test_files(project)
        if not files:
            return common.GateOutcome(
                common.STATUS_SKIP,
                reason="未发现 vitest / jest / *.test.js，跳过单测")
        cmd = section["unit-test"]["cmd"] + " " + \
            " ".join(shlex.quote(str(f)) for f in files)
    cmd = common.substitute_platform(cmd, project)
    return common.run_external_gate("unit-test", cmd, project, cfg)


def lint_gate(project, cfg):
    if not any((project / name).is_file() for name in ESLINT_CONFIGS):
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="无 eslint 配置文件，跳过 lint")
    if not (project / "node_modules" / ".bin" / "eslint").exists():
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="TOOLCHAIN_MISSING: eslint（本地未安装）")
    cmd = common.substitute_platform(_section(cfg)["lint"]["cmd"], project)
    return common.run_external_gate("lint", cmd, project, cfg)


def _has_installed_deps(project):
    node_modules = project / "node_modules"
    if not node_modules.is_dir():
        return False
    for child in node_modules.iterdir():
        if child.name.startswith(".") or not child.is_dir():
            continue
        if child.name.startswith("@"):
            for sub in child.iterdir():
                if sub.is_dir() and (sub / "package.json").is_file():
                    return True
            continue
        if (child / "package.json").is_file():
            return True
    return False


def lockfile_gate(project, cfg):
    pkg, err = _load_pkg(project)
    if err:
        return common.GateOutcome(common.STATUS_FAIL, reason=err)
    declared = set((pkg.get("dependencies") or {}).keys()) | \
        set((pkg.get("devDependencies") or {}).keys())
    lock_path = project / "package-lock.json"
    if lock_path.is_file():
        try:
            with open(str(lock_path), "r", encoding="utf-8") as f:
                lock = json.load(f)
        except ValueError as e:
            return common.GateOutcome(common.STATUS_FAIL,
                                      reason="package-lock.json 解析失败: %s" % e)
        entry = (lock.get("packages") or {}).get("") or {}
        installed = set((entry.get("dependencies") or {}).keys()) | \
            set((entry.get("devDependencies") or {}).keys())
        drift = sorted(declared - installed)
        extra = sorted(installed - declared)
        if drift or extra:
            lines = ["package-lock.json 与 package.json 依赖不一致："]
            if drift:
                lines += ["  package.json 声明但 lock 缺失: %s" % ", ".join(drift)]
            if extra:
                lines += ["  lock 残留但 package.json 未声明: %s" % ", ".join(extra)]
            lines += ["", "修复：npm install 重新生成 package-lock.json 并提交。"]
            return common.GateOutcome(common.STATUS_FAIL,
                                      reason="lockfile 与 package.json 漂移",
                                      log="\n".join(lines))
        if declared:
            return common.GateOutcome(common.STATUS_PASS,
                                      reason="依赖锁一致（%d 项）" % len(declared))
        return common.GateOutcome(common.STATUS_PASS, reason="无依赖")
    if _has_installed_deps(project):
        return common.GateOutcome(
            common.STATUS_FAIL,
            reason="存在 node_modules 依赖但缺少 package-lock.json",
            log="修复：npm install 生成 package-lock.json 并提交，锁定依赖版本。")
    if declared:
        return common.GateOutcome(
            common.STATUS_FAIL,
            reason="package.json 声明了依赖但缺少 package-lock.json",
            log="修复：npm install 生成 package-lock.json 并提交，锁定依赖版本。")
    return common.GateOutcome(common.STATUS_PASS, reason="无依赖")
