# F1 方案与计划验证结果

> 变更号：`ORDER-PILOT-BASELINE-001`  
> 运行号：`20261124-135107-00a6df7-01`  
> 模块：`order-management`  
> 风险等级：`P0`  
> 门禁：`G1`  
> 检查完成度：`9/9 passed`  
> G1 结论：`pass`  
> 审批人：张树旸（业务负责人/安全接口人）  
> 审批时间：2026-11-24  
> 当前边界：G1 已通过，不自动进入 F2

## 1. 方案摘要

| 字段 | 内容 |
|---|---|
| 变更目标 | 为订单管理 F0～F4 试点建立可执行、可评审、与业务代码解耦的 F1 设计基线 |
| 方案负责人 | 张树旸（开发负责人） |
| 需求基线 | `E:\proptest\spec\spec11-24` |
| 代码基线 | `00a6df7e9084fddbcfdc7b7362e7fdcfd625c093` |
| 工作树 | `dirty`；diff hash `4d7b4e69d564273fab88eba56e2160c1d603eb16` |
| 影响模块 | 订单、寄送、关系、文档、批量打印、权限、模板、数据库和测试 |
| 受影响接口 | 33 个路由操作 |
| 受影响数据表 | 20 个核心表；本轮无迁移 |
| 受影响模板 | 納品書、保障确认书、ヤマト/佐川/福山通运面单 |
| 受影响权限 | `prop:order:page`、`prop:orderBatchPrint:page` |
| 跨模块依赖 | 登录、菜单、MySQL、Redis、模板、文件、邮件、下载、打印和时区 |
| 解耦方式 | 质量能力位于 `qualityflow`，通过配置和外部适配器执行，不进入业务请求链路 |

## 2. 影响分析

| 影响面 | 变更类型 | 影响 | 必需验证层 | 责任人 |
|---|---|---|---|---|
| `ruoyi-admin` 四个 Controller | 后端接口 | 路由、鉴权、错误码、日志、下载 | L0～L5 | 张树旸 |
| 订单/寄送 Service | 后端业务 | 状态、幂等、事务、版本和文件 | L0～L5 | 张树旸 |
| 三个 Mapper XML | 数据访问 | 锁、版本条件、关系和占用 | L0～L5 | 张树旸 |
| 订单/寄送前端页面 | 前端 | 路由、按钮、提示、下载和状态 | L0、L1、L3～L5 | 张树旸 |
| `c03_*.sql` | SQL 资产 | 历史迁移；本运行只读 | L0、L2、L4、L5 | 张树旸、发布负责人 |
| 五种模板家族 | 模板/文件 | 版本、字段、页数、哈希、打印 | L0～L5 | 张树旸、贾婉月 |
| 权限和菜单 | 安全/配置 | 菜单、路由、按钮、API、直访、副作用 | L0～L5 | 张树旸 |
| 后端和前端测试 | 测试 | 规则、接口、回归、并发、文件 | L0～L5 | 贾婉月 |

## 3. 接口与数据契约

- 订单与关系：12 + 2 个路由操作，统一使用 `prop:order:page`。
- 寄送：创建寄送使用订单页面权限；其他寄送接口允许订单或批量打印页面权限。
- 单个文件：4 个路由操作，允许订单或批量打印页面权限。
- 批量打印：5 个路由操作，只允许 `prop:orderBatchPrint:page`。
- `requestId` 负责幂等，`revision` / `orderRevision` 负责乐观并发。
- 文件类型为 `waybill`、`deliveryNote`、`guarantee`；PDF 份数必须为 1。
- 错误码基线和 Controller `409/500` 差异已记录。
- 数据库断言只使用只读账号；本轮无迁移。

## 4. 测试与数据计划

| 风险/专项 | 验证层 | 测试或 Oracle | 数据/账号 | 自动化方式 | 人工替代 |
|---|---|---|---|---|---|
| 23 项 F0 风险 | 按等级 L0～L5 | Java、Node Test、API、DB、文件、权限、并发 | 6 类权限身份 + 未登录；只读 DB | Maven、npm、Playwright、HTTP、文件解析 | 仅实体打印和业务裁定 |
| `ORD-STATE-01` | L4/L5 | 确认寄出、重复确认、订单状态和关系 | 测试订单、寄送、产品、只读 DB | UI+API+DB | 无 |
| `ORD-DATA-01` | L4/L5 | 数量、剩余、关系和占用 | 2/100/101 台边界 | UI+API+DB | 无 |
| `ORD-FILE-01` | L4/L5 | 文件字段、页数、名称、版本、SHA256 | 模板基线、测试寄送 | 文件解析+哈希 | 实体打印 |
| `ORD-AUTH-01` | L4/L5 | 允许、拒绝、直访、副作用 | 7 类身份 | API+Playwright+DB/文件 | 无 |
| `ORD-CARRIER-01` | L4/L5 | 承运商切换与批量隔离 | 三种承运商 | UI+API+DB+文件 | 视觉必要时 |
| `ORD-LIMIT-01` | L4 | 99/100/101 台 | 边界产品集 | UI+API+DB | 无 |
| `ORD-DIRECT-ACCESS-01` | L4/L5 | 页面、接口、文件直访 | 无权限/直访账号 | Playwright+HTTP | 无 |
| `ORD-FILE-FAIL-01` | L5 | 模板/渲染/流式失败 | 故障注入夹具 | API+DB+文件+日志 | 无 |
| `ORD-IDEMPOTENCY-01` | L5 | 并发、重复提交、不同正文 | 独立并发夹具 | HTTP+DB+文件 | 无 |
| 实体打印 | L5 | 出纸、页数、清晰度、签核 | 指定设备和验收人 | 人工 | 必须人工 |

## 5. 迁移、回滚与观测

| 项目 | 内容 | 验证方式 | 责任人 |
|---|---|---|---|
| 数据库迁移 | 本轮无迁移；历史 SQL 不执行 | 只读检查结果和运行记录 | 张树旸、李旸 |
| 数据备份 | 本运行不涉及；未来迁移前完整备份和 SHA256 | 备份退出码、结束标记、哈希 | 发布负责人 |
| 回滚步骤 | R0～R5 分层；本运行仅撤销质量文档 | 评审和新运行记录 | 开发/发布负责人 |
| 灰度/降级 | 质量引擎故障标记 error/not_run，不自动放行 | 阶段结果和 CI 记录 | 贾婉月 |
| 监控指标 | 2xx/4xx/5xx、409、4601～4603、幂等、文件、DB 和打印 | 既有日志/指标、DB、文件 | 张树旸、李旸 |
| 恢复演练 | 构建、模板、DB 中断、文件失败、权限副作用 | 演练证据和签字 | 发布负责人 |

## 6. 检查结果

| 检查 ID | 结果 | 说明 | 证据路径 |
|---|---|---|---|
| `PLAN-001` | `passed` | 前后端、SQL、模板、权限和测试影响已盘点 | `impact.json`、`evidence/f1/source-inventory.json` |
| `PLAN-002` | `passed` | 33 个路由操作、错误码、版本、幂等和权限已登记 | `contracts/` |
| `PLAN-003` | `passed` | 本轮无迁移；未来迁移前后检查和恢复规则明确 | `data-plan.md`、`rollback.md` |
| `PLAN-004` | `passed` | 菜单、路由、按钮、API、直访和副作用影响明确 | `contracts/permission-matrix.json` |
| `PLAN-005` | `passed` | L0～L5、23 项风险、9 个 Oracle 已映射 | `test-plan.md`、`evidence/f1/oracle-mapping.json` |
| `PLAN-006` | `passed` | 账号、数据、环境、模板和清理计划明确，前置阻塞登记 | `data-plan.md` |
| `PLAN-007` | `passed` | 回滚、降级、监控和恢复方案明确 | `rollback.md` |
| `PLAN-008` | `passed` | 跨模块依赖和兼容性风险已识别 | `impact.json`、`plan.md` |
| `PLAN-009` | `passed` | 用户已明确同意 G1 评审通过并完成重点裁定 | `evidence/manual/g1-review-checklist.md`、`evidence/manual/g1-approval.md` |

## 7. G1 结论

| 字段 | 内容 |
|---|---|
| 结论 | `pass` |
| 理由 | 用户明确回复“可以评审通过”；9 项必需检查全部形成结论，方案与证据产物完整 |
| 审批人 | 张树旸（业务负责人/安全接口人） |
| 审批时间 | 2026-11-24 |
| 条件/例外编号 | 无 |
| 到期时间 | 不适用 |
| 下一阶段允许条件 | 可以进入 F2；本运行不自动启动 F2 |

## 8. G1 裁定与后续跟踪

| 编号 | 裁定 | 后续处理 |
|---|---|---|
| D-ORD-009 | 允许 `prop:orderBatchPrint:page` 调用寄送后续写接口和单个文件接口 | F4 仍验证允许、拒绝和副作用 |
| D-ORD-010 | 同意补充 `ruoyi-admin` 四个 Controller 的路径规则 | 作为 `qualityflow` 配置完善项跟踪 |
| G1-Q-003 | 默认 `500` 不统一为 `409` | 保留现状差异，F4 分接口验证 |
| G1-Q-004 | 本轮确认无数据库迁移 | 不执行任何 SQL |
| G1-Q-005 | 后续拆分订单写、寄送写等权限 | 记录为权限治理项 |
| G1-Q-006 | 记录稳定业务错误子码改进需求 | 不阻断 G1，后续完善 |
| D-ORD-003～008 | 六项测试资源准备 | 属于 F4 前置，不阻断 G1，但阻断 F4 准出 |

## 9. 产物清单

- [x] `plan.md`
- [x] `impact.json`
- [x] `test-plan.md`
- [x] `data-plan.md`
- [x] `rollback.md`
- [x] `contracts/api-contracts.md`
- [x] `contracts/error-codes.md`
- [x] `contracts/permission-matrix.json`
- [x] `evidence/f1/source-inventory.json`
- [x] `evidence/f1/oracle-mapping.json`
- [x] `evidence/manual/g1-review-checklist.md`
- [x] `evidence/manual/g1-approval.md`
- [x] `result.json`
- [x] `result.md`

## 10. 边界声明

G1 通过表示方案与计划准入成立，不表示订单管理功能通过。所有构建、API、数据库、浏览器、文件、权限、并发和实体打印测试仍为 `not_run`。本轮不自动进入 F2。
