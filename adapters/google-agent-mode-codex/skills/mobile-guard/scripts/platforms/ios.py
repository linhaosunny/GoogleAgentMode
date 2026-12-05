"""ios.py — iOS / SwiftPM / CocoaPods 平台的 detect 与关卡实现。"""

import re
import shutil

from . import common

PLATFORM_ID = "ios"

GATE_NOTES = {
    "compile": "xcodebuild build；scheme 默认 xcodebuild -list 第一个，仅 Package.swift 时取包名",
    "unit-test": "xcodebuild test；设备=已 booted 的 iPhone，否则第一台可用 iPhone",
    "lint": "swiftlint lint --strict（需 .swiftlint.yml 且 swiftlint 可用）",
    "lockfile-integrity": "Package.resolved / Podfile.lock 与 Pods/Manifest.lock 一致性",
}


def has_xcode_project(project):
    return bool(list(project.glob("*.xcodeproj")) or
                list(project.glob("*.xcworkspace")))


def has_package_swift(project):
    return (project / "Package.swift").is_file()


def match(project):
    signals = []
    if list(project.glob("*.xcodeproj")):
        signals.append("*.xcodeproj")
    if list(project.glob("*.xcworkspace")):
        signals.append("*.xcworkspace")
    if has_package_swift(project):
        signals.append("Package.swift")
    return signals or None


def toolchain(project):
    return {
        "xcodebuild": common.tool_info("xcodebuild"),
        "swift": common.tool_info("swift"),
        "xcrun": common.tool_info("xcrun"),
        "swiftlint": common.tool_info("swiftlint"),
    }


def _section(cfg):
    return (cfg.get("platforms") or {}).get("ios") or {}


def _first_scheme_from_xcodebuild(project):
    xcodebuild = shutil.which("xcodebuild")
    if not xcodebuild:
        return None
    code, out, _ = common.run_cmd([xcodebuild, "-list"], cwd=project,
                                  timeout=60)
    if code != 0:
        return None
    m = re.search(r"Schemes:\s*\n\s+(\S+)", out)
    return m.group(1) if m else None


def _package_name(project):
    try:
        text = (project / "Package.swift").read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.search(r'name:\s*"([^"]+)"', text)
    return m.group(1) if m else None


def resolve_scheme(project, cfg):
    """SCHEME 优先级：配置项 > `xcodebuild -list` 第一个 scheme > 包名/目录名。

    新版 Xcode 对 SwiftPM 包生成的 scheme 是 "<包名>-Package"，
    因此包名兜底之外先走 -list 的确定性解析。
    """
    configured = _section(cfg).get("scheme")
    if configured:
        return str(configured)
    scheme = _first_scheme_from_xcodebuild(project)
    if scheme:
        return scheme
    if has_package_swift(project):
        return _package_name(project) or project.name
    return project.name  # 兜底：目录名


def _parse_simctl_devices(text):
    """解析 simctl 输出 → [(name, "Booted"|"Shutdown", os_version_str)]。

    simctl 按 `-- iOS <版本> --` 段落分组设备。
    """
    devices = []
    current_os = None
    section = re.compile(r"--\s*(iOS [\d.]+)")
    uuid = r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
    line_re = re.compile(r"\s*(.+?)\s+\(%s\)\s+\((Booted|Shutdown|Booting)\)" % uuid)
    for line in text.splitlines():
        sec = section.search(line)
        if sec:
            m = re.search(r"([\d.]+)$", sec.group(1))
            current_os = m.group(1) if m else "0"
            continue
        m = line_re.match(line)
        if m:
            devices.append((m.group(1).strip(), m.group(2), current_os or "0"))
    return devices


def _os_key(version):
    try:
        return tuple(int(x) for x in version.split("."))
    except ValueError:
        return (0,)


def _pick_iphone(devices, booted_only):
    candidates = [d for d in devices
                  if d[0].startswith("iPhone")
                  and (booted_only is None or d[1] == booted_only)]
    if not candidates:
        return None
    latest = max(_os_key(d[2]) for d in candidates)
    # xcodebuild 会对 name= 目标注入 OS:latest，因此优先选最新运行时的设备
    on_latest = [d for d in candidates if _os_key(d[2]) == latest]
    return on_latest[0][0]


def resolve_device(project):
    """已 booted 的 iPhone 优先（需在最新运行时上，匹配 xcodebuild 的
    OS:latest 注入），否则第一台 available 的最新运行时 iPhone。"""
    xcrun = shutil.which("xcrun")
    if not xcrun:
        return None
    _, booted, _ = common.run_cmd([xcrun, "simctl", "list", "devices", "booted"],
                                  cwd=project, timeout=60)
    booted_devices = _parse_simctl_devices(booted)
    name = _pick_iphone(booted_devices, "Booted")
    if name:
        return name
    _, available, _ = common.run_cmd(
        [xcrun, "simctl", "list", "devices", "available"],
        cwd=project, timeout=60)
    devices = _parse_simctl_devices(available)
    return _pick_iphone(devices, None)


def compile_gate(project, cfg):
    if not (has_xcode_project(project) or has_package_swift(project)):
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="未找到 *.xcodeproj / *.xcworkspace / Package.swift")
    if not common.tool_info("xcodebuild")["available"]:
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="TOOLCHAIN_MISSING: xcodebuild")
    scheme = resolve_scheme(project, cfg)
    device = resolve_device(project)
    cmd = common.substitute_platform(_section(cfg)["compile"]["cmd"],
                                     project, scheme=scheme, device=device)
    return common.run_external_gate("compile", cmd, project, cfg)


def unit_test_gate(project, cfg):
    if not (has_xcode_project(project) or has_package_swift(project)):
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="未找到 *.xcodeproj / *.xcworkspace / Package.swift")
    if not common.tool_info("xcodebuild")["available"]:
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="TOOLCHAIN_MISSING: xcodebuild")
    device = resolve_device(project)
    if device is None:
        return common.GateOutcome(
            common.STATUS_SKIP,
            reason="TOOLCHAIN_MISSING: iOS 模拟器（无 booted / available 的 iPhone）")
    scheme = resolve_scheme(project, cfg)
    cmd = common.substitute_platform(_section(cfg)["unit-test"]["cmd"],
                                     project, scheme=scheme, device=device)
    return common.run_external_gate("unit-test", cmd, project, cfg)


def lint_gate(project, cfg):
    has_config = ((project / ".swiftlint.yml").is_file() or
                  (project / ".swiftlint.yaml").is_file())
    if not has_config:
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="无 .swiftlint.yml，跳过 swiftlint")
    if not common.tool_info("swiftlint")["available"]:
        return common.GateOutcome(common.STATUS_SKIP,
                                  reason="TOOLCHAIN_MISSING: swiftlint")
    cmd = common.substitute_platform(
        _section(cfg)["lint"]["cmd"], project,
        scheme=resolve_scheme(project, cfg), device=resolve_device(project))
    return common.run_external_gate("lint", cmd, project, cfg)


def lockfile_gate(project, cfg):
    issues = []
    has_external = False

    if has_package_swift(project):
        text = (project / "Package.swift").read_text(encoding="utf-8",
                                                     errors="replace")
        url_deps = re.findall(r"\.package\s*\(\s*url:", text)
        if url_deps:
            has_external = True
            if not (project / "Package.resolved").is_file():
                issues.append("Package.swift 声明了外部依赖，但缺少 Package.resolved")

    podfile = (project / "Podfile").is_file()
    podfile_lock = project / "Podfile.lock"
    manifest_lock = project / "Pods" / "Manifest.lock"
    has_pods_lock = podfile_lock.is_file()

    if podfile and not has_pods_lock:
        issues.append("存在 Podfile 但缺少 Podfile.lock")
    if has_pods_lock and manifest_lock.is_file():
        if podfile_lock.read_bytes() != manifest_lock.read_bytes():
            issues.append("Podfile.lock 与 Pods/Manifest.lock 内容不一致（需要 pod install）")

    if issues:
        body = ["iOS 依赖锁校验失败："] + ["  - %s" % i for i in issues]
        body += ["", "修复：SwiftPM 产物提交 Package.resolved；CocoaPods 提交 Podfile.lock 并保证 Pods/Manifest.lock 一致。"]
        return common.GateOutcome(common.STATUS_FAIL,
                                  reason="依赖锁缺失/不一致", log="\n".join(body))

    if not has_external and not podfile:
        return common.GateOutcome(common.STATUS_PASS, reason="无外部依赖")
    return common.GateOutcome(common.STATUS_PASS, reason="依赖锁文件校验通过")
