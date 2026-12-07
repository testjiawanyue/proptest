# 多项目测试脚本生成器

> 新增：需求测试点全覆盖流程见 [COVERAGE_FLOW.md](COVERAGE_FLOW.md)。该流程通过测试点目录、覆盖矩阵、执行证据和覆盖报告回答“测了哪些需求点、哪些层验证、是否执行通过”。原有单类型生成命令继续可用。

当前实现五种类型生成器：Unit 支持 Java JUnit 5 和 Node `node:test`；Contract 支持 Node Fetch 契约测试；Integration 支持 Spring Boot + JUnit 5；E2E 支持 Playwright Test；Resilience 支持 Node `node:test`。各类型均通过 Profile 选择框架和输出格式，缺失行为信息时产出禁用骨架而不是编造断言。生成代码不等同于已编译或已通过。

## 目录结构

```text
test_generation/
├─ README.md
├─ generate.py                    # 单类型测试代码生成 CLI
├─ catalog.py                     # 需求测试点目录校验
├─ plan_suite.py                  # 生成五类 request、覆盖矩阵和套件清单
├─ run_suite.py                   # 按套件清单一次生成全部测试
├─ verify_coverage.py             # 生成/执行证据/测试点覆盖门禁
├─ suite_common.py                # 覆盖流程共享工具
├─ COVERAGE_FLOW.md               # 需求测试点全覆盖流程说明
├─ schemas/
│  ├─ generation-request.schema.json
│  ├─ requirement-catalog.schema.json
│  ├─ suite-profile.schema.json
│  ├─ coverage-matrix.schema.json
│  ├─ suite-manifest.schema.json
│  ├─ execution-evidence.schema.json
│  ├─ unit-profile.schema.json
│  └─ generation-report.schema.json
├─ profiles/
│  ├─ README.md
│  ├─ java-junit5.json
│  └─ node-test.json
├─ generators/
│  ├─ __init__.py                 # 类型注册表；未实现类型失败关闭
│  ├─ common.py
│  ├─ unit/                       # 已实现
│  │  ├─ validator.py
│  │  ├─ java_junit5.py
│  │  └─ node_test.py
│  ├─ contract/                   # Node Fetch + node:test
│  ├─ integration/                # Spring Boot + JUnit 5
│  ├─ e2e/                        # Playwright Test
│  └─ resilience/                 # Node node:test + 安全约束
├─ examples/
└─ tests/
```

`schemas` 是稳定的输入输出契约；当前 CLI 同时执行等价的内置校验，不强制安装第三方 JSON Schema 库。`profiles` 保存技术栈默认值，不保存业务规则。`generators` 中每种测试类型独立维护校验器和渲染器。

## 需求与上下文来源

每次生成请求须显式提供：

1. **需求来源**：需求规格、验收标准、业务规则/Oracle、缺陷及回归说明。放入 `requirement_sources`，填写仓库相对路径和关联需求编号。若需求文档位于业务仓库外（例如 `../spec`），需通过 `source_roots` 显式授权只读需求目录；业务源码和生成文件不允许借该配置逃出仓库。
2. **实现来源**：本次目标源码、调用协议、关键依赖。放入 `implementation_sources`。生成器会验证文件存在并记录 SHA-256；目标源码用于人工或智能生成环节理解实际 API，不能只给一个模块名。
3. **既有测试来源**：同模块测试、fixture、mock、断言习惯。放入 `existing_test_sources`，用于沿用本项目测试风格。
4. **项目约定**：测试命名、框架版本、运行命令、数据隔离要求等，放入 `project_conventions` 或 `profile`。
5. **结构化用例**：每条用例把 `requirement_ids` 映射到 `arrange`、`act`、`assert`。这是生成真实断言的直接依据；生成器不从自然语言自行编造预期行为。

优先级建议：明确验收标准/业务 Oracle > 已批准接口契约 > 需求规格 > 当前实现 > 历史测试。实现代码只能帮助理解现状，不能反过来自动充当“需求正确性”的唯一来源；源码与需求冲突时应先标记待裁定。

## 生成单元测试

复制一个示例请求并替换来源路径、类名、测试包、测试风格和用例：

```powershell
python E:\proptest\qualitygate\test_generation\generate.py `
  --type unit `
  --request E:\project\qualitygate\unit-request.json `
  --repo-root E:\project
```

支持 `java-junit5` 和 `node-test`。也可将技术栈默认值独立放入 profile：

```powershell
python E:\proptest\qualitygate\test_generation\generate.py `
  --type unit `
  --profile E:\project\qualitygate\profiles\java-junit5.json `
  --request E:\project\qualitygate\unit-request.json `
  --repo-root E:\project
```

请求中的 `profile` 字段会覆盖外部 profile 的同名值。`output_file` 必须是仓库内相对路径；默认不覆盖已有文件。确认需要覆盖时显式传 `--force`。生成记录包含所有输入文件 SHA-256、profile 来源、关联需求编号、生成文件哈希及每条用例状态。

### 用例输入规则

- 每条用例必须有唯一 `id` 和至少一个 `requirement_ids`。
- 当 `arrange`、`act`、`assert` 都明确提供时，生成普通 JUnit/Node 测试代码，状态记为 `generated`。
- 任一关键部分缺失时，生成禁用/跳过的占位测试，状态为 `scaffolded-disabled`；它不会冒充已验证的测试。
- 用户提供的代码片段会作为代码写入目标测试文件，必须来自可信输入并经过人工审查。

## 能否生成已有业务的真实单测

可以生成贴合现有业务结构的测试代码，前提是提供目标实现、该项目已有测试/fixture 和明确的用例断言。生成器负责模板、命名、需求追溯和测试代码落盘；测试构造、mock 行为和预期结果需要由测试设计或审查确认。通用生成器不可能只凭 `unit` 这一类型选择就可靠推断每个业务的正确断言。

首版目前是**确定性模板生成器**：`cases` 中的 Arrange/Act/Assert 会直接渲染成可执行代码；缺失时只产出禁用脚手架。若要从需求文档和源码自动提炼用例，后续可增加“分析/候选用例”阶段，但候选应经人工确认后再进入正式代码生成，且生成代码仍须在目标项目编译和运行。

## 输出与边界

- 输出：指定测试源码，以及同名 `.generation.json` 生成记录。
- 不会运行测试，也不写测试通过结论；生成后应使用项目自己的 Maven、Node 或其他测试命令运行。
- 不修改实现源码、不自动覆盖旧测试、不生成数据库破坏性清理逻辑。
- 来源必须位于目标仓库内，生成文件必须位于仓库内；密码、Token 和客户数据不得放入请求 JSON。
- 首版适配器仅为 Java JUnit 5 与 Node `node:test`。扩展其他框架时新增对应 renderer，并保留同一需求追溯及生成报告契约。

## 其他类型生成

- `contract`：请求中显式提供方法、路径、预期状态和字段断言；Profile 提供 `base_url`。接口规范文件作为需求来源留痕，不由生成器从实现响应反推。
- `integration`：使用 Spring Boot + JUnit 5；Profile 放 package、测试类、依赖注入字段和导入，case 显式提供 Arrange/Act/Assert Java 代码。
- `e2e`：使用 Playwright Test；Profile 提供 base URL 和可选页面对象 import，case 显式提供准备、页面对象步骤和断言。
- `resilience`：使用 Node `node:test`；必须声明非生产环境、数据隔离和清理，case 显式提供安排、动作及最终态断言。不满足安全条件则禁用测试。

每种类型均有独立 Profile 示例和 JSON Schema，详见 `profiles/`、`schemas/` 及各模块 README。运行方式统一为 `generate.py --type <类型> --request <请求.json> --profile <profile.json> --repo-root <项目根目录>`。首次使用时复制相应 `examples/` 请求，按业务补充来源、需求编号和已评审的断言片段。

适配设计遵循已有测试资产体现的通用模式：JUnit/Node 原生测试框架、持久层映射资源可加载验证、API 状态与响应断言、Playwright 可观察 UI 流程，以及韧性测试的并发时序与最终状态证据。这里封装的是类型模板与输入契约，不复制任何业务用例或项目私有规则。示例中的待补充请求预期会生成禁用骨架；注释和 TODO 不会计为可执行步骤/断言。
