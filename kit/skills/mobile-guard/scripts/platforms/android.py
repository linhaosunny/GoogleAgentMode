"""android.py — Android / Gradle 平台的 detect 与关卡实现。"""

import os
import shutil

from . import common

PLATFORM_ID = "android"

GATE_NOTES = {
    "compile": "./gradlew assembleDebug --no-daemon",
    "unit-test": "./gradlew testDebugUnitTest --no-daemon",
    "lint": "./gradlew lintDebug --no-daemon",
    "lockfile-integrity": "gradle.lockfile / gradle/verification-metadata.xml",
}


def match(project):
    signals = []
    for marker in ["settings.gradle.kts", "settings.gradle",
                   "build.gradle.kts", "build.gradle", "gradlew",
                   "gradle.properties"]:
        if (project / marker).exists():
            signals.append(marker)
    if (project / "app").is_dir():
        signals.append("app/")
    return signals or None


def toolchain(project):
    gradlew = project / "gradlew"
    gradlew_ok = gradlew.exists() and os.access(str(gradlew), os.X_OK)
    return {
        "gradlew": {"available": gradlew_ok,
                    "path": str(gradlew) if gradlew_ok else None},
        "gradle": common.tool_info("gradle"),
    }


def _section(cfg):
    return (cfg.get("platforms") or {}).get("android") or {}


def _gradle_bin(project):
    """优先用项目 wrapper，其次 PATH 上的 gradle；都没有返回 None。"""
    gradlew = project / "gradlew"
    if gradlew.exists() and os.access(str(gradlew), os.X_OK):
        return "./gradlew"
    if shutil.which("gradle"):
        return "gradle"
    return None


def _gradle_gate(gate_id, project, cfg):
    bin_cmd = _gradle_bin(project)
    if bin_cmd is None:
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="TOOLCHAIN_MISSING: gradlew/gradle")
    cmd = _section(cfg)[gate_id]["cmd"]
    if cmd.startswith("./gradlew") and bin_cmd == "gradle":
        cmd = "gradle" + cmd[len("./gradlew"):]
    cmd = common.substitute_platform(cmd, project)
    return common.run_external_gate(gate_id, cmd, project, cfg)


def compile_gate(project, cfg):
    return _gradle_gate("compile", project, cfg)


def unit_test_gate(project, cfg):
    return _gradle_gate("unit-test", project, cfg)


def lint_gate(project, cfg):
    return _gradle_gate("lint", project, cfg)


def lockfile_gate(project, cfg):
    lock = None
    for candidate in ["gradle.lockfile", "gradle/verification-metadata.xml"]:
        if (project / candidate).is_file():
            lock = candidate
            break
    if lock is None:
        for p in sorted(project.glob("*/gradle.lockfile")):
            lock = p.relative_to(project).as_posix()
            break
    if lock:
        return common.GateOutcome(common.STATUS_PASS,
                                  reason="依赖锁存在: %s" % lock)
    body = ["未找到 gradle.lockfile 或 gradle/verification-metadata.xml。",
            "",
            "修复：在 build.gradle(.kts) 启用依赖锁定并提交锁文件：",
            "  dependencyLocking {",
            "      lockAllConfigurations()",
            "  }",
            "  然后执行 ./gradlew assembleDebug 生成 gradle.lockfile 并提交。",
            "  或启用依赖校验：./gradlew --write-verification-metadata sha256"]
    return common.GateOutcome(common.STATUS_FAIL, reason="缺少依赖锁文件",
                              log="\n".join(body))
