#!/usr/bin/env python3
"""visual_qa.py — 命令行兜底截屏（mobile-review · visual 模式）。

宿主已有设备技能（ios-dev / android-dev / harmonyos-emulator-dev /
web-gui-tester）时优先用技能；本脚本只作命令行兜底。

用法:
    python3 visual_qa.py capture --platform ios|android|harmonyos|h5 --out DIR \
        [--device ID] [--url URL] [--name NAME] [--dry-run]

行为:
    ios        xcrun simctl io <udid> screenshot <png>   （未给 --device 时自动取 booted 模拟器）
    android    adb -s <serial> exec-out screencap -p > <png>
    harmonyos  hdc -t <id> shell snapshot_display -f /data/local/tmp/gam.jpeg
               后 hdc -t <id> file recv 拉回本地（产物为 JPEG，扩展名 .jpeg）并清理远端临时文件
    h5         Chrome --headless=new --screenshot=<png> --window-size=390,844 <url>

退出码: 成功 / --dry-run 为 0；平台工具或设备缺失、--url 缺失、
截图产物为空等为 1（错误信息明确）。--dry-run 只打印将执行的命令。
"""

import argparse
import datetime
import os
import re
import shutil
import subprocess
import sys

CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
)
UDID_RE = re.compile(
    r"[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}")
HDC_TMP = "/data/local/tmp/gam.jpeg"


def fail(message):
    sys.stderr.write("visual_qa.py: 错误: %s\n" % message)
    sys.exit(1)


def run_cmd(cmd, timeout=30, binary=False):
    try:
        proc = subprocess.run(cmd, capture_output=True,
                              text=not binary, timeout=timeout)
    except FileNotFoundError:
        return None, "找不到命令 %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return None, "命令 %s 超时" % cmd[0]
    return proc, None


def build_plan(platform, device, url, out_path, dry_run):
    """返回 (命令列表[每条是 (描述, argv 或含 shell 重定向的字符串)])。

    解析失败时：dry_run 返回占位命令并继续，真实运行直接 fail。"""
    def resolve_fail(message):
        if dry_run:
            return True
        fail(message)
        return False

    cmds = []
    if platform == "ios":
        xcrun = shutil.which("xcrun")
        if not xcrun:
            resolve_fail("找不到 xcrun 命令（需要 Xcode 命令行工具）。")
            udid = device or "<booted-udid>"
        else:
            if device:
                udid = device
            else:
                proc, err = run_cmd([xcrun, "simctl", "list", "devices"])
                udid = None
                if err or proc.returncode != 0:
                    resolve_fail("无法列出 iOS 模拟器：%s"
                                 % (err or proc.stderr.strip()))
                else:
                    for line in proc.stdout.splitlines():
                        if "(Booted)" in line:
                            match = UDID_RE.search(line)
                            if match:
                                udid = match.group(0)
                                break
                if not udid:
                    resolve_fail("没有 booted 状态的 iOS 模拟器；请先启动一台，"
                                 "或用 --device <UDID> 指定。")
                    udid = "<booted-udid>"
        cmds.append(("iOS 模拟器截屏",
                     [xcrun or "xcrun", "simctl", "io", udid, "screenshot", out_path]))
    elif platform == "android":
        adb = shutil.which("adb")
        if not adb:
            resolve_fail("找不到 adb 命令（PATH 中不存在）。")
            adb, serial = "adb", device or "<serial>"
        else:
            serial = None
            if device:
                serial = device
            else:
                proc, err = run_cmd([adb, "devices"])
                if err or proc.returncode != 0:
                    resolve_fail("无法列出 Android 设备（adb devices）：%s"
                                 % (err or proc.stderr.strip()))
                else:
                    for line in proc.stdout.splitlines():
                        parts = line.split()
                        if len(parts) == 2 and parts[1] == "device":
                            serial = parts[0]
                            break
                if not serial:
                    resolve_fail("没有在线的 Android 设备；请先启动模拟器/连接真机，"
                                 "或用 --device <serial> 指定。")
                    serial = "<serial>"
        cmds.append(("Android 截屏（stdout 重定向到 %s）" % out_path,
                     [adb, "-s", serial, "exec-out", "screencap", "-p"]))
    elif platform == "harmonyos":
        hdc = shutil.which("hdc")
        if not hdc:
            resolve_fail("找不到 hdc 命令（PATH 中不存在）。")
            hdc, target = "hdc", device or "<target>"
        else:
            target = device
            if not target:
                proc, err = run_cmd([hdc, "list", "targets"])
                target = None
                if err or proc.returncode != 0:
                    resolve_fail("无法列出 HarmonyOS 设备（hdc list targets）：%s"
                                 % (err or proc.stderr.strip()))
                else:
                    for line in proc.stdout.splitlines():
                        candidate = line.strip()
                        if candidate and candidate not in ("[Empty]", "[Fail]"):
                            target = candidate
                            break
                if not target:
                    resolve_fail("没有连接的 HarmonyOS 设备；请先启动模拟器/连接真机，"
                                 "或用 --device <target> 指定。")
                    target = "<target>"
        cmds.append(("HarmonyOS 屏幕快照", [hdc, "-t", target, "shell",
                                            "snapshot_display", "-f", HDC_TMP]))
        cmds.append(("拉回快照到 %s" % out_path,
                     [hdc, "-t", target, "file", "recv", HDC_TMP, out_path]))
        cmds.append(("清理设备端临时文件", [hdc, "-t", target, "shell",
                                            "rm", "-f", HDC_TMP]))
    elif platform == "h5":
        if not url:
            resolve_fail("H5 截屏必须提供 --url <页面URL>。")
        chrome = None
        for candidate in CHROME_CANDIDATES:
            if os.path.exists(candidate):
                chrome = candidate
                break
        if not chrome:
            resolve_fail("找不到 Chrome（%s）。" % " 或 ".join(CHROME_CANDIDATES))
        chrome = chrome or CHROME_CANDIDATES[0]
        cmds.append(("Chrome 无头截屏 390x844",
                     [chrome, "--headless=new", "--screenshot=%s" % out_path,
                      "--window-size=390,844", url or "https://example.com"]))
    else:
        fail("不支持的平台 %s（可选 ios|android|harmonyos|h5）。" % platform)
    return cmds


def main():
    parser = argparse.ArgumentParser(
        description="命令行兜底截屏：ios / android / harmonyos / h5。")
    sub = parser.add_subparsers(dest="command", required=True)

    cap = sub.add_parser("capture", help="截取一张截图保存为 PNG（harmonyos 平台为 JPEG）")
    cap.add_argument("--platform", required=True,
                     choices=["ios", "android", "harmonyos", "h5"],
                     help="目标平台")
    cap.add_argument("--out", required=True, help="截图输出目录")
    cap.add_argument("--device", default=None, help="设备 ID（UDID/serial/target），不填自动发现")
    cap.add_argument("--url", default=None, help="页面 URL（h5 平台必填）")
    cap.add_argument("--name", default="page", help="页面名，用于输出文件名（默认 page）")
    cap.add_argument("--dry-run", action="store_true",
                     help="只打印将执行的命令，不实际执行")

    args = parser.parse_args()
    if args.command != "capture":  # pragma: no cover（argparse 已强制）
        fail("未知子命令 %s。" % args.command)

    timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_name = re.sub(r"[^0-9A-Za-z_-]+", "-", args.name).strip("-") or "page"
    out_dir = os.path.abspath(args.out)
    # HarmonyOS 的 snapshot_display 产物是 JPEG，其余平台为 PNG
    ext = "jpeg" if args.platform == "harmonyos" else "png"
    out_path = os.path.join(out_dir, "%s-%s-%s.%s" % (timestamp, args.platform, safe_name, ext))

    plan = build_plan(args.platform, args.device, args.url, out_path, args.dry_run)

    if args.dry_run:
        print("[dry-run] 输出路径: %s" % out_path)
        for desc, argv in plan:
            printable = " ".join(argv)
            if "screencap" in printable:  # Android 用 stdout 重定向落盘
                printable += " > %s" % out_path
            print("[dry-run] %s:" % desc)
            print("[dry-run]   %s" % printable)
        return 0

    os.makedirs(out_dir, exist_ok=True)
    for desc, argv in plan:
        print("[%s] %s" % (args.platform, " ".join(argv)))
        if "screencap" in argv:
            # PNG 是二进制流，必须以字节模式捕获后原样落盘
            proc, err = run_cmd(argv, binary=True)
            if err or proc.returncode != 0:
                stderr = proc.stderr.decode(errors="replace").strip() if proc else ""
                fail("Android 截屏失败：%s" % (err or stderr))
            with open(out_path, "wb") as fh:
                fh.write(proc.stdout)
            continue
        proc, err = run_cmd(argv, timeout=60)
        if err or proc.returncode != 0:
            fail("%s 失败：%s"
                 % (desc, err or (proc.stderr.strip() or proc.stdout.strip())))

    if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
        fail("截图未生成或为空文件：%s（请检查设备状态与工具输出）。" % out_path)
    print("已保存: %s" % out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
