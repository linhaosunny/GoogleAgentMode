---
description: 生成/读取移动项目上下文地图，并把"待人工补充"逐项填实
argument-hint: [项目路径]
---

对移动项目 `$ARGUMENTS`（缺省为当前目录）执行上下文初始化：

1. 调用 **mobile-context** 技能：若 `AGENTS.md` 与 `.agent/memory/`（PLAN/DECISIONS/BUGS 三件套）不存在，按该技能流程生成；已存在则直接读取。
2. 探测平台：iOS（`*.xcodeproj`/`Package.swift`）、Android（`build.gradle*`）、HarmonyOS（`hvigorfile.ts`）、H5（`package.json`），把结论写进 `AGENTS.md` 的平台一节。
3. 找出地图中所有"待人工补充"条目（如签名配置、测试设备、入口路由），逐条向你提问并把回答填进 `AGENTS.md`，填完即删除对应待办。
4. 运行 `gam_ctx.py check` 复核齐全，输出最终摘要与仍然缺失项。
<!-- google-agent-mode:managed -->
