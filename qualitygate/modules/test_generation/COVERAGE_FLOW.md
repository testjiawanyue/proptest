# 需求测试点全覆盖流程

本流程把测试生成从“按零散用例渲染代码”扩展为“需求测试点目录 → 多层测试矩阵 → 五类测试生成 → 执行证据 → 覆盖报告”。原有 `generate.py --type ...` 用法保持兼容。

## 1. 流程总览

```text
需求/验收/缺陷回归
      ↓
requirement-catalog.json    人工拆解并批准原子测试点、Oracle、推荐测试层
      ↓
plan_suite.py              生成五类 request、coverage-matrix、suite-manifest
      ↓
run_suite.py               调用现有五类 renderer 生成测试代码
      ↓
项目自己的 Maven / Node / Playwright / API / DB 测试
      ↓
execution-evidence.json    汇总执行结果和证据位置
      ↓
verify_coverage.py         校验测试点、断言、生成状态、执行状态和漂移
      ↓
requirement-coverage.md/json
```

关键边界：工具不自动把当前实现当需求，也不把“已生成”算作“已通过”。测试点目录必须人工批准；测试必须实际执行并有证据，覆盖报告才能给 `passed`。

## 2. 编写需求测试点目录

从 `examples/requirement-catalog.json` 复制并改造。每个自动化测试点至少包含：

- `id`：稳定的测试点 ID，例如 `TP-ORDER-QTY-002`；
- `requirement_ids`：对应需求或验收编号；
- `risk_level`：`P0`～`P3`；
- `expected_results`：可审计的业务 Oracle，每个预期有唯一 ID；
- `recommended_layers`：推荐测试层，可选 `unit`、`contract`、`integration`、`e2e`、`resilience`；
- `verification.<layer>`：该层的明确输入、动作和断言代码片段；
- `status` 顶层必须为 `approved`，规划器才接受。

其中断言字段不能只写普通操作语句：Java 断言需出现 `assert...` 或 `verify(...)`，Node 断言需出现 `assert.`，Playwright 断言需出现 `expect(...)`。这能在规划阶段拦截“有操作、无 Oracle”的伪测试。

不适合自动化的点可标记为：

- `manual`：批准保留人工验证，必须写 `rationale`；
- `blocked`：当前环境或依赖阻塞；
- `out-of-scope`：经批准明确不在本次范围。

如果需求文档不在业务代码仓库内（本项目常见为 `--repo-root E:\proptest\prop_new`，需求位于 `E:\proptest\spec`），必须在 catalog 顶层显式授权只读需求来源根目录：

```json
"source_roots": [
  {"path": "..", "purpose": "PROP 工作区需求文档目录"}
],
"requirement_sources": [
  {"kind": "specification", "path": "../spec/spec11-24/xxx.md", "requirement_ids": ["FEAT-10-6.6"]}
]
```

`source_roots` 只允许用于仓库外需求文档；实现源码、既有测试、项目约定和生成文件仍必须位于业务代码仓库内。每个测试点的 `requirement_ids` 必须能在 `requirement_sources` 中找到来源。

校验目录：

```powershell
python E:\proptest\qualitygate\modules\test_generation\catalog.py `
  --catalog E:\proptest\qualitygate\runs\FEATURE-10\requirement-catalog.json `
  --repo-root E:\proptest\prop_new `
  --require-approved `
  --output E:\proptest\qualitygate\runs\FEATURE-10\catalog-validation.json
```

## 3. 配置五类技术栈

从 `examples/suite-profile.json` 复制，只配置本模块需要的测试层。每层必须指定框架和仓库内 `output_file`。例如：

- Java 单元：`java-junit5`；
- Node 单元：`node-test`；
- API 契约：`node-test-fetch`；
- Java 集成：`java-spring-junit5`；
- 浏览器 E2E：`playwright-test`；
- 韧性：`node-test`，且必须声明非生产、隔离数据和清理方式。

建议在层配置中写 `test_depth`，避免名称误导：

- `unit-isolated`
- `controller-mock-service`
- `spring-slice`
- `database-integration`
- `full-system-e2e`

## 4. 规划覆盖矩阵和五类请求

```powershell
python E:\proptest\qualitygate\modules\test_generation\plan_suite.py `
  --catalog E:\proptest\qualitygate\runs\FEATURE-10\requirement-catalog.json `
  --suite-profile E:\proptest\qualitygate\runs\FEATURE-10\suite-profile.json `
  --repo-root E:\proptest\prop_new `
  --out-dir E:\proptest\qualitygate\runs\FEATURE-10\suite `
  --force
```

输出：

- `unit.request.json`
- `contract.request.json`
- `integration.request.json`
- `e2e.request.json`
- `resilience.request.json`
- `coverage-matrix.json`：测试点、Oracle、层级、用例 ID、输出文件的映射；
- `suite-manifest.json`：后续一次生成全部测试的清单。

规划器会检查：目录是否批准、来源文件是否存在、需求编号是否有来源、每个 Oracle 是否至少分配给一层、断言字段是否包含真实断言调用、每层是否有真实步骤、套件 Profile 是否覆盖推荐测试层，以及缺失 `base_url`、`target_class`、韧性测试非生产隔离/真实清理等 Profile 问题是否在生成前暴露。覆盖矩阵同时记录需求和实现来源的 SHA-256，后续来源变化会判定为漂移。

## 5. 生成测试代码

```powershell
python E:\proptest\qualitygate\modules\test_generation\run_suite.py `
  --manifest E:\proptest\qualitygate\runs\FEATURE-10\suite\suite-manifest.json `
  --force
```

也可以继续使用原有单类型命令：

```powershell
python E:\proptest\qualitygate\modules\test_generation\generate.py `
  --type e2e `
  --request E:\proptest\qualitygate\runs\FEATURE-10\suite\e2e.request.json `
  --repo-root E:\proptest\prop_new `
  --force
```

生成记录中的每个用例会保留：

- `requirement_ids`
- `test_point_ids`
- `assertion_ids`
- `generated` 或 `scaffolded-disabled`

禁用骨架、TODO、纯注释不能算覆盖。

## 6. 执行测试并沉淀证据

测试仍由项目自己的命令执行，例如 Maven、`node --test` 或 Playwright Test。执行后编写 `execution-evidence.json`，格式见 `examples/execution-evidence.json`：

```json
{
  "schema_version": "1.0",
  "environment": "local-test",
  "results": [
    {
      "layer": "unit",
      "case_id": "UT-TP-ORDER-QTY-002",
      "test_point_ids": ["TP-ORDER-QTY-002"],
      "assertion_ids": ["OR-ORDER-QTY-002"],
      "status": "passed",
      "evidence": [
        {"kind": "surefire-xml", "path": "ruoyi-prop/target/surefire-reports/...xml"}
      ]
    }
  ]
}
```

`status` 支持 `passed`、`failed`、`skipped`、`error`。只有 `passed` 计入覆盖；跳过和错误都阻断执行门禁。显式证据还必须满足：

- `test_point_ids` 必须准确指向当前用例对应的测试点；
- `assertion_ids` 必须与该用例在覆盖矩阵中的 Oracle 集合一致；
- 至少提供一个可打开的本地证据文件，或一个 HTTP/HTTPS 证据链接；
- 证据路径可相对 evidence JSON 所在目录，也可相对业务仓库根目录。

因此，执行器不能只填写“passed”；必须沉淀日志、JUnit XML、API/DB 断言结果、截图或 Trace 的实际位置。

也可以传入 JUnit XML：

```powershell
python E:\proptest\qualitygate\modules\test_generation\verify_coverage.py `
  --catalog ... `
  --matrix ... `
  --junit E:\proptest\prop_new\ruoyi-prop\target\surefire-reports\TEST-*.xml
```

复杂业务流程仍建议使用显式证据 JSON，因为 JUnit XML 通常无法可靠表达每个业务 Oracle、API 响应、数据库断言、截图和 Trace。

## 7. 生成覆盖报告

```powershell
python E:\proptest\qualitygate\modules\test_generation\verify_coverage.py `
  --catalog E:\proptest\qualitygate\runs\FEATURE-10\requirement-catalog.json `
  --matrix E:\proptest\qualitygate\runs\FEATURE-10\suite\coverage-matrix.json `
  --repo-root E:\proptest\prop_new `
  --evidence E:\proptest\qualitygate\runs\FEATURE-10\execution-evidence.json `
  --out-dir E:\proptest\qualitygate\runs\FEATURE-10\coverage `
  --require-execution
```

输出：

- `requirement-coverage.json`：机器可读完整结果，包含测试点、Oracle、层级、用例 ID、测试深度、执行状态和证据；
- `requirement-coverage.md`：审核用报告，逐点展示业务 Oracle、每层用例、测试深度、执行状态和证据位置；
- `uncovered-points.json`：未通过、未执行、阻断或人工/阻塞项。

结论：

- `passed`：自动化测试点均生成、执行通过，所有 Oracle 有通过证据；
- `not-executed`：测试生成完整，但缺少执行证据；
- `blocked`：用例缺失、生成了禁用骨架、哈希漂移、测试失败、跳过或证据不足。

使用 `--require-execution` 时，只有 `passed` 返回退出码 0。

## 8. 五类测试的分工

| 层级 | 主要验证 | 不应替代 |
|---|---|---|
| unit | 领域规则、解析、边界值、纯函数、状态转换 | HTTP、数据库、页面 |
| contract | 方法、路径、状态码、业务码、响应字段、鉴权要求 | 数据一致性和页面联动 |
| integration | Controller/Service/Mapper/数据库/事务/操作记录 | 仅 Mock Service 不能算完整集成 |
| e2e | 用户旅程、弹窗、默认值、跨页面结果 | 不应重复全部边界值 |
| resilience | 幂等、重复提交、并发、超时重放、故障恢复 | 普通对象深拷贝不能代表系统韧性 |

## 9. 漂移和失效控制

覆盖验证会检查：

- catalog 在矩阵生成后是否变化；
- coverage-matrix 是否仍对应当前传入的业务仓库；
- suite profile 在矩阵生成后是否变化；
- 需求或实现来源文件在矩阵生成后是否变化；
- request 在测试生成后是否变化；
- 测试文件在生成后是否变化；
- 生成记录中的测试点、Oracle 和来源是否与覆盖矩阵一致；
- 用例是否映射到正确测试点；
- 断言 ID 是否覆盖 catalog 中声明的 Oracle；
- 显式执行证据是否准确映射到对应测试点和 Oracle，证据文件是否存在；
- 用例是否真实生成，而非跳过/TODO；
- 执行证据是否为通过状态。

需求、源码、接口或测试框架变化后，应重新批准 catalog、重新规划并生成报告，不能沿用旧覆盖结论。
