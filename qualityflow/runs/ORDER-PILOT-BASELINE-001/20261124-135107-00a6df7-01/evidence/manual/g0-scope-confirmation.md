# G0 范围与执行确认记录

> 记录时间：2026-11-24  
> 记录人：贾婉月（质量负责人）  
> 确认来源：用户在本对话中明确回复“同意上述事项并确认执行”  
> 结论使用：G0 范围、需求事实源和运行模式的确认证据

## 1. 已确认事项

| 编号 | 事项 | 确认结果 |
|---|---|---|
| C-01 | 需求事实源 | 使用 `E:\proptest\spec\spec11-24`，`prop_new/docs/spec` 仅作副本/参考 |
| C-02 | F0 范围 | 覆盖 `FEAT-10-order`、`FEAT-11-shipment`、`FEAT-19-order-batch-print` |
| C-03 | 运行模式 | 当前 `prop_new` HEAD 的现状基线试点，工作树按实际状态标记为 `dirty` |
| C-04 | 配置调整 | 允许修改 `qualityflow/config/modules/order-management.yaml` 的 Spec/Validation 路径，不修改业务代码 |
| C-05 | 责任人 | 按 `systemquality/00-责任人与审批台账.md` 的角色映射执行；G0 审批人为张树旸 |
| C-06 | 阶段边界 | 本轮只执行 F0；G0 结果生成后暂停，不自动进入 F1 |

## 2. 执行边界

- 已确认不修改 `E:\proptest\prop_new` 的业务源码、接口、页面、事务、SQL 或构建配置。
- 已确认不执行浏览器、API、数据库、文件和实体打印实测。
- 已确认历史 Validation 和 `systemquality` 历史证据不能作为当前提交通过证据。
- 已确认 G0 通过只表示需求与风险准入基线成立，不表示订单功能已经验证通过。

## 3. 运行身份

| 项目 | 内容 |
|---|---|
| 变更号 | `ORDER-PILOT-BASELINE-001` |
| 运行号 | `20261124-135107-00a6df7-01` |
| 代码提交 | `00a6df7e9084fddbcfdc7b7362e7fdcfd625c093` |
| 工作树 | `dirty` |
| 环境参考 | `ENV-2026-11-23-01` |
| 需求基线 | `spec11-24` |
