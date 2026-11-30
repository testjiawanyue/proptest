# qualityflow 工具说明

`qualityflow.py` 是前五流程的统一入口，负责：

- 校验配置、Schema、模板、阶段3、阶段4和F4配置档。
- 创建 F0～F4 运行目录和配置快照。
- 执行阶段3 PR提交前自审、阶段4独立评审和本地CodeQL，以及F4证据编排、Oracle和G4判定。
- 校验运行清单、阶段结果、证据路径和门禁语义。
- 生成运行级、变更级和全局索引。

它不负责：

- 修改 `prop_new` 业务代码。
- 在阶段3或F4直接生成订单单元测试、API、数据库、UI或业务Oracle结果；这些结果由测试执行方产出，工具只消费当前运行的标准化输入。
- 自动批准 G0～G4。
- 用历史结果替代当前提交证据。

## 1. 配置校验

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py validate-config
```

校验内容：

- `pipeline.yaml` 是否按 F0～F4 声明。
- G0～G4 配置是否存在且唯一，检查ID是否重复。
- G2是否为v2，且声明`unit_tests: deferred_to_F4`和`AI-001: external-review`。
- G3是否为v2，且包含REV-001至REV-011、本地CodeQL和G3裁定配置。
- 订单模块是否声明Feature、路径、Oracle以及阶段3/阶段4/F4配置入口。
- 阶段3/阶段4/F4配置档、Schema、模板和测试清单是否可解析；F4风险层级、关键Oracle和证据源是否覆盖。

## 2. 创建运行

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py init-run `
  --change-id ORDER-001 `
  --title '订单试点变更' `
  --module order-management `
  --risk-level P1 `
  --commit 0000000 `
  --working-tree dirty `
  --diff-hash '<git diff 哈希>' `
  --environment-fingerprint '<环境指纹>' `
  --author '<实现作者>' `
  --executor '<执行人>' `
  --reviewer '<独立评审人>' `
  --approver '<审批人>' `
  --created-by '<创建人>'
```

会生成：

- `run-manifest.json`
- `config-snapshot/`，包含`stage3-profile.yaml`和`stage4-profile.yaml`
- 五个阶段的`result.json`和`result.md`
- 空的证据分类目录
- 运行级和全局索引

默认所有检查为`not_run`，不会伪造通过。

## 3. 阶段3配置检查

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py run-stage3 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --validate-only
```

该命令只验证：

- 运行清单和G2配置存在。
- G2为v2配置。
- 阶段3配置档已复制到运行快照。
- 模块与运行清单一致。

它不执行Maven、npm、Semgrep、Secret或人工自审。

## 4. 执行阶段3 PR自审

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py run-stage3 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --mode pull-request `
  --repo-root E:\proptest\prop_new `
  --base-commit '<base-sha>' `
  --head-commit '<head-sha>' `
  --pr-metadata-file '<pr-metadata.json>' `
  --external-review-file '<external-review.json>' `
  --external-review-provider coderabbit `
  --self-review-file '<self-review.json>'
```

常用参数：

| 参数 | 说明 |
|---|---|
| `--mode local-diff` | 校验当前工作树相对基准提交的差异 |
| `--mode pull-request` | 校验基准到目标提交的PR差异 |
| `--scan-full-semgrep` | 扫描配置的全部目标目录，而非仅变更文件 |
| `--profile` | 临时指定阶段3配置档；默认使用运行快照 |
| `--validate-only` | 只检查配置，不执行门禁 |

执行前提：

- F1结果必须为`pass`，否则运行器阻止越过G1。
- 当前阶段3结果必须是`pending`或`not_run`。
- 差异必须有需求编号和允许范围内的文件。
- 必须提供有效人工自审文件才能通过SELF-005。
- Semgrep固定为`1.187.0`，路径为`E:\proptest\tools\semgrep-venv\Scripts\semgrep.exe`；缺失、版本不符或规则加载失败时SEC-002记录`error`，不能判定通过。
- AI-001是辅助检查；CodeRabbit CLI或CNB CodeBuddy文件缺失时记录`not_run`，不能伪造通过。

主要输出：

```text
stages/f2-implementation-selfcheck/
├─ result.json
├─ result.md
├─ self-check.md
├─ gate-results.json
├─ findings.json
├─ failure-classification.json
├─ pr-review.json
├─ self-review.json
└─ raw/<attempt>/
```

## 5. 执行阶段4独立评审

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py run-stage4 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --reviewer '<独立评审人>' `
  --review-checklist-file '<review-checklist.json>' `
  --review-decision-file '<review-decision.json>'
```

可选参数：

| 参数 | 说明 |
|---|---|
| `--codeql-preview` | 允许工作树不干净或提交不一致时生成预览SARIF；仍不可作为G3正式证据 |
| `--profile` | 临时指定阶段4配置档；默认使用运行快照 |
| `--validate-only` | 只检查阶段4配置和评审人独立性 |

执行前提：

- F2/G2结果为`pass`。
- 评审人独立于实现作者。
- 检查单覆盖全部必填REV项。
- G3裁定文件字段完整。
- 私有仓库CodeQL付费授权已取得，且确认人、范围、有效期和证据完整；仅有本地CLI不等于已授权。
- 正式结果要求工作树干净、HEAD与运行清单一致、查询包版本已固定。

主要输出：

```text
stages/f3-independent-review/
├─ result.json
├─ result.md
├─ review-report.md
├─ review-checklist.json
├─ review-decision.json
├─ review-decision.md
├─ findings.json
├─ codeql-findings.json
└─ raw/<attempt>/
   ├─ codeql-java.sarif
   ├─ codeql-metadata.json
   ├─ codeql-version.log
   ├─ codeql-database-create.log
   └─ codeql-analyze.log
```

## 6. 执行F4分层验证

```powershell
# 只校验F4快照、测试清单、Oracle和模板基线
python E:\proptest\qualityflow\tools\qualityflow.py run-f4 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --validate-only

# 读取 inputs/ 或显式文件，形成G4结论
python E:\proptest\qualityflow\tools\qualityflow.py run-f4 `
  --run-dir E:\proptest\qualityflow\runs\ORDER-001\<run-id> `
  --repo-root E:\proptest\prop_new
```

可选参数：

| 参数 | 说明 |
|---|---|
| `--environment-file` | 当前环境快照；默认读取`stages/f4-layered-verification/inputs/environment-snapshot.json` |
| `--account-matrix-file` | 两类账号矩阵（admin全权限、admin1无订单权限）；凭据只允许`env://`、`secret://`或`vault://` |
| `--layers-file` | L0-L5和案例结果；默认读取同目录`layers.json` |
| `--oracle-results-file` | Oracle结果；默认读取同目录`oracle-results.json` |
| `--defects-file` | 失败分类和缺陷关闭；默认读取同目录`defects.json` |
| `--manual-acceptance-file` | 业务、质量、实体打印和条件通过记录 |
| `--profile` | 临时指定F4配置档；默认使用运行快照 |
| `--preview` | 只写`preview/`，不可作为正式G4证据 |
| `--validate-only` | 只检查F4配置和测试目录，不评估外部结果 |

输入契约：

- 所有当前证据必须绑定当前`run_id`、`change_id`、`commit`和`environment_fingerprint`。
- 证据对象必须包含`type/source`、运行目录内文件`path`和`sha256`；不允许用目录、历史报告、外部绝对路径或占位字符串冒充当前证据。
- Oracle断言ID必须为`<ORACLE-ID>-A<序号>`，并覆盖Oracle定义的每一条`requiredAssertions`；缺少断言、断言失败或缺少UI/API/DB/文件/权限证据时不得通过。
- 环境必须显式`production=false`，数据库必须只读并带probe证据，测试数据必须有seed版本、隔离ID和清理方案；只需覆盖`admin`和`admin1`两类账号，且只保存外部凭据引用。
- 未关闭P0/P1、条件通过或受控风险已过期、缺少业务/质量签字、缺少实体打印验收或模板基线未审批时为`block`。

主要输出：

```text
stages/f4-layered-verification/
├─ result.json
├─ result.md
├─ verification-report.md
├─ preflight.json
├─ environment-snapshot.json
├─ account-matrix-summary.json
├─ layers.json
├─ oracle-results.json
├─ defects.json
├─ manual-acceptance.json
└─ raw/inputs.json
```

F4默认是“外部测试执行器产出标准输入、质量流程统一判定”的模式，不会自动执行`config/f4/order-test-manifest.json`里的命令；命令清单用于登记测试入口和追溯执行责任。真实订单F4必须等待G3、干净提交、当前环境和全部外部证据就绪后再运行。

## 7. 校验运行

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py validate-run `
  E:\proptest\qualityflow\runs\ORDER-001\<run-id>
```

检查内容：

- manifest、五阶段结果和配置快照存在。
- `run_id`、`change_id`、提交号和环境指纹一致。
- 配置快照哈希未变化。
- 所有门禁检查ID都存在。
- `passed/failed/unconfirmed`有证据。
- 证据路径相对运行目录存在。
- 汇总计数与检查状态一致。
- `pass`不能带未通过的必需检查。
- G3评审人不能与实现作者相同。
- G4通过必须有人工审批。

该工具校验结果是否自洽、证据是否可定位，不证明业务事实一定正确。

## 8. 生成索引

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py index
```

生成：

- `runs/index.json`
- `runs/index.md`
- `runs/<change-id>/index.json`
- `runs/<change-id>/index.md`
- `runs/<change-id>/<run-id>/index.json`
- `runs/<change-id>/<run-id>/index.md`

索引显示当前活动阶段、通过数和剩余检查数，可定位每个阶段的结果和证据。

## 9. 测试

```powershell
python -m unittest discover -s E:\proptest\qualityflow\tests -v
```

当前测试覆盖阶段3外部评审、阶段4 CodeQL/评审证据和F4分层验证适配器，不是订单产品测试。

## 10. 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 命令完成且校验或门禁通过 |
| 1 | 配置、运行、阶段3、阶段4或F4/G4门禁失败 |
| 2 | 未处理异常或输入无法加载 |

阶段3/阶段4详细说明见`../11-阶段3PR自审实施说明.md`；F4详细说明见`../14-F4分层验证实施说明.md`。
