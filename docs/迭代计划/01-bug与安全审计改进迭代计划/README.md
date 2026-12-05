# 01 - BugHunter 与安全审计改进迭代计划

本目录记录 `bt_api_ib_web` 仓库基于 `claude-bughunter`（深度静态与运行时缺陷猎捕）和 `security-audit-skill`（多阶段防御性代码安全审计）完成的全面审查结果与原子化修复计划。

## 文档索引

- [01-bug与安全审计改进迭代计划.md](./01-bug与安全审计改进迭代计划.md)：包含信任边界、公共契约不变量、12 项已验证问题清单（`IBW-01` ~ `IBW-12`）、逐项修复方案、回归测试策略与原子提交记录。

## 执行原则

1. **保持公共契约向后兼容**：完整保留 `bt_api_ib_web.__all__`、`bt_api_ib_web.containers.ib.__all__`、`bt_api_ib_web.runtime.__all__`、`plugin.register_plugin` 及 `pyproject.toml` 中的全部 entry points。
2. **原子化推进（修复一个、验证一个、提交一个）**：每完成一个编号项，立即运行全量离线测试套件确认零回归并独立执行 `git commit`。
3. **敏感信息零泄露**：审计文档、异常日志与单元测试中严禁输出任何真实 Cookie、Token 或密码明文。
