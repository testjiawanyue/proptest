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
| `semgrep_adapter.py` | Semgrep执行、版本校验、归一化和SARIF | `semgrep-command.log`、`semgrep.json`、`semgrep.sarif`、`semgrep-findings.json` |
| `secret_adapter.py` | Secret、Token、密码和私钥特征扫描 | 脱敏的`secret-scan.json` |
| `pr_metadata_adapter.py` | PR元数据读取和需求编号提取 | PR元数据对象 |
| `external_review_adapter.py` | CodeRabbit或CNB CodeBuddy评审导入、归一化和处置统计 | `external-review.json`、`pr-review.json` |
| `coderabbit_adapter.py` | 按配置执行CodeRabbit CLI并解析JSON | `coderabbit-command.log` |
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
| AI-001 | `external_review_adapter.py`、`coderabbit_adapter.py` |
| ARCH-001 | `architecture_adapter.py` |

## 4. 阶段边界

阶段3只执行：

- PR差异和需求追溯。
- 后端编译和打包。
- 前端类型检查和生产构建。
- Lint及新增问题比较。
- Semgrep和Secret扫描。
- CodeRabbit/CNB CodeBuddy外部AI评审导入。
- 人工PR自审。
- 模块和依赖边界检查。

阶段3不执行：

- 订单产品单元测试。
- 组件测试。
- API、数据库、UI验证。
- 业务Oracle和实体打印验收。

上述产品验证由Maven、Node test、WebAuto、auto-explore、API/DB探针和人工验收等专业执行器完成；F4分层验证适配器负责消费其当前运行结果、统一证据、Oracle和门禁判定。

## 5. 当前限制

- Semgrep缺失、版本与`expected_version`不一致、规则加载失败或JSON不可解析时，SEC-002记录`error`，不得跳过或伪造。
- 当前远端为cnb.cool；CodeRabbit优先使用CLI，CNB CodeBuddy使用平台文件导入。
- 外部AI评审是辅助证据，不能替代F3独立评审。
- CodeRabbit CLI参数全部从`external_review.cli`配置读取，适配器不硬编码未确认参数。
- 历史G2运行不能直接作为当前阶段3证据。

## 6. 阶段4适配器

目录：`adapters/f3_independent_review/`

| 文件 | 职责 | 主要输出 |
|---|---|---|
| `runner.py` | 阶段4独立评审编排和命令行入口 | `result.json`、`result.md` |
| `codeql_runner.py` | 本地Windows CodeQL建库、分析、SARIF解析和证据绑定 | `codeql-java.sarif`、`codeql-metadata.json` |
| `codeql_adapter.py` | 把CodeQL状态映射为REV-009 | 统一检查结果 |
| `review_writer.py` | 检查单、G3裁定和阶段结果写入 | `review-checklist.json`、`review-decision.json`、`review-report.md` |

阶段4正式CodeQL结果必须绑定当前提交、干净工作树、CodeQL版本、查询包版本和SARIF SHA-256。私有仓库许可未确认时必须记录`not_run`；即使标记为已确认，也必须提供确认人、范围、有效期、授权依据和证据，不得用本地CLI绕过许可。

## 7. F4分层验证适配器

目录：`adapters/f4_layered_verification/`

| 文件 | 职责 | 主要输出 |
|---|---|---|
| `runner.py` | F4/G4编排和命令行入口 | F4当前结果、输入来源和退出码 |
| `preflight.py` | G3、提交、工作树、环境、账号、F1契约和模板基线前置检查 | `preflight.json` |
| `environment_adapter.py` | 当前环境快照、非生产、只读数据库、数据隔离和账号矩阵校验 | 环境/账号摘要 |
| `layer_evaluator.py` | L0-L5、案例、UI/API/DB/文件/权限/并发证据源判定 | `layers.json` |
| `oracle_evaluator.py` | Oracle必需断言、当前证据和证据源覆盖判定 | `oracle-results.json` |
| `defect_classifier.py` | 失败分类、P0/P1关闭和受控风险校验 | `defects.json` |
| `manual_acceptance.py` | 业务/质量签字、实体打印和条件通过校验 | `manual-acceptance.json` |
| `result_writer.py` | 14项G4检查、报告和机器结果写入 | `result.json`、`result.md`、`verification-report.md` |
| `adapters/junit_adapter.py` | JUnit XML归一化 | F4案例结果 |
| `adapters/node_test_adapter.py` | Node TAP归一化 | F4案例结果 |

F4输入必须绑定当前`run_id`、`change_id`、`commit`和`environment_fingerprint`。证据路径必须位于当前运行目录内；文件证据必须存在且`sha256`匹配。Oracle断言必须使用`<ORACLE-ID>-A<序号>`并覆盖定义中的全部`requiredAssertions`；缺少断言、历史证据、生产环境、明文凭据和未关闭P0/P1均失败关闭。

## 8. 后续适配器

| 目录或适配器 | 流程 | 输入 | 输出 |
|---|---|---|---|
| `spec` | F0/F1 | Spec路径、需求编号 | 需求版本、追溯和缺口 |
| `manual` | G0～G4 | 审查表、签字、证据 | 人工结论和审批记录 |

## 9. 测试

```powershell
python -m unittest discover -s E:\proptest\qualityflow\tests -v
```

夹具测试只验证适配器协议和证据安全，不执行订单产品测试。
