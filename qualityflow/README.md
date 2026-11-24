# PROP 质量流程统一架构

> 状态：前五流程架构基线；F2/G2阶段3 PR自审能力已搭建并通过质量工具夹具测试
> 整理日期：2026-11-24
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
- `G0～G5`、`L0～L6` 继续沿用 `systemquality` 原编号，避免历史证据失去对应关系。
- `systemquality` 作为历史治理材料、环境指纹、业务 Oracle、G2 工具和历史证据来源。
- `qualityflow` 作为后续当前配置、模板、运行结果和统一查询入口。
- 历史结果不自动成为当前提交证据。

详细合并规则见 `06-统一体系合并基线.md`。

## 二、当前已完成

### 2.1 架构文档

| 文档 | 内容 |
|---|---|
| `06-统一体系合并基线.md` | 两套体系的事实源、编号、资产迁移和冲突处理 |
| `07-前五流程架构.md` | F0～F4 的组件、输入、活动、输出、检查和门禁 |
| `08-验证结果落地规范.md` | 结果目录、manifest、result.json、索引、证据和查询规则 |
| `09-订单试点前五流程实施清单.md` | 订单模块的前置条件、执行步骤、风险和验收 |
| `10-架构搭建自检记录.md` | 配置、运行初始化、正负向校验和索引工具的骨架自检记录 |
| `11-阶段3PR自审实施说明.md` | F2/G2的PR范围、构建、Lint、Semgrep、Secret、Copilot和人工自审实施说明 |

### 2.2 机读配置

| 文件 | 作用 |
|---|---|
| `config/pipeline.yaml` | 五流程总编排、状态模型、运行目录和来源 |
| `config/gates/f0-requirements-risk.yaml` | G0 检查项 |
| `config/gates/f1-plan-contract.yaml` | G1 检查项 |
| `config/gates/f2-implementation-pr-selfcheck.yaml` | G2 v2 阶段3 PR自审检查项 |
| `config/gates/f3-independent-review.yaml` | G3 检查项和独立评审要求 |
| `config/gates/f4-layered-verification.yaml` | G4 分层验证、业务 Oracle 和人工准出 |
| `config/modules/order-management.yaml` | 订单 Feature、路径、风险、Oracle、账号、证据和阶段3配置入口 |
| `config/profiles/order-stage3-pr-review.yaml` | 订单阶段3路径、工具链、Semgrep、Secret、Copilot和自审清单 |
| `config/profiles/shadow-first.yaml` | 首轮影子模式、人工控制和失败关闭规则 |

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
- `schemas/pr-review.schema.json`
- `schemas/self-review.schema.json`
- `templates/machine/run-manifest.json`
- `templates/machine/stage-result.json`
- `templates/stages/f0-requirements-risk.md`
- `templates/stages/f1-plan-contract.md`
- `templates/stages/f2-implementation-selfcheck.md`
- `templates/stages/f3-independent-review.md`
- `templates/stages/f4-layered-verification.md`
- `templates/stage3/pr-metadata.json`
- `templates/stage3/copilot-review.json`
- `templates/stage3/self-review.json`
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
  --copilot-review-file <copilot-review.json> `
  --self-review-file <self-review.json>

# 重新生成全局、变更级和运行级索引
python E:\proptest\qualityflow\tools\qualityflow.py index
```

工具只写入 `qualityflow`，不导入业务类，不连接业务数据库，不修改 `prop_new`。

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
├─ config/
├─ schemas/
├─ templates/
├─ adapters/
├─ tools/
└─ runs/
   ├─ index.json
   ├─ index.md
   └─ <change-id>/
      ├─ index.json
      ├─ index.md
      └─ <run-id>/
```

## 四、人工与自动边界

- 自动：配置校验、阶段3构建和静态检查、Secret、Semgrep、路径分析、证据存在性和结果一致性；单元、组件、API、数据库、UI和业务Oracle在F4执行。
- 人工：需求口径、方案和权限批准、独立评审、真实缺陷裁定、G4 系统准出。
- AI：可以生成候选风险、影响分析、评审疑点和摘要，不能单独批准或否决发布。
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

## 七、下一步

1. 用 `validate-config` 固化当前配置基线。
2. 以第一个真实订单变更运行 `init-run`，生成 F0～F4 空结果。
3. 完成 F0/F1 文档和 G0/G1 人工确认。
4. 使用真实订单PR输入执行阶段3 PR自审，并处置Semgrep和Copilot发现。
5. 完成 F3 独立评审和 G3 签字。
6. 接入订单 Oracle、账号矩阵、环境指纹和文件证据，完成 F4/G4。
7. 完成三次影子运行后，再评估门禁晋级。

## 八、文档状态说明

- `06～11`、`config/`、`schemas/`、`templates/`、`adapters/`、`tools/` 是当前有效基线。
- `00～05` 保留为需求来源、项目现状、方案推导和历史路线，不作为当前机读配置。
- `systemquality` 保留为历史治理和执行资产，新增运行不再直接写入其 `gates/` 和 `evidence/`。
- 任何与本 README 冲突的旧编号或流程，以 `06-统一体系合并基线.md` 为准。
