# 适配器层说明

本目录为前五流程的外部工具接入层。当前只定义边界，不实现业务测试脚本。

## 1. 统一要求

每个适配器必须：

- 从标准输入、命令行或配置文件接收任务。
- 使用外部工具、HTTP、只读数据库、浏览器或文件系统取证。
- 输出统一状态：`passed`、`failed`、`error`、`unconfirmed`、`not_run`、`skipped`。
- 输出原始证据路径、工具版本、执行时间、命令和摘要。
- 将工具故障与业务失败分开。
- 不在 `prop_new` 中导入质量配置或写质量开关。

## 2. 计划适配器

| 目录或适配器 | 流程 | 输入 | 输出 |
|---|---|---|---|
| `git` | F0/F1/F2/F3 | 仓库路径、base/commit | 变更文件、diff、工作树状态 |
| `spec` | F0/F1 | Spec 路径、需求编号 | 需求版本、追溯和缺口 |
| `maven` | F2/F4 | 模块、命令、超时 | 构建和测试报告 |
| `npm` | F2/F4 | 目录、脚本、超时 | 构建、类型、Lint、Node Test |
| `security` | F2/F3 | 仓库路径、扫描规则 | Secret、依赖和安全发现 |
| `http` | F1/F4 | 环境、接口、账号 | 状态码、响应、契约和错误码 |
| `mysql-readonly` | F4 | 只读连接、参数化查询 | 数据库状态和差异 |
| `browser` | F4 | 环境、路由、账号、步骤 | 截图、Trace、DOM 和操作结果 |
| `files` | F4 | 文件路径、模板、规则 | 存在性、字段、页数、Checksum |
| `manual` | G0～G4 | 审查表、签字、证据 | 人工结论和审批记录 |

## 3. 现有 G2 复用

`systemquality/tools/g2_shadow_orchestrator.py` 和 `classify_g2_failures.py` 继续留在原位。

后续包装器应：

1. 调用现有工具。
2. 读取原始 `gate-results.json` 和 `failure-classification.json`。
3. 归一化为 F2 `result.json`。
4. 在 `source_refs` 中记录原始运行路径。
5. 保留原始日志，不修改历史目录。

不得把历史 G2 结果直接标记为当前提交证据。