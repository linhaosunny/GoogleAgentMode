---
description: 移动 harness 接入与工具链体检（无需参数）
---

执行移动端 harness 体检（等价于 `bash ROOT/scripts/doctor.sh`）：

1. 接入体检：核对已安装的 mobile-* 技能（期望 6 个）、斜杠命令、子Agent、钩子（`hooks.enabled` 与 `gam:` 条目数）、Codex AGENTS 片段与提示词；调用 `gam_sync.py verify` 检查文件漂移。
2. 工具链体检：iOS（`xcodebuild`、booted 模拟器）、Android（`adb`、SDK、`java`）、HarmonyOS（`hdc`、`hvigorw`、`ohpm`）、H5（`node`、`npm`）、通用（`python3`、`git`）。
3. 逐项给出 ✅/⚠️/❌ 与一句修复提示；对 ❌ 项在你授权前不自动安装任何工具。
<!-- google-agent-mode:managed -->
