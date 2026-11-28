# QualityGate 三个验证框架使用指南

本文汇总 `change_selfcheck`、`independent_review_admission` 和 `test_generation` 三个通用验证模块。三者解决的问题不同：变更自检负责提交前自动检查，独立评审准入负责评审流程与合并门禁，测试生成负责按已明确的测试用例生成测试代码。它们可以配合使用，但彼此不自动代表或替代对方的结论。

## 能力对照

| 模块 | 适用时机 | 可以验证/完成什么 | 主要产物 |
|---|---|---|---|
| `change_selfcheck` | 本地改动或 PR 提交前 | 变更范围、配置的构建/类型检查/Lint/测试命令、Secret 特征、可选 Semgrep 与架构规则、人工自审清单；检查运行前后工作树是否变化 | 输出目录中的 `result.json`、`result.md`、Git 上下文、扫描结果、命令日志和哈希证据 |
| `independent_review_admission` | 需要独立代码评审和合并准入时 | 变更范围、作者/评审人/审批人独立性、人工评审清单、发现跟踪、可选自动命令、可选 CodeQL 深度数据流安全扫描、准入裁定、评审期间工作树完整性 | 输出目录中的 `result.json`、`review-report.md`、发现、准入材料、CodeQL SARIF/摘要（启用时）及日志 |
| `test_generation` | 已明确测试范围、准备落测试代码时 | 按结构化用例生成单元、契约、集成、E2E、韧性五类测试代码；记录需求/源码来源及哈希 | 请求中指定的测试源码，以及同名 `.generation.json` |

## 1. `change_selfcheck`：变更自检门禁

### 能验证什么

- Git 差异中的变更文件、差异上下文，以及配置的允许/禁止路径。
- 配置中声明的构建、类型检查、Lint、测试等命令；命令按参数数组执行，不通过 shell。
- 对变更文本的 Secret 特征扫描；证据不保存命中的原始秘密文本。
- 可选 Semgrep：只扫描本次差异中仍存在的变更文件，并按配置的严重级别阻断。
- 可选架构禁用规则、自审清单和外部评审结果留痕。
- 运行前后工作树指纹，便于确认门禁执行过程中没有意外改动。

它不等价于独立代码评审、全仓安全扫描、完整 UI/API/数据库业务验收或发布审批。Semgrep 的规则集需要另行配置；使用 `auto` 或 Registry 规则集时通常需要网络，离线时可配置本地规则。

### 如何使用

1. 复制并修改 `change_selfcheck/config/example.json`，至少核对仓库路径、允许/禁止路径、命令及哪些检查为必需；如需 Semgrep，在配置中启用 `semgrep`。
2. 若 `self_review.required` 为真，按配置要求准备自审 JSON。
3. 对本地未提交改动运行：

```powershell
python E:\proptest\qualitygate\modules\change_selfcheck\run.py `
  --config E:\proptest\qualitygate\modules\change_selfcheck\config\example.json `
  --repo-root E:\proptest\prop_new `
  --base-ref origin/main `
  --mode local-diff `
  --change-id FEATURE-123 `
  --review-file E:\proptest\qualitygate\runs\FEATURE-123\self-review.json `
  --output-dir E:\proptest\qualitygate\runs\FEATURE-123\selfcheck
```

PR 差异使用 `--mode pull-request --base-ref <基准提交> --head-ref <目标提交>`。PR 模式检查两个提交之间的差异；本地模式检查基准到当前工作树的变化，并纳入未跟踪文件。`origin/main` 只是示例，应替换成目标仓库中可解析的基准 ref。

### 结果怎么看

查看输出目录的 `result.md` 获取摘要，以 `result.json` 和各项证据为准。退出码 `0` 为必需检查通过，`1` 为门禁阻断，`2` 为输入、配置或运行错误。失败关闭：必需检查失败、异常、未执行或缺少必需自审，都不能算通过。

## 2. `independent_review_admission`：独立评审与合并准入

### 能验证什么

- 评审所针对的仓库、基准、目标提交、差异范围及工作树指纹。
- 评审人必须与实现作者分离；审批人不得是实现作者。
- 人工评审清单、发现级别与状态、责任人和期限。
- 可选自动命令，例如静态扫描、许可证检查或构建验证。
- 可选内置 CodeQL：为指定源码创建数据库、执行查询套件、解析 SARIF，并按级别或安全评分门禁。适当配置 Java 构建命令时，可执行跨函数/数据流安全查询。
- `allow`、`conditional`、`block` 裁定；条件准入需要例外编号、到期时间、准入条件和残余风险。
- 评审过程中的工作树完整性及报告/证据哈希。

未关闭的 critical/high 发现阻断准入。必需扫描失败、材料缺失、评审不独立或评审期间工作树发生变化，也不能通过。CodeQL 结果受数据库抽取、构建链、语言和查询套件影响；CodeQL 不等同人工安全评审、动态扫描或渗透测试。

### 如何使用

1. 复制并修改 `independent_review_admission/config/example.json`，配置差异路径、必需评审项及所需自动检查；如需 CodeQL，配置 `codeql` 的语言、源码根目录、构建命令、查询套件和阻断阈值。
2. 依据模板填写两份材料：
   - `templates/review-checklist.json`：每项评审结论及依据、发现列表。
   - `templates/admission-decision.json`：评审人、审批人、裁定和理由；条件准入还要填写例外编号、条件、残余风险及未来到期时间。
3. 运行：

```powershell
python E:\proptest\qualitygate\modules\independent_review_admission\review_gate.py `
  --config E:\proptest\qualitygate\modules\independent_review_admission\config\example.json `
  --repo-root E:\proptest\prop_new `
  --base-ref origin/main `
  --mode local-diff `
  --author "实现人" `
  --reviewer "独立评审人" `
  --approver "审批人" `
  --checklist E:\proptest\qualitygate\runs\FEATURE-123\review-checklist.json `
  --decision E:\proptest\qualitygate\runs\FEATURE-123\admission-decision.json `
  --change-id FEATURE-123 `
  --output-dir E:\proptest\qualitygate\runs\FEATURE-123\admission
```

PR 模式使用 `--mode pull-request --base-ref <基准提交> --head-ref <目标提交>`，并要求本地 `HEAD` 与目标提交一致，避免用其他提交的工作树冒充评审证据。

### 结果怎么看

查看 `review-report.md`、`result.json`、`findings.json` 和自动检查证据；启用 CodeQL 时还可查看 `codeql-results.sarif` 与 `codeql-findings.json`。退出码 `0` 表示 `pass` 或有条件的 `conditional_pass`，`1` 表示准入阻断，`2` 表示配置、输入或运行错误。`conditional_pass` 有明确期限和条件，不是无条件通过。

## 3. `test_generation`：测试代码生成

### 能生成什么

- **Unit 单元测试**：Java JUnit 5 或 Node `node:test`。
- **Contract 契约测试**：Node Fetch + `node:test`，显式检查请求方法/路径、HTTP 状态及响应断言。
- **Integration 集成测试**：Spring Boot/JUnit 5 风格，按给定 Arrange/Act/Assert 生成；是否真实启动 Spring、接数据库取决于请求/profile，不由类型名称自动保证。
- **E2E 浏览器测试**：Playwright Test，使用显式页面步骤和断言。
- **Resilience 韧性测试**：Node `node:test`，要求声明非生产环境、数据隔离和清理策略。

生成器是确定性模板工具。它不会单凭需求文档自动推导完整正确的业务断言，也不会运行测试或宣布通过。测试范围由请求 JSON 的 `cases` 明确给出；需求、实现和既有测试来源用于追溯与帮助设计用例。缺少关键步骤/断言时会生成禁用骨架，而不是伪造通过用例。

### 如何使用

1. 从 `test_generation/examples/` 复制相应类型的示例请求，填入：
   - `requirement_sources`：需求/验收文件与需求编号；
   - `implementation_sources`：被测源码、接口或页面；
   - `existing_test_sources`：相关既有测试（如有）；
   - `profile`：框架及仓库内相对 `output_file`；
   - `cases`：每个用例的需求编号和明确步骤/断言。
2. 生成代码。示例以单元测试为例；`--type` 可选 `unit`、`contract`、`integration`、`e2e`、`resilience`：

```powershell
python E:\proptest\qualitygate\modules\test_generation\generate.py `
  --type unit `
  --request E:\proptest\qualitygate\runs\FEATURE-123\unit.request.json `
  --repo-root E:\proptest\prop_new
```

如需外部 Profile 可添加 `--profile <profile.json>`。默认不覆盖已有文件；仅在确认覆盖是预期行为时加 `--force`。`output_file` 必须是目标仓库内的相对路径，生成器会在其旁边写入同名 `.generation.json`。也可用 `--report <路径>` 指定生成记录位置。

3. 按目标项目实际方式运行生成的测试，例如 Maven、`node --test` 或 Playwright Test；运行结果应另行记录，不能把生成状态当成测试通过。

### 输入与安全注意

- 结构化用例是测试断言的直接来源；需先评审业务预期，避免把当前实现的行为误当作正确需求。
- 生成记录包含输入来源 SHA-256、需求编号、用例状态、生成时间和输出文件哈希，便于追溯。
- 不要把密码、Token 或真实客户敏感数据放入请求 JSON；测试凭据应通过环境变量或安全凭据机制注入。
- 韧性测试不得指向生产环境；需按请求明确隔离数据和清理行为。

## 推荐组合方式

```text
明确需求与用例
      ↓
test_generation 生成测试代码 → 项目测试运行并留存结果
      ↓
change_selfcheck 检查本次改动、规则与必需测试
      ↓
independent_review_admission 独立评审、安全扫描与合并准入
```

这是推荐工作顺序，不是模块间的强制依赖：每个模块都可以独立使用。`change_selfcheck` 和 `independent_review_admission` 均按各自输入/配置形成结论；`test_generation` 只生成代码，不形成质量门禁结论。
