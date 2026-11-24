# 适配器层说明

本目录是前五流程的外部工具接入层，位于`E:\proptest\qualityflow`，不修改`prop_new`业务代码。

## 1. 统一契约

每个适配器必须：

- 从配置档、运行清单、命令行或输入文件接收任务。
- 使用外部工具、HTTP、只读数据库、浏览器或文件系统取证。
- 输出统一状态：`passed`、`failed`、`error`、`unconfirmed`、`not_run`、`skipped`。
- 输出证据路径、SHA-256、执行时间、命令摘要和结论。
- 把工具故障与业务失败分开。
- 证据路径统一相对于运行目录。
- 不在业务代码中导入质量配置或写质量开关。

## 2. 阶段3适配器

目录：`adapters/f2_pr_selfcheck/`

| 文件 | 职责 | 主要输出 |
|---|---|---|
| `runner.py` | 阶段3编排和命令行入口 | 阶段结果、命令列表、工作树指纹 |
| `git_adapter.py` | 提交、分支、远端、差异、未跟踪文件 | `git-scope.json`、`review-diff.patch` |
| `scope_adapter.py` | 允许/禁止路径、需求编号、PR描述 | `scope-check.json` |
| `command_adapter.py` | Maven和npm命令执行 | 对应命令日志 |
| `lint_adapter.py` | ESLint问题解析和既有基线比较 | `lint-summary.json` |
| `semgrep_adapter.py` | Semgrep执行、归一化和SARIF | `semgrep.json`、`semgrep.sarif`、`semgrep-findings.json` |
| `secret_adapter.py` | Secret、Token、密码和私钥特征扫描 | 脱敏的`secret-scan.json` |
| `copilot_review_adapter.py` | PR元数据和Copilot评论导入 | `pr-review.json` |
| `self_review_adapter.py` | 人工PR自审模板和校验 | `self-review.json` |
| `architecture_adapter.py` | 必需Controller、路径和逆向依赖检查 | `architecture-check.json` |
| `result_writer.py` | 结果归一化、失败分类和Markdown渲染 | `result.json`、`result.md`、`gate-results.json` |
| `common.py` | 配置读取、命令执行、哈希和证据工具 | 通用函数 |

## 3. 阶段3检查映射

| 检查ID | 适配器 |
|---|---|
| SELF-001 | `git_adapter.py`、`scope_adapter.py` |
| SELF-002 | `command_adapter.py` |
| SELF-003 | `command_adapter.py` |
| SELF-004 | `command_adapter.py`、`lint_adapter.py` |
| SELF-005 | `self_review_adapter.py` |
| SELF-006 | `result_writer.py` |
| SELF-007 | `git_adapter.py` |
| SEC-001 | `secret_adapter.py` |
| SEC-002 | `semgrep_adapter.py` |
| AI-001 | `copilot_review_adapter.py` |
| ARCH-001 | `architecture_adapter.py` |

## 4. 阶段边界

阶段3只执行：

- PR差异和需求追溯。
- 后端编译和打包。
- 前端类型检查和生产构建。
- Lint及新增问题比较。
- Semgrep和Secret扫描。
- Copilot Review导入。
- 人工PR自审。
- 模块和依赖边界检查。

阶段3不执行：

- 订单产品单元测试。
- 组件测试。
- API、数据库、UI验证。
- 业务Oracle和实体打印验收。

上述产品验证统一由F4分层验证适配器执行。

## 5. 当前限制

- Semgrep未安装时SEC-002记录`error`，不得跳过或伪造。
- 当前远端为cnb.cool，GitHub API模式不适用；使用导出的PR元数据和Copilot评论JSON。
- Copilot Review是辅助证据，不能替代F3独立评审。
- 历史G2运行不能直接作为当前阶段3证据。

## 6. 后续适配器

| 目录或适配器 | 流程 | 输入 | 输出 |
|---|---|---|---|
| `spec` | F0/F1 | Spec路径、需求编号 | 需求版本、追溯和缺口 |
| `http` | F1/F4 | 环境、接口、账号 | 状态码、响应、契约和错误码 |
| `mysql-readonly` | F4 | 只读连接、参数化查询 | 数据库状态和差异 |
| `browser` | F4 | 环境、路由、账号、步骤 | 截图、Trace、DOM和操作结果 |
| `files` | F4 | 文件路径、模板、规则 | 存在性、字段、页数、Checksum |
| `manual` | G0～G4 | 审查表、签字、证据 | 人工结论和审批记录 |

## 7. 测试

```powershell
python -m unittest discover -s E:\proptest\qualityflow\tests -v
```

夹具测试只验证适配器协议和证据安全，不执行订单产品测试。