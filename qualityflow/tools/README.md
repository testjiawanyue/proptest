# qualityflow 工具说明

`qualityflow.py` 是前五流程的最小工具骨架，只负责：

- 校验配置、Schema 和模板。
- 创建 F0～F4 运行目录和配置快照。
- 校验运行清单、阶段结果、证据路径和门禁语义。
- 生成运行级、变更级和全局索引。

它不负责：

- 执行 Maven、npm、Playwright 或数据库查询。
- 修改 `prop_new` 业务代码。
- 自动判定真实业务缺陷。
- 自动批准 G0～G4。

## 1. 配置校验

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py validate-config
```

校验内容：

- `pipeline.yaml` 是否按 F0～F4 声明。
- G0～G4 配置是否存在且唯一。
- 检查 ID 是否重复。
- 订单模块 Feature 是否完整。
- Schema 和 JSON 模板是否可解析。
- 阶段 Markdown 模板是否非空。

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
- `config-snapshot/`
- 五个阶段的 `result.json` 和 `result.md`
- 空的 `evidence/` 分类目录
- 运行级和全局索引

默认所有检查为 `not_run`，不会伪造通过。

## 3. 校验运行

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py validate-run `
  E:\proptest\qualityflow\runs\ORDER-001\<run-id>
```

检查内容：

- manifest、五阶段结果和配置快照存在。
- `run_id`、`change_id`、提交号、环境指纹一致。
- 配置快照哈希未变化。
- 所有门禁检查 ID 都存在。
- `passed/failed/unconfirmed` 有证据。
- 证据路径存在。
- 汇总计数与检查状态一致。
- `pass` 不能带未通过的必需检查。
- `conditional_pass/waive` 有例外编号和期限。
- G3 评审人不能与实现作者相同。
- G4 pass 有审批人。

该工具只校验“结果是否自洽、证据是否可定位”，不等于业务事实一定正确。业务事实仍由 F4 Oracle 和人工 G4 确认。

## 4. 生成索引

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

索引会把“已执行但门禁仍待审批”的阶段识别为当前活动阶段，并显示检查进度；尚未执行、全部为 `not_run` 的后续阶段不会覆盖当前阶段。

## 5. 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 命令完成且校验通过 |
| 1 | 配置或运行校验失败 |
| 2 | 未处理异常 |

## 6. 后续适配器

下一步可在 `adapters/` 下增加：

- Git/Spec 适配器。
- 现有 G2 编排器包装器。
- Maven/npm 结果归一化。
- HTTP/MySQL 只读/浏览器/文件适配器。
- 人工评审和 G4 签字适配器。

适配器必须输出统一结果对象，不直接修改业务代码。