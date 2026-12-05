#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gam_ctx.py — 移动项目上下文地图与磁盘记忆管理（mobile-context 技能）。

子命令:
  init [--project DIR] [--force]
      识别平台（优先调用 mobile-guard 技能的 `gate detect --project <DIR> --json`，
      不存在或失败则回退内置最小信号判断），扫描仓库生成 AGENTS.md
      上下文地图；并补齐 .agent/memory/{PLAN,DECISIONS,BUGS}.md。
      AGENTS.md 已存在且未加 --force 时不覆盖，提示后 exit 3。

gate 脚本路径：默认为同级 mobile-guard 技能的 scripts/gate（bash 包装脚本），
可用环境变量 GAM_GATE 覆盖（安装器/钩子注入用）。
  check [--project DIR]
      检查 AGENTS.md（存在 / 行数 / 是否超 150 行 / 是否残留 {{ 占位符）
      与 memory 三件套是否齐全；齐全 exit 0，否则 exit 1。

仅用 Python 3.9+ 标准库。
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.normpath(os.path.join(SCRIPT_DIR, "..", "assets"))
DEFAULT_GUARD_GATE = os.path.normpath(
    os.path.join(SCRIPT_DIR, "..", "..", "mobile-guard", "scripts", "gate")
)


def resolve_guard_gate():
    """gate 脚本路径：环境变量 GAM_GATE 优先，其次同级 mobile-guard 默认路径。"""
    env_path = os.environ.get("GAM_GATE", "").strip()
    if env_path:
        return os.path.abspath(os.path.expanduser(env_path))
    return DEFAULT_GUARD_GATE

PLATFORM_LABELS = {
    "ios": "iOS",
    "android": "Android",
    "harmonyos": "HarmonyOS",
    "h5": "H5（移动 Web）",
}

# 内置最小信号判断（回退用）：按顺序首个命中者获胜。
# 顺序把 H5 放最后，避免 RN 等混合仓的 package.json 抢先。
FALLBACK_SIGNALS = [
    ("ios", ["Package.swift", "Podfile", "*.xcodeproj", "*.xcworkspace"]),
    ("android", ["settings.gradle.kts", "settings.gradle", "build.gradle.kts",
                 "build.gradle", "gradlew"]),
    ("harmonyos", ["build-profile.json5", "oh-package.json5", "hvigorfile.ts",
                   "oh-package-lock.json5"]),
    ("h5", ["package.json"]),
]

NOISE_DIRS = {
    ".git", "node_modules", ".gradle", "build", "dist", ".idea", ".vscode",
    "Pods", "DerivedData", "oh_modules", ".hvigor", "coverage", ".venv",
    "__pycache__", ".angular", ".next", ".nuxt", "vendor",
}

# 目录名 -> 一句话提示（"去哪找什么"）
DIR_HINTS = {
    "src": "源码主目录",
    "app": "主模块（Android：入口/Manifest/res 在其 src/main/ 下）",
    "entry": "HarmonyOS 主模块（ets 源码/module.json5 在其 src/main/ 下）",
    "entryability": "HarmonyOS UIAbility 入口",
    "pages": "页面（HarmonyOS 路由目标 / H5 页面）",
    "ets": "ArkTS 源码",
    "components": "UI 组件",
    "router": "前端路由配置",
    "views": "页面视图",
    "public": "静态资源（不进构建管线）",
    "static": "静态资源",
    "assets": "资源（经构建管线处理）",
    "res": "Android 资源（layout/values/drawable）",
    "java": "Android Java 源码",
    "kotlin": "Android Kotlin 源码",
    "test": "本地单元测试",
    "tests": "测试目录",
    "__tests__": "测试目录",
    "androidTest": "Android instrumented 测试（需设备）",
    "ohosTest": "HarmonyOS 设备侧测试",
    "gradle": "Gradle 配置（wrapper/版本目录）",
    "hvigor": "hvigor 构建配置",
    "AppScope": "HarmonyOS 应用级配置（app.json5）",
    "resources": "HarmonyOS 资源",
    "rawfile": "原样打包资源",
    "e2e": "端到端测试",
    "docs": "文档",
    "scripts": "工程脚本",
    "api": "接口层",
    "services": "服务层",
    "store": "状态管理",
    "utils": "工具函数",
    "base": "HarmonyOS 默认资源/配置（含 main_pages.json）",
    "profile": "HarmonyOS 配置 profile",
    "element": "HarmonyOS 元素资源（string/color）",
    "drawable": "Android 图片资源",
    "layout": "Android 布局",
    "values": "Android 值资源（strings/colors）",
}

# 关键文件（支持 glob）-> 一句话说明；按平台给出候选与"平台典型文件"
KEY_FILES_BY_PLATFORM = {
    "ios": [
        ("*.xcodeproj", "Xcode 工程文件（scheme/target 配置入口）"),
        ("*.xcworkspace", "工作区（有 CocoaPods 时构建必须用它）"),
        ("Podfile", "CocoaPods 依赖声明"),
        ("Podfile.lock", "CocoaPods 依赖锁"),
        ("Package.swift", "SPM 包定义（模块/依赖入口）"),
        ("Package.resolved", "SPM 依赖锁"),
        ("Info.plist", "应用配置与权限声明（usage descriptions）"),
    ],
    "android": [
        ("settings.gradle.kts", "Gradle 设置（模块清单）"),
        ("build.gradle.kts", "Gradle 构建脚本"),
        ("gradle.properties", "Gradle 属性（AndroidX/JVM 参数）"),
        ("local.properties", "本机路径（sdk.dir，不入库）"),
        ("gradle.lockfile", "Gradle 依赖锁"),
        ("gradle/libs.versions.toml", "依赖版本目录"),
        ("app/src/main/AndroidManifest.xml", "Android 清单（入口 Activity/权限声明）"),
    ],
    "harmonyos": [
        ("build-profile.json5", "工程级构建配置（签名 signingConfigs/产品）"),
        ("oh-package.json5", "依赖声明（根）"),
        ("oh-package-lock.json5", "ohpm 依赖锁"),
        ("hvigorfile.ts", "hvigor 构建脚本"),
        ("AppScope/app.json5", "应用级配置（bundleName/版本）"),
        ("entry/src/main/module.json5", "模块配置（requestPermissions 权限声明）"),
        ("entry/src/main/resources/base/profile/main_pages.json", "页面清单（路由注册）"),
    ],
    "h5": [
        ("package.json", "依赖与 scripts（构建/测试/lint 入口）"),
        ("package-lock.json", "npm 依赖锁（pnpm/yarn 项目用对应 lockfile）"),
        ("index.html", "页面入口（挂载点 + 第三方 script 注入）"),
        ("tsconfig.json", "TypeScript 配置"),
        ("vite.config.ts", "Vite 构建配置"),
        ("vite.config.js", "Vite 构建配置"),
        ("webpack.config.js", "webpack 构建配置"),
        ("eslint.config.js", "ESLint 配置"),
    ],
}

# 平台典型命令（与 mobile-platforms references 第③节一致；实际关卡以 gate list 为准）
COMMANDS_BY_PLATFORM = {
    "ios": [
        "- 构建：`xcodebuild build -scheme <scheme> -destination 'platform=iOS Simulator,name=<设备名>'`",
        "- 单元测试：`xcodebuild test -scheme <scheme> -destination 'platform=iOS Simulator,name=<设备名>'`",
        "- lint：`swiftlint`（配置 .swiftlint.yml）",
        "- 依赖锁：`Package.resolved`（SPM）/ `Podfile.lock`（CocoaPods），随依赖变更一起提交",
        "- 前置核实：`xcodebuild -list` 拿 scheme；`xcrun simctl list devices available` 拿真实设备名",
    ],
    "android": [
        "- 构建：`./gradlew assembleDebug`",
        "- 单元测试：`./gradlew testDebugUnitTest`",
        "- lint：`./gradlew lintDebug`",
        "- 依赖锁：`gradle.lockfile`（工具生成，不手改）",
        "- 前置核实：`local.properties` 的 sdk.dir；JDK 版本与 AGP 匹配",
    ],
    "harmonyos": [
        "- 构建：`./hvigorw assembleHap`（task 名/参数以 `./hvigorw tasks` 核实为准，勿照抄网上命令）",
        "- 测试：`./hvigorw test`（同样先 `./hvigorw tasks` 核实）",
        "- lint：`codelinter`（命令行用法需核实）",
        "- 依赖锁：`oh-package-lock.json5`（ohpm 生成，不手改）",
    ],
    "h5": [
        "- 构建：`npm run build`（纯 TS 库可用 `tsc --noEmit` 做类型关卡）",
        "- 测试：`vitest` / `jest` / `node --test`（以项目 scripts 实际配置为准，优先 `npm run test`）",
        "- lint：`npx eslint .`（优先项目的 `npm run lint`）",
        "- 依赖锁：`package-lock.json`（npm 用 `npm ci`；pnpm/yarn 项目用对应 lockfile）",
    ],
}

MEM_FILES = ("PLAN.md", "DECISIONS.md", "BUGS.md")


# ---------------------------------------------------------------- 平台识别

def detect_via_gate(project_dir):
    """优先用 mobile-guard 的 gate 脚本识别。返回 (platform 或 None, 说明)。

    gate 是 bash 包装脚本：有可执行位则直接执行（按 shebang 解释），
    没有则显式交给 bash，绝不用 python3 解释它。
    """
    gate = resolve_guard_gate()
    if not os.path.exists(gate):
        return None, "gate 脚本不存在（%s）" % gate
    if os.access(gate, os.X_OK):
        cmd = [gate]
    else:
        cmd = ["bash", gate]
    try:
        proc = subprocess.run(
            cmd + ["detect", "--project", project_dir, "--json"],
            cwd=project_dir, capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, "gate 调用失败（%s）" % exc
    if proc.returncode != 0:
        return None, "gate detect 退出码 %d" % proc.returncode
    out = proc.stdout.strip()
    try:
        data = json.loads(out)
    except ValueError:
        # 容忍 JSON 前后混杂的输出：从第一个 { 起再试一次
        idx = out.find("{")
        if idx < 0:
            return None, "gate 输出不是 JSON"
        try:
            data = json.loads(out[idx:])
        except ValueError:
            return None, "gate 输出不是 JSON"
    raw = _find_platform_value(data)
    if not raw:
        return None, "gate 输出无 platform 字段"
    plat = _normalize_platform(raw)
    if not plat:
        return None, "gate 平台值无法归一化（%r）" % raw
    return plat, "mobile-guard gate"


def _find_platform_value(obj):
    if isinstance(obj, dict):
        for key, val in obj.items():
            if isinstance(key, str) and key.lower() in (
                "platform", "detected_platform", "platform_type",
            ) and isinstance(val, str):
                return val
        for val in obj.values():
            found = _find_platform_value(val)
            if found:
                return found
    elif isinstance(obj, list):
        for val in obj:
            found = _find_platform_value(val)
            if found:
                return found
    return None


def _normalize_platform(raw):
    s = str(raw).strip().lower()
    if s.startswith("ios") or s in ("apple", "swift", "xcode"):
        return "ios"
    if s.startswith("android") or s in ("gradle", "apk"):
        return "android"
    if s.startswith("harmony") or s in ("ohos", "harmony", "hap", "arkts"):
        return "harmonyos"
    if s.startswith("h5") or s in ("web", "webh5", "mobile-web", "frontend", "node"):
        return "h5"
    return None


def detect_fallback(project_dir):
    """内置最小信号判断。返回 (platform 或 None, 说明)。"""
    for plat, patterns in FALLBACK_SIGNALS:
        for pat in patterns:
            if glob.glob(os.path.join(project_dir, pat)):
                return plat, "内置最小信号回退（命中 %s）" % pat
    return None, "内置信号均未命中"


def detect_platform(project_dir):
    plat, note = detect_via_gate(project_dir)
    if plat:
        return plat, note
    fallback_note = note
    plat, fb_note = detect_fallback(project_dir)
    return plat, "%s；%s" % (fb_note, fallback_note)


# ---------------------------------------------------------------- 仓库扫描

def scan_dirs_block(project_dir, max_lines=36):
    """两级目录扫描 + 一句话提示。"""
    lines = []

    def emit(level, name, is_dir):
        if len(lines) >= max_lines:
            return False
        indent = "  " * level
        if is_dir:
            hint = DIR_HINTS.get(name, "")
            label = "`%s/`" % name
        else:
            hint = KEY_FILE_HINTS.get(name, "")
            label = "`%s`" % name
        lines.append("%s- %s%s" % (indent, label, (" — " + hint) if hint else "（待确认）"))
        return True

    try:
        names = sorted(os.listdir(project_dir), key=str.lower)
    except OSError:
        return "（目录不可读，待人工补充）"

    top_dirs, top_files = [], []
    for name in names:
        if name.startswith(".") or name in NOISE_DIRS:
            continue
        if os.path.isdir(os.path.join(project_dir, name)):
            top_dirs.append(name)
        else:
            top_files.append(name)

    for name in top_files:
        if not emit(0, name, False):
            break
    for name in top_dirs:
        if not emit(0, name, True):
            break
        try:
            children = sorted(os.listdir(os.path.join(project_dir, name)), key=str.lower)
        except OSError:
            continue
        shown = 0
        for child in children:
            if child.startswith(".") or child in NOISE_DIRS:
                continue
            if shown >= 8:
                lines.append("  - …（更多条目从略，待人工补充）")
                break
            if not emit(1, child, os.path.isdir(os.path.join(project_dir, name, child))):
                break
            shown += 1

    if len(lines) >= max_lines:
        lines.append("- …（更多条目从略，待人工补充）")
    if not lines:
        return "（空仓库或无可识别条目，待人工补充）"
    return "\n".join(lines)


KEY_FILE_HINTS = {
    "Package.swift": "SPM 包定义（模块/依赖入口）",
    "Podfile": "CocoaPods 依赖声明",
    "index.html": "页面入口（挂载点 + 第三方 script）",
    "package.json": "依赖与 scripts",
    "package-lock.json": "npm 依赖锁",
    "pnpm-lock.yaml": "pnpm 依赖锁",
    "yarn.lock": "yarn 依赖锁",
    "tsconfig.json": "TypeScript 配置",
    "settings.gradle.kts": "Gradle 设置（模块清单）",
    "settings.gradle": "Gradle 设置（模块清单）",
    "build.gradle.kts": "Gradle 构建脚本",
    "build.gradle": "Gradle 构建脚本",
    "gradle.properties": "Gradle 属性",
    "gradlew": "Gradle 包装脚本",
    "hvigorw": "hvigor 包装脚本",
    "hvigorfile.ts": "hvigor 构建脚本",
    "oh-package.json5": "HarmonyOS 依赖声明",
    "oh-package-lock.json5": "ohpm 依赖锁",
    "build-profile.json5": "HarmonyOS 工程级构建配置",
    "bun.lockb": "bun 依赖锁",
}


def key_files_block(project_dir, platform):
    """平台候选关键文件：存在 / 平台典型但未发现（待确认）。"""
    lines = []
    for pat, desc in KEY_FILES_BY_PLATFORM[platform]:
        matches = sorted(glob.glob(os.path.join(project_dir, pat)))
        if matches:
            shown = matches[:3]
            for m in shown:
                rel = os.path.relpath(m, project_dir).replace(os.sep, "/")
                lines.append("- `%s` — %s（存在）" % (rel, desc))
            if len(matches) > len(shown):
                lines.append("  - …另有 %d 个同型文件从略" % (len(matches) - len(shown)))
        else:
            lines.append("- `%s` — %s（平台典型文件，未发现——待确认）" % (pat, desc))
    return "\n".join(lines)


def commands_block(platform):
    head = "> 以下为平台典型命令；**项目实际关卡以 mobile-guard 的 `gate list` 输出为准**。\n"
    return head + "\n".join(COMMANDS_BY_PLATFORM[platform])


# ---------------------------------------------------------------- init

def render_template(text, context):
    for key, value in context.items():
        text = text.replace("{{%s}}" % key, value)
    # 清理一切残余占位符，保证 check 不误报
    text = re.sub(r"\{\{[A-Za-z_]+\}\}", "（待人工补充）", text)
    return text


def cmd_init(args):
    project = os.path.abspath(args.project) if args.project else os.getcwd()
    if not os.path.isdir(project):
        print("错误：项目目录不存在：%s" % project)
        return 2

    agents_path = os.path.join(project, "AGENTS.md")
    if os.path.exists(agents_path) and not args.force:
        print("AGENTS.md 已存在，不覆盖：%s" % agents_path)
        print("如确认要重建，请追加 --force（会覆盖现有 AGENTS.md，不影响 .agent/memory/）。")
        return 3

    platform, note = detect_platform(project)
    if not platform:
        print("警告：无法识别平台（%s）。" % note)
        print("将以 h5 兜底生成；请人工改写 AGENTS.md 顶部的平台行。")
        platform = "h5"
    print("平台识别：%s → %s" % (note, PLATFORM_LABELS[platform]))

    template_path = os.path.join(ASSETS_DIR, "AGENTS.md.tmpl")
    with open(template_path, "r", encoding="utf-8") as fh:
        context_map = fh.read()

    summary = "%s 项目（待人工补充一句话描述）" % PLATFORM_LABELS[platform]
    context = {
        "PROJECT_NAME": os.path.basename(project),
        "PROJECT_SUMMARY": summary,
        "PLATFORM": PLATFORM_LABELS[platform],
        "DIRS": scan_dirs_block(project),
        "KEY_FILES": key_files_block(project, platform),
        "COMMANDS": commands_block(platform),
    }
    rendered = render_template(context_map, context)
    with open(agents_path, "w", encoding="utf-8") as fh:
        fh.write(rendered)
    print("已生成：%s" % agents_path)
    print("下一步：阅读关键文件，把 AGENTS.md 的 `## 待人工补充` 填实。")

    mem_dir = os.path.join(project, ".agent", "memory")
    os.makedirs(mem_dir, exist_ok=True)
    for name in MEM_FILES:
        target = os.path.join(mem_dir, name)
        if os.path.exists(target):
            print("已存在，不覆盖：%s" % target)
            continue
        src = os.path.join(ASSETS_DIR, name)
        with open(src, "r", encoding="utf-8") as fh:
            content = fh.read()
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(content)
        print("已生成：%s" % target)

    return 0


# ---------------------------------------------------------------- check

def cmd_check(args):
    project = os.path.abspath(args.project) if args.project else os.getcwd()
    if not os.path.isdir(project):
        print("错误：项目目录不存在：%s" % project)
        return 2

    problems = []

    agents_path = os.path.join(project, "AGENTS.md")
    if not os.path.exists(agents_path):
        problems.append("AGENTS.md 缺失（%s）" % agents_path)
        print("AGENTS.md：缺失")
    else:
        with open(agents_path, "r", encoding="utf-8") as fh:
            content = fh.read()
        line_count = content.count("\n") + (0 if content.endswith("\n") or not content else 1)
        print("AGENTS.md：存在，共 %d 行" % line_count)
        if line_count > 150:
            problems.append("AGENTS.md 超 150 行（实际 %d）" % line_count)
        leftovers = re.findall(r"\{\{[A-Za-z_]+\}\}", content)
        if leftovers:
            problems.append("AGENTS.md 残留占位符：%s" % ", ".join(sorted(set(leftovers))))
        else:
            print("AGENTS.md：无残留 {{ 占位符")

    mem_dir = os.path.join(project, ".agent", "memory")
    for name in MEM_FILES:
        path = os.path.join(mem_dir, name)
        if os.path.exists(path):
            print(".agent/memory/%s：存在" % name)
        else:
            problems.append(".agent/memory/%s 缺失" % name)
            print(".agent/memory/%s：缺失" % name)

    if problems:
        print("结果：不齐全（%d 项问题）" % len(problems))
        for p in problems:
            print("  - %s" % p)
        return 1
    print("结果：齐全")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="gam_ctx.py",
        description="移动项目上下文地图（AGENTS.md）与磁盘记忆（.agent/memory）管理",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="生成 AGENTS.md 与 .agent/memory 三件套")
    p_init.add_argument("--project", default=None, help="项目根目录（默认当前目录）")
    p_init.add_argument("--force", action="store_true", help="AGENTS.md 已存在时强制覆盖")

    p_check = sub.add_parser("check", help="检查地图与记忆三件套是否齐全合规")
    p_check.add_argument("--project", default=None, help="项目根目录（默认当前目录）")

    args = parser.parse_args(argv)
    if args.command == "init":
        return cmd_init(args)
    return cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
