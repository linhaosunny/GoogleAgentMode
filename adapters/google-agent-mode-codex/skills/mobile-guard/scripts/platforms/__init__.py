"""mobile-guard 平台实现包：ios / android / harmonyos / h5。

每个平台模块暴露统一接口（由 gam_gate.py 调度）：

- ``PLATFORM_ID``：平台标识字符串。
- ``GATE_NOTES``：``{gate_id: 说明}``，供 ``gate list`` 展示。
- ``match(project)``：返回 signals 列表（命中该平台）或 ``None``。
- ``toolchain(project)``：``{tool: {"available": bool, "path": str|None}}``。
- ``compile_gate / unit_test_gate / lint_gate / lockfile_gate(project, cfg)``：
  返回 ``platforms.common.GateOutcome``。

仅依赖 Python 3.9+ 标准库，不引入任何第三方包。
"""
