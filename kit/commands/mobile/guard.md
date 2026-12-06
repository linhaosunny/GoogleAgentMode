---
description: 运行 mobile-guard 确定性关卡并原文贴出失败日志
argument-hint: [fast|commit|push] [关卡名]
---

对当前项目执行 **mobile-guard** 关卡检查：

已配置角色或当前任务指定角色时，先按 **mobile-harness** 校验 `implement/run-mobile-guard`。通过后用 `--report PATH --task-id ID --commit FULL_SHA` 生成交接报告。缺少任务、提交或报告参数时先定位缺项，按阶段处理。其他角色按各自的开发或测试检查入口执行。 路由拒绝时报告原因并结束。

1. 级别取 `$ARGUMENTS` 第一个词（`fast`/`commit`/`push`，缺省 `fast`）；若给过关卡名（第二个词）则用 `--only` 只跑该关卡。
2. 调用已安装的 `gate run --level <级别>`（必要时加 `--only <关卡名>`），拿到 JSON 结果。
3. 逐条报告关卡状态（PASS/FAIL/SKIP）；**FAIL 的日志必须原文粘贴**，不得转述、不得截断关键字段。
4. 只针对失败项给出最小修复建议，先不改动代码；修复后重跑同一级别直至全绿。
5. 禁止修改 `gate.config.json`、`rules/`、脚本等受保护文件来让关卡通过。
<!-- google-agent-mode:managed -->
