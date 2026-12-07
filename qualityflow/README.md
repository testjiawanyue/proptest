# PROP 质量流程统一架构

> 状态：前五流程架构基线；F2/G2 Semgrep与外部AI评审、F3/G3本地CodeQL独立评审、F4/G4分层验证证据编排已搭建并通过质量工具自测
> 整理日期：2026-11-25
> 当前试点：订单管理
> 业务边界：本目录是项目外质量编排层，不修改 `E:\proptest\prop_new` 的业务源码、事务、接口、页面或构建配置。

## 一、当前统一口径

现有 `qualityflow` 规划和 `E:\proptest\systemquality` 既有质量体系已合并为一条执行链：

```text
F0 需求与风险 -> G0 任务准入
F1 方案与计划 -> G1 设计准入
F2 实现与自检 -> G2 提交前
F3 独立评审 -> G3 合并准入
F4 分层验证 -> G4 系统准出
```

- `F0～F4` 是当前实施的五个流程。
- `F5 发布与灰度`、`F6 线上反馈与闭环` 保留为后续范围。
- `G0～G5`、`L0～L6` 编号保持不变，避免历史证据失去对应关系。
- 业务 Oracle、环境指纹、质量基线、责任人台账和 G2 历史证据已于 2026-12-03 全部并入 `qualityflow`，构成单一事实源。
- `_归档/systemquality` 只作留档查阅，不再被任何配置或代码引用。
- 历史结果不自动成为当前提交证据。

详细合并规则见 `06-统一体系合并基线.md`；并入与归档记录见 `20-治理资产并入与归档说明.md`。

## 二、当前已完成

### 2.1 架构文档

| 文档 | 内容 |
|---|---|
| `06-统一体系合并基线.md` | 两套体系的事实源、编号、资产迁移和冲突处理 |
| `07-前五流程架构.md` | F0～F4 的组件、输入、活动、输出、检查和门禁 |
| `08-验证结果落地规范.md` | 结果目录、manifest、result.json、索引、证据和查询规则 |
| `09-订单试点前五流程实施清单.md` | 订单模块的前置条件、执行步骤、风险和验收 |
| `10-架构搭建自检记录.md` | 配置、运行初始化、正负向校验和索引工具的骨架自检记录 |
| `11-阶段3PR自审实施说明.md` | F2/G2外部AI评审、F3/G3本地CodeQL、独立评审检查单和裁定实施说明 |
| `12-CodeQL本地安装与可用性验证记录.md` | CodeQL CLI、Java查询包、建库、SARIF、已知问题检出和许可核查证据 |
| `13-Semgrep本地安装与可用性验证记录.md` | Semgrep CLI、规则包、JSON/SARIF和阶段3适配器端到端验证证据 |
| `14-F4分层验证实施说明.md` | F4 分层覆盖、Oracle、证据契约、失败关闭、运行入口和当前阻塞 |
| `15-F4账号数据库与数据隔离补充说明.md` | 两类测试账号、只读数据库授权、种子隔离与清理、延期验证项 |
| `16-前五流程贯通实施方案.md` | 条件通过不可传递、REV-009 切 Semgrep、模块化改造与最小贯通路径 |
| `22-自动化流程实施方案.md` | 执行器泛化、通用组装、F0-F3 自动登记、`run-all` 一键编排与实测结果 |

### 2.2 机读配置

| 文件 | 作用 |
|---|---|
| `config/pipeline.yaml` | 五流程总编排、状态模型、运行目录和来源 |
| `config/gates/f0-requirements-risk.yaml` | G0 检查项 |
| `config/gates/f1-plan-contract.yaml` | G1 检查项 |
| `config/gates/f2-implementation-pr-selfcheck.yaml` | G2 v2 阶段3 PR自审检查项 |
| `config/gates/f3-independent-review.yaml` | G3 v2 的11项独立评审检查，包括本地CodeQL、检查单和裁定 |
| `config/gates/f4-layered-verification.yaml` | G4 分层验证、业务 Oracle 和测试证据判定 |
| `config/modules/order-management.yaml` | 订单Feature、路径、风险、Oracle、账号、证据以及阶段3/阶段4配置入口 |
| `config/profiles/order-stage3-pr-review.yaml` | 订单阶段3路径、Maven/npm、Semgrep、Secret、CodeRabbit/CNB CodeBuddy和自审清单 |
| `config/profiles/order-stage4-independent-review.yaml` | 订单阶段4评审人、检查单、本地Windows CodeQL、JDK17/Maven构建和裁定配置 |
| `config/profiles/order-f4-layered-verification.yaml` | 订单F4环境、账号、证据源、Oracle、缺陷和验证范围登记配置 |
| `config/f4/order-test-manifest.json` | 订单L0-L5、L0-lite/L4-lite测试目录和外部执行命令清单 |
| `config/f4/template-baseline.json` | 面单和返送面单模板摘要基线；未审批前不得作为文件通过证据 |
| `config/profiles/shadow-first.yaml` | 首轮影子模式、人工控制和失败关闭规则 |
| `config/oracles/registry.yaml` | 业务 Oracle 注册表：模块、规格来源、断言数、责任方与已知缺口；未登记即校验失败 |
| `config/oracles/*.json` | 产品列表、订单寄送、返送納品書三套业务 Oracle 断言定义 |
| `config/ownership.yaml` | 角色—人员映射、G0～G5 责任覆盖和兼岗硬约束（结构化台账） |
| `config/environments/2026-11-23-environment-fingerprint.json` | 环境指纹，供 F4 前置校验引用 |
| `config/baselines/` | 质量基线与度量基线快照 |
| `config/legacy/` | 历史机读门禁、责任人台账原文、G2 影子运行报告，只作对照 |

订单专用知识全部在模块配置和 Oracle 中，引擎配置中没有订单业务分支。

### 2.3 结果规范

每次运行位于：

```text
qualityflow/runs/<change-id>/<run-id>/
```

每个流程固定生成：

```text
stages/<flow>/result.json
stages/<flow>/result.md
```

其中：

- `result.json` 是唯一机器事实。
- `result.md` 是面向人工的阶段报告。
- `run-manifest.json` 绑定提交、工作树、环境、配置快照和责任人。
- `index.json` 和 `index.md` 提供全局与变更级查询。
- 原始证据放在 `evidence/`，按 git、environment、security、ui、api、db、files、manual 分类。
- 配置快照放在 `config-snapshot/`，运行后不可修改。

完整规则见 `08-验证结果落地规范.md`。

### 2.4 Schema 与模板

- `schemas/run-manifest.schema.json`
- `schemas/stage-result.schema.json`
- `schemas/run-index.schema.json`
- `schemas/stage3-profile.schema.json`
- `schemas/stage4-profile.schema.json`
- `schemas/pr-review.schema.json`
- `schemas/self-review.schema.json`
- `schemas/codeql-evidence.schema.json`
- `schemas/review-checklist.schema.json`
- `schemas/review-decision.schema.json`
- `schemas/f4-profile.schema.json`
- `schemas/environment-snapshot.schema.json`
- `schemas/account-matrix.schema.json`
- `schemas/test-manifest.schema.json`
- `schemas/layer-results.schema.json`
- `schemas/oracle-results.schema.json`
- `schemas/defects.schema.json`
- `schemas/manual-acceptance.schema.json`
- `templates/machine/run-manifest.json`
- `templates/machine/stage-result.json`
- `templates/stages/f0-requirements-risk.md`
- `templates/stages/f1-plan-contract.md`
- `templates/stages/f2-implementation-selfcheck.md`
- `templates/stages/f3-independent-review.md`
- `templates/stages/f4-layered-verification.md`
- `templates/stage3/pr-metadata.json`
- `templates/stage3/external-review.json`
- `templates/stage3/coderabbit-review.json`
- `templates/stage3/self-review.json`
- `templates/stage4/review-checklist.json`
- `templates/stage4/review-decision.json`
- `templates/stage4/review-decision.md`
- `templates/stage4/codeql-metadata.json`
- `templates/f4/environment-snapshot.json`
- `templates/f4/account-matrix.json`
- `templates/f4/layers.json`
- `templates/f4/oracle-results.json`
- `templates/f4/defects.json`
- `templates/f4/manual-acceptance.json`
- `templates/change/index.md`

### 2.5 工具

`tools/qualityflow.py` 提供：

```powershell
# 校验配置、Schema 和模板
python E:\proptest\qualityflow\tools\qualityflow.py validate-config

# 创建一次 F0-F4 运行
python E:\proptest\qualityflow\tools\qualityflow.py init-run `
  --change-id ORDER-001 `
  --title '订单试点变更' `
  --module order-management `
  --risk-level P1 `
  --commit 0000000 `
  --working-tree dirty `
  --environment-fingerprint 22b04e2e... `
  --author 作者 `
  --executor 执行人 `
  --reviewer 独立评审人 `
  --approver 审批人 `
  --created-by 质量负责人

# 校验运行清单、阶段结果、证据和门禁语义
python E:\proptest\qualityflow\tools\qualityflow.py validate-run `
  E:\proptest\qualityflow\runs\ORDER-001\<run-id>

# 校验阶段3配置快照（不执行检查）
python E:\proptest\qualityflow\tools\qualityflow.py run-stage3 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --validate-only

# 执行阶段3 PR提交前自审
python E:\proptest\qualityflow\tools\qualityflow.py run-stage3 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --mode pull-request `
  --repo-root E:\proptest\prop_new `
  --base-commit <base-sha> `
  --head-commit <head-sha> `
  --pr-metadata-file <pr-metadata.json> `
  --external-review-file <external-review.json> `
  --external-review-provider coderabbit `
  --self-review-file <self-review.json>

# 校验阶段4配置（不执行CodeQL）
python E:\proptest\qualityflow\tools\qualityflow.py run-stage4 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --validate-only

# 执行阶段4独立评审和本地Windows CodeQL
python E:\proptest\qualityflow\tools\qualityflow.py run-stage4 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --reviewer '<独立评审人>' `
  --review-checklist-file <review-checklist.json> `
  --review-decision-file <review-decision.json>

# 校验F4配置和测试目录（不执行订单测试）
python E:\proptest\qualityflow\tools\qualityflow.py run-f4 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --validate-only

# 读取测试执行方产出的标准输入并形成G4结论
python E:\proptest\qualityflow\tools\qualityflow.py run-f4 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --repo-root E:\proptest\prop_new

# 重新生成全局、变更级和运行级索引
python E:\proptest\qualityflow\tools\qualityflow.py index

# --- 自动化链路（2026-12-04 新增）---

# 按层级执行 F4 测试清单用例（L0-L5 通用，manual 拒跑）
python E:\proptest\qualityflow\tools\qualityflow.py run-layers `
  --run-dir E:\proptest\qualityflow\runs\<change-id>\<run-id> `
  --layer all

# 通用组装 F4 输入六件套（模块无关，缺证据降级为 not_run）
python E:\proptest\qualityflow\tools\qualityflow.py compose-f4 `
  --run-dir E:\proptest\qualityflow\runs\<change-id>\<run-id> `
  --module <module-id> `
  --env-file E:\proptest\auto-explore\.env

# 自动登记 F0/F1 结果，或生成 F2/F3 评审输入
python E:\proptest\qualityflow\tools\qualityflow.py autogen `
  --run-dir E:\proptest\qualityflow\runs\<change-id>\<run-id> `
  --flow F0

# 一键编排 F0-F4（支持 --dry-run / --resume-from / --auto-manual）
python E:\proptest\qualityflow\tools\qualityflow.py run-all `
  --change-id <change-id> --module <module-id> --risk-level P1 `
  --base-commit <base-sha> --layers all `
  --env-file E:\proptest\auto-explore\.env


# 机制回归（含 F0→F4 贯通、红线、过期例外、scope 越界用例）
python -m pytest E:\proptest\qualityflow\tests -q
```

F4 的 `run-f4` 是证据编排器：它消费 Maven/JUnit、Node test、WebAuto、auto-explore、API/DB 探针等测试执行器产出的标准 JSON，统一判定 Oracle、证据、缺陷和验证范围登记，不会自己伪造订单测试结果。工具只写入 `qualityflow`，不导入业务类，不连接业务数据库，不修改 `prop_new`。

## 三、目录结构

```text
qualityflow/
├─ README.md
├─ 00-附件原文抽取.md
├─ 01-项目现状与质量基线.md
├─ 02-八环节差距与目标流程.md
├─ 03-解耦配置与拦截架构.md
├─ 04-订单管理试点实施方案.md
├─ 05-实施路线与验收清单.md
├─ 06-统一体系合并基线.md
├─ 07-前五流程架构.md
├─ 08-验证结果落地规范.md
├─ 09-订单试点前五流程实施清单.md
├─ 10-架构搭建自检记录.md
├─ 11-阶段3PR自审实施说明.md
├─ 12-CodeQL本地安装与可用性验证记录.md
├─ 13-Semgrep本地安装与可用性验证记录.md
├─ 14-F4分层验证实施说明.md
├─ 15-F4账号数据库与数据隔离补充说明.md
├─ 16-前五流程贯通实施方案.md
├─ 17-产品列表五流程运行记录.md
├─ 18-门禁级联解耦与问题台账调整方案.md
├─ 19-产品列表五流程最终结果-20261203.md
├─ 20-治理资产并入与归档说明.md
├─ config/
│  ├─ oracles/                 # 业务 Oracle 单一事实源 + registry.yaml 注册表
│  ├─ environments/            # 环境指纹（原 systemquality/environments）
│  ├─ baselines/               # 质量与度量基线（原 systemquality/baselines）
│  ├─ ownership.yaml           # 角色—人员映射与门禁责任（结构化）
│  ├─ legacy/                  # 历史机读门禁、责任人台账原文、G2 影子运行报告
│  ├─ f4/
│  ├─ profiles/
│  └─ gates/
├─ assets/
│  └─ legacy-g2/               # 历史 G2 影子运行证据（原 systemquality/gates）
├─ schemas/
├─ templates/
├─ adapters/
├─ tools/
│  └─ legacy/                  # G2 影子编排与失败分类（原 systemquality/tools）
├─ tests/
└─ runs/
   ├─ index.json
   ├─ index.md
   └─ <change-id>/
      ├─ index.json
      ├─ index.md
      └─ <run-id>/
```

## 四、人工与自动边界

- 自动：配置校验、阶段3构建和静态检查、Secret、Semgrep、外部AI评审导入、阶段4静态安全扫描（默认 Semgrep，CodeQL 为增强项）、F4输入契约校验、当前证据绑定、Oracle断言覆盖、缺陷分级和验证范围登记校验。
- F4执行边界：Maven/JUnit、Node test、WebAuto、auto-explore、API/DB探针和文件检查由对应专业执行器运行；F4读取其当前运行产物，不把历史运行的V5报告当作当前证据。
- 人工：需求口径、方案和权限批准、独立评审、真实缺陷裁定、G4 结论复核（签字环节已移除）。
- AI：CodeRabbit和CNB CodeBuddy可生成候选风险、影响分析、评审疑点和摘要；发现必须分级处置，不能单独批准或否决发布。
- 自动探索：只能产生 `unconfirmed` 或候选发现，必须复现或人工裁定后才能进入确定性结果。
- 工具故障、权限不足、环境不可用和证据缺失必须记录为 `error`、`not_run` 或 `pending`，不得写成通过。

## 五、订单试点边界

纳入：

- `FEAT-10-order`
- `FEAT-11-shipment`
- `FEAT-19-order-batch-print`
- 权限和直接 URL
- 订单、寄送、关系、占用和文件一致性
- 模板、PDF/Excel、下载和实体打印人工验收

暂不纳入：

- F5/F6 自动发布和线上自动对账
- 全模块推广
- 生产写操作
- 未确认权限语义的自动放行
- 实体打印全自动判定

## 六、当前重要待确认事项

1. 订单写接口是否允许仅持有批量打印页面权限的账号调用。
2. 测试账号矩阵、数据种子和只读数据库账号尚未补齐。
3. 模板 CRLF、manifest 哈希和前端测试夹具问题仍需独立修复。
4. 当前 `prop_new` 工作树不干净，新运行必须标记 `dirty-worktree`，不能冒充干净提交证据。
5. 实体打印验收人、打印清单和签字格式需要指定。
6. 自动门禁的 CI 入口尚未确定，首轮只能在人工或独立运行器上执行。
7. 本地CodeQL CLI 2.27.6已安装，Java建库、查询和SARIF生成冒烟验证已通过；官方条款要求私有代码具备付费授权。当前无组织授权证据，`license_confirmed`保持`false`，CodeQL只能记录`not_run`。
8. CodeQL查询包已固定为`codeql/java-queries@1.12.2`；在许可确认、干净提交和新运行清单出现前，REV-009仍只能阻断或生成预览证据。
9. Semgrep 1.187.0已安装到`E:\proptest\tools\semgrep-venv\Scripts\semgrep.exe`，`p/java`、`p/javascript`、JSON、SARIF和阶段3适配器端到端验证已通过。
10. F4 的测试账号、只读数据库、数据种子/清理、当前环境快照、模板基线和实体打印验收仍未闭环；`run-f4` 只能产出 `not_run`、`block` 或预览，不能声称 G4 通过。
11. F4 测试清单中的案例目前均为 `configured-not-executed`，案例存在不等于执行通过；必须在当前提交和当前环境重跑并回填标准证据。

## 七、下一步

1. 用 `validate-config` 固化当前配置基线。
2. 以第一个真实订单变更运行 `init-run`，生成 F0～F4 空结果。
3. 完成 F0/F1 文档和 G0/G1 人工确认。
4. 使用真实订单PR输入执行阶段3 PR自审，并处置Semgrep、CodeRabbit和CNB CodeBuddy发现；Semgrep已具备本地执行条件。
5. 取得CodeQL付费授权证据、清理工作树并创建新运行后，执行阶段4本地CodeQL，完成独立评审和G3签字。
6. 补齐 F4 账号矩阵、只读数据库、数据隔离/清理、当前环境快照、模板审批和实体打印验收，随后用测试执行方产出的标准 JSON 执行 `run-f4`。
7. 完成三次影子运行后，再评估门禁晋级；当前 F4 配置和自测完成不等于真实订单 G4 已通过。

## 八、文档状态说明

- `06～16`、`config/`、`schemas/`、`templates/`、`adapters/`、`tools/` 是当前有效基线。
- `00～05` 保留为需求来源、项目现状、方案推导和历史路线，不作为当前机读配置。
- `systemquality` 保留为历史治理和执行资产，新增运行不再直接写入其 `gates/` 和 `evidence/`。
- 任何与本 README 冲突的旧编号或流程，以 `06-统一体系合并基线.md` 为准。
