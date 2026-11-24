# 变更运行索引：`<change-id>`

> 变更标题：`<title>`  
> 模块：`<module>`  
> 需求基线：`<requirements-baseline>`  
> 风险等级：`<risk-level>`

## 1. 当前有效运行

| 项目 | 内容 |
|---|---|
| 运行号 | `<run-id>` |
| 提交号 | `<commit>` |
| 工作树 | `<clean-or-dirty>` |
| 环境指纹 | `<fingerprint>` |
| 最后更新 | `<timestamp>` |
| 当前阶段 | `<flow-id>` |
| 当前门禁 | `<gate-id>` |
| 门禁结论 | `<outcome>` |

## 2. 五流程结果

| 流程 | 门禁 | 结论 | 检查摘要 | 人工摘要 | 机器结果 | 原始证据 | 未关闭项 |
|---|---|---|---|---|---|---|---|
| F0 需求与风险 | G0 | pending |  | `stages/f0-requirements-risk/result.md` | `stages/f0-requirements-risk/result.json` | `evidence/` |  |
| F1 方案与计划 | G1 | pending |  | `stages/f1-plan-contract/result.md` | `stages/f1-plan-contract/result.json` | `evidence/` |  |
| F2 实现与自检 | G2 | pending |  | `stages/f2-implementation-selfcheck/result.md` | `stages/f2-implementation-selfcheck/result.json` | `evidence/` |  |
| F3 独立评审 | G3 | pending |  | `stages/f3-independent-review/result.md` | `stages/f3-independent-review/result.json` | `evidence/` |  |
| F4 分层验证 | G4 | pending |  | `stages/f4-layered-verification/result.md` | `stages/f4-layered-verification/result.json` | `evidence/` |  |

## 3. 历史运行

| 运行号 | 提交 | 环境 | 结论 | 时间 | 说明 |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

## 4. 人工裁定与例外

| 编号 | 流程 | 事项 | 裁定 | 审批人 | 到期时间 | 证据 |
|---|---|---|---|---|---|---|
|  |  |  |  |  |  |  |

## 5. 查询入口

- 运行清单：`run-manifest.json`
- 五流程机器结果：`index.json`
- 原始证据：`evidence/`
- 配置快照：`config-snapshot/`
- 历史兼容资产：`source_refs`