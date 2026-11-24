# qualityflow 工具说明

`qualityflow.py` 是前五流程的统一入口，负责：

- 校验配置、Schema、模板和阶段3配置档。
- 创建 F0～F4 运行目录和配置快照。
- 执行阶段3 PR提交前自审及结果归一化。
- 校验运行清单、阶段结果、证据路径和门禁语义。
- 生成运行级、变更级和全局索引。

它不负责：

- 修改 `prop_new` 业务代码。
- 在阶段3执行订单单元测试、API、数据库、UI或业务Oracle。
- 自动批准 G0～G4。
- 用历史结果替代当前提交证据。

## 1. 配置校验

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py validate-config
```

校验内容：

- `pipeline.yaml` 是否按 F0～F4 声明。
- G0～G4 配置是否存在且唯一，检查ID是否重复。
- G2是否为v2，且声明`unit_tests: deferred_to_F4`。
- 订单模块是否声明Feature、路径、Oracle和阶段3配置入口。
- 阶段3配置档、Schema和模板是否可解析。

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
- `config-snapshot/`，包含`stage3-profile.yaml`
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
  --copilot-review-file '<copilot-review.json>' `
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
- Semgrep未安装时SEC-002记录`error`，不能判定通过。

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

## 5. 校验运行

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

## 6. 生成索引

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

## 7. 测试

```powershell
python -m unittest discover -s E:\proptest\qualityflow\tests -v
```

当前测试只覆盖阶段3质量适配器，不是订单产品测试。

## 8. 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 命令完成且校验或门禁通过 |
| 1 | 配置、运行或阶段3门禁失败 |
| 2 | 未处理异常或输入无法加载 |

阶段3详细说明见`../11-阶段3PR自审实施说明.md`。