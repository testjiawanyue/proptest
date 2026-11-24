# 订单管理试点 F1 方案与计划

> 变更号：`ORDER-PILOT-BASELINE-001`  
> 运行号：`20261124-135107-00a6df7-01`  
> 模块：`order-management`  
> 风险等级：`P0`  
> 阶段：F1 方案与计划  
> 当前状态：G1 已评审通过（2026-11-24）；F2 未启动  
> 重要边界：本文件只描述方案、契约、影响、测试、数据与回滚计划，不代表代码已修改、数据库已迁移或功能已验证通过

## 1. 阶段目标

F1 要为订单管理试点建立可执行、可评审、可追溯的设计基线，重点回答以下问题：

1. 需求与风险如何映射到前后端、SQL、模板、权限、测试和人工验收。
2. 质量验证能力如何完全位于 `qualityflow`，不侵入 `prop_new` 的业务请求链路。
3. 订单、寄送、关系、文件和批量打印的接口、错误码、版本与权限边界是否明确。
4. F2～F4 应按什么层级、账号、数据、环境和证据执行。
5. 发生代码、配置、模板、文件或数据库异常时如何回滚、降级、监控和恢复。
6. 哪些事项仍为 P0 阻塞，必须在 G1 评审中关闭或形成正式例外。

## 2. 范围与基线

### 2.1 本轮范围

- `FEAT-10-order`：订单列表、详情、新建、修改、取消、保障确认书、客户地址联系人、产品关系解除。
- `FEAT-11-shipment`：寄送准备、产品选择、保存、删除、确认寄出、文件记录、邮件与单个文件生成。
- `FEAT-19-order-batch-print`：批量准备、批量面单文件、结果查询、文件下载与权限边界。
- 横切能力：页面级授权、直接 URL、接口鉴权、幂等、版本冲突、日本日期、模板版本、文件哈希、并发和人工打印。

### 2.2 本轮明确不做

- 不修改 `E:\proptest\prop_new` 下任何 Java、Vue、SQL、模板、构建或运行配置。
- 不执行任何数据库写操作或迁移脚本。
- 不执行浏览器、接口、数据库、文件或实体打印实测。
- 不构建、不重启、不发布订单业务服务。
- 不把历史 `systemquality`、历史 validation、demo 或已有 JUnit 结果当作当前提交的通过证据。
- 不代替 G1 独立评审人、业务负责人或安全接口人作结论。

### 2.3 运行身份

| 项目 | 值 |
|---|---|
| 业务需求基线 | `E:\proptest\spec\spec11-24` |
| 代码基线 | `00a6df7e9084fddbcfdc7b7362e7fdcfd625c093` |
| 工作树 | `dirty`，差异哈希 `4d7b4e69d564273fab88eba56e2160c1d603eb16` |
| 环境参考 | `22b04e2e67dbabd47ef7e121f033d15f3ba16315ddb9d185fa86cd49b18115ce` |
| 环境使用边界 | 仅 F0/F1 参考；F4 前必须重新采集当前提交和当前环境指纹 |
| F0 结论 | G0 已由张树旸于 `2026-11-24T14:17:53+08:00` 批准为 `pass` |

## 3. 现状事实盘点

### 3.1 后端入口存在配置覆盖缺口

实际订单和寄送 Controller 位于：

- `ruoyi-admin/src/main/java/com/ruoyi/web/controller/prop/PropOrderController.java`
- `ruoyi-admin/src/main/java/com/ruoyi/web/controller/prop/PropOrderRelationController.java`
- `ruoyi-admin/src/main/java/com/ruoyi/web/controller/prop/PropShipmentController.java`
- `ruoyi-admin/src/main/java/com/ruoyi/web/controller/prop/PropShipmentDocumentController.java`

当前 `qualityflow/config/modules/order-management.yaml` 的 `path_rules.backend` 只覆盖：

- `ruoyi-prop/.../order/**`
- `ruoyi-prop/.../shipment/**`

因此，静态影响扫描会漏掉四个真实 Controller。处理建议：

- 由 `qualityflow` 配置变更单独修复，增加 `ruoyi-admin/src/main/java/com/ruoyi/web/controller/prop/**` 或精确到四个 Controller。
- 该修复属于质量基础设施配置，不属于订单业务代码。
- 不得在本运行中直接改写配置快照；应新建质量配置变更或在 G1 评审中登记为后续动作。

### 3.2 三层业务实现

| 层 | 主要位置 | 影响 |
|---|---|---|
| 接口层 | `ruoyi-admin/.../controller/prop` | 路由、鉴权、响应码、日志注解、二进制下载 |
| 业务层 | `ruoyi-prop/.../order`、`ruoyi-prop/.../shipment` | 状态机、幂等、事务、版本、文件生成和业务校验 |
| 数据层 | `ruoyi-prop/src/main/resources/mapper/prop/**` | SQL 条件、锁、版本更新、关系与占用查询 |

### 3.3 前端资产

| 类型 | 文件 |
|---|---|
| 订单页面 | `ruoyi-ui/src/views/prop/order/index.vue`、`detail.vue`、`form.vue` |
| 批量打印页面 | `ruoyi-ui/src/views/prop/order/batchPrint.vue` |
| 寄送页面 | `ruoyi-ui/src/views/prop/shipment/ShipmentDrawer.vue`、`ShipmentDocumentModal.vue` |
| API 封装 | `ruoyi-ui/src/api/prop/order.js`、`shipment.js`、`shipmentDocuments.js` |
| 前端状态/规则 | `orderCommandState.mjs`、`orderFormRules.mjs`、`shipmentDocumentState.mjs`、`shipmentDraft.mjs` |

菜单配置事实：

- 订单父菜单路径为 `orders`，列表组件为 `prop/order/index`。
- 批量打印子菜单路径为 `batch-print`，组件为 `prop/order/batchPrint`，路由名为 `PropOrderBatchPrint`。
- 订单操作权限仅使用 `prop:order:page`。
- 批量打印页面权限使用 `prop:orderBatchPrint:page`。

### 3.4 模板与文件资产

| 文件类型 | 当前版本与路径 |
|---|---|
| 納品書 | `prop/order-documents/delivery-note/v1`、`v2`、`v3` |
| 保障确认书 | `prop/order-documents/guarantee/v1`、`v2` |
| ヤマト面单 | `prop/order-documents/waybill/yamato/v1`、`v2`；模板 `prop/waybill-templates/yamato/v2/template.xlsx` |
| 佐川面单 | `prop/order-documents/waybill/sagawa/v1`、`v2`；模板 `prop/waybill-templates/sagawa/v2/template.xlsx` |
| 福山通运面单 | `prop/order-documents/waybill/fukuyama/v1`；模板 `prop/waybill-templates/fukuyama/v1/template.xlsx` |

已对 49 个关键源码、SQL、测试和模板文件生成只读清单与 SHA256，见：

- `evidence/f1/source-inventory.json`

模板 CRLF、manifest 哈希和稳定基线仍由 `D-ORD-006` 跟踪；场景生成成功不能代替实体打印验收。

### 3.5 数据库对象

核心表：

`prop_order`、`prop_order_line`、`prop_order_operation`、`prop_order_create_request`、`prop_order_customer_create_request`、`prop_fulfillment_sequence`、`prop_customer_address`、`prop_customer_contact`、`prop_product_order_relation`、`prop_product_first_shipment_fact`、`prop_product_binding`、`prop_product`、`prop_shipment`、`prop_shipment_product`、`prop_shipment_reservation`、`prop_shipment_file`、`prop_base_data`、`sys_config`、`sys_dict_type`、`sys_dict_data`。

现有 `c03_*.sql` 是历史增量迁移资产，不是本运行的待执行脚本。尤其是 `c03_order_wp1.sql`、`c03_shipment_wp2.sql`、`c03_shipment_documents_wp4.sql` 具有一次性、不可重跑或 DDL 隐式提交特征，未经单独授权不得执行。

## 4. 解耦架构方案

### 4.1 核心原则

质量验证能力全部位于 `E:\proptest\qualityflow`，通过配置和外部适配器读取、调用、验证业务系统：

```text
需求/Spec
  -> qualityflow 模块配置
  -> F0～F4 门禁配置
  -> 通用适配器
  -> 外部构建、测试、HTTP、DB、文件、浏览器、人工证据
  -> result.json / result.md / evidence
```

业务代码不引入质量 SDK、注解、Hook、埋点或订单专用分支。

### 4.2 配置层

| 配置 | 职责 | 业务侵入 |
|---|---|---|
| `pipeline.yaml` | F0～F4 顺序、门禁和运行模式 | 无 |
| `config/gates/f*.yaml` | 阶段检查、严重度、所需产物 | 无 |
| `config/modules/order-management.yaml` | 模块路径、Feature、风险、层级、Oracle、账号矩阵、人工验收 | 无 |
| `config/profiles/*` | 本地、CI、影子运行模式 | 无 |
| 运行快照 | 固定某次运行所用配置 | 无 |

后续配置修复只允许在 `qualityflow` 内进行：

1. 增加 `ruoyi-admin` Controller 路径规则。
2. 增加模板文件和 manifest 的显式规则。
3. 增加订单 Oracle、账号角色和数据前缀的模块字段。
4. 为 G1 评审记录新增配置变更，不修改已冻结的本次快照。

### 4.3 适配器层

| 适配器 | 只读能力 | 不做什么 |
|---|---|---|
| `git` | 提交、分支、diff、未跟踪文件、文件哈希 | 不提交、不暂存、不切换分支 |
| `maven` | 执行构建和 JUnit、收集日志 | 不修改 POM 或源码 |
| `npm` | 执行 lint、typecheck、build、Node Test | 不自动修复业务代码 |
| `http` | 提交 API 请求、记录状态码和响应 | 不绕过鉴权、不写生产 |
| `db` | 执行只读查询和前后快照 | 不执行 DDL/DML |
| `files` | 读取文件、计算 SHA256、检查页数/字段/版本 | 不覆盖金样和历史模板 |
| `browser` | Playwright 页面、路由、按钮、下载和截图 | 修改产品代码仅在单独 F2 变更中授权 |
| `manual` | 结构化记录人工评审、打印和业务签字 | 不伪造签字或时间为自动结果 |

### 4.4 拦截层

拦截通过门禁结果实现，不通过业务运行时代码实现：

1. **阶段门禁拦截**：G0～G4 根据 `result.json` 检查必需项、证据和审批。
2. **CI/本地拦截**：外部脚本在构建或合并前读取 `qualityflow` 结果，失败即阻止进入下一阶段。
3. **发布前拦截**：G4 未签字、P0 Oracle 未通过或存在安全红线时禁止准出。
4. **运行期观测**：优先使用既有日志、访问日志、数据库和文件事实；不向业务代码新增埋点。
5. **降级**：质量引擎不可用时明确标记 `error`/`not_run`，不得回落为通过。

### 4.5 试点实施顺序

1. 完成 G1 独立评审并关闭阻断项。
2. 只修改 `qualityflow` 配置，补齐 Controller 路径、模板规则和 Oracle 关联。
3. 由外部适配器执行 F2 构建和自检。
4. F3 由独立评审人审查需求、代码、权限、事务、幂等和测试有效性。
5. 重新采集当前环境指纹，准备账号、只读数据库、数据和模板基线。
6. 按 `test-plan.md` 执行 F4。
7. 所有阶段结果通过 `result.json` 写入并在 `runs/index.json`、`runs/index.md` 中可查。

## 5. 影响分析摘要

| 影响面 | 当前判断 | 验证要求 | 详细证据 |
|---|---|---|---|
| 后端接口 | 33 个路由操作，4 个 Controller | L0～L5，权限和错误码单列 | `impact.json`、`contracts/api-contracts.md` |
| 后端业务 | 订单、关系、寄送、文档服务 | 单测、事务、并发、幂等 | `test-plan.md` |
| 前端 | 6 个主要页面/抽屉和 3 个 API 文件 | lint、typecheck、Node Test、Playwright | `test-plan.md` |
| SQL/数据库 | 20 个核心表，8 份 c03 SQL 资产 | 本轮不迁移；未来迁移需前后检查和补偿方案 | `data-plan.md`、`rollback.md` |
| 模板/文件 | 納品書、保障确认书、三种承运商面单 | 哈希、版本、字段、页数、金样、人工打印 | `impact.json`、`test-plan.md` |
| 权限 | `prop:order:page`、`prop:orderBatchPrint:page` | 菜单、路由、按钮、接口、直访、副作用 | `contracts/permission-matrix.json` |
| 测试资产 | 5 个后端测试类、5 个重点前端测试 + 其他回归 | 与风险编号和 Oracle 绑定 | `test-plan.md` |
| 跨模块 | 登录、权限、菜单、文件、数据库、邮件、打印 | 兼容性和依赖边界评审 | `impact.json` |

## 6. 接口契约方案

接口契约以实际 Controller 的现存行为为基线，不在 F1 修改：

- 订单接口统一要求 `prop:order:page`。
- 创建寄送要求 `prop:order:page`。
- 其他寄送和单个文件接口允许 `prop:order:page` 或 `prop:orderBatchPrint:page`。
- 批量打印接口只允许 `prop:orderBatchPrint:page`。
- 写操作使用 `requestId` 保证请求幂等。
- 订单和寄送的修改使用 `revision` 或 `orderRevision` 做乐观并发控制。
- 文件类型限制为 `waybill`、`deliveryNote`、`guarantee`。
- PDF 份数必须为 1；一般文件份数为 1～99。
- 单次产品范围最多 100 台；库存、占用、状态、承运商和跟踪号仍由业务层校验。

结构化说明见：

- `contracts/api-contracts.md`
- `contracts/error-codes.md`
- `contracts/permission-matrix.json`

### 6.1 权限语义待确认

现实现允许持有 `prop:orderBatchPrint:page` 的角色调用寄送查看、保存、产品增删、准备删除、确认寄出、邮件文件生成等写接口。该行为在代码层明确，但业务语义需要业务负责人和安全接口人确认：

- 批量打印角色是否应拥有寄送写权限。
- 若不应拥有，修复时应拆分只读/写权限；不得只靠前端隐藏按钮。
- 在确认前，F4 必须按“现实现行为”验证权限，并将业务偏差登记为待决策项。

## 7. 数据库与迁移方案摘要

### 7.1 本轮结论

- 本运行无数据库迁移。
- 不执行任何现有 `c03_*.sql`。
- 不修改表、列、索引、外键、菜单、字典或配置。

### 7.2 未来迁移规则

1. 明确目标库、MySQL 版本、字符集、引擎、账号最小权限和停写窗口。
2. 先执行只读 preflight，确认已有对象、冲突和依赖。
3. 完成结构、数据、菜单、角色关系和序列的最小统计基线。
4. 执行前完成可恢复备份，记录退出码、大小、SHA256 和完整结束标记。
5. DDL 采用一次性增量脚本，遇到已存在对象或部分状态立即停止。
6. 不承诺 MySQL DDL 可整体事务回滚；中断后逐项只读核验，由负责人审批精确恢复方案。
7. 迁移后只读核对 `information_schema`、`SHOW CREATE`、索引、外键、业务表计数、菜单和角色关系。
8. 补偿脚本应与正向脚本成对评审，但不得自动执行。

详见 `data-plan.md` 与 `rollback.md`。

## 8. 权限与页面影响方案

至少验证五类对象一致：

1. `sys_menu`：菜单可见性、父菜单、组件、路由名、权限键。
2. 前端路由：直接路径与页面组件是否可进入。
3. 按钮：`v-hasPermi` 或其他前端控制是否与权限一致。
4. 后端接口：`@PreAuthorize` 是否真正阻断直调。
5. 副作用：被拒绝请求不得新增、修改、删除数据库或文件记录。

订单页面级授权不替代按钮级细粒度权限。当前业务规则采用页面级授权，因此 F4 要重点验证：

- 无权限用户的菜单、路径和接口均被拒绝。
- 只有批量打印权限的角色不应因前端隐藏而被误判为安全。
- 前端禁用、隐藏或路由不存在均不能作为后端鉴权证据。

## 9. 测试与证据方案摘要

| 层级 | 目标 | 主要输出 |
|---|---|---|
| L0 | 后端构建、前端构建、lint、typecheck、Secret、模板哈希、SQL 静态检查 | 原始日志、版本、退出码、文件哈希 |
| L1 | 订单状态、版本、幂等、数量、权限、模板选择等单元测试 | JUnit、Node Test、断言日志 |
| L2 | API 契约、错误码、事务、数据库读写、文件生成 | HTTP 请求响应、只读 SQL、文件记录 |
| L3 | 订单/寄送/批量打印定向回归和历史缺陷回归 | 回归清单、失败分类 |
| L4 | UI、API、DB、文件四路业务事实 | Playwright Trace、截图、响应、查询、文件 |
| L5 | 权限矩阵、并发、重复提交、失败注入、模板金样、人工打印 | 并发结果、权限矩阵、金样比较、签字记录 |

P0 风险至少要求 L0～L5；P1 至少 L0～L4；P2 至少 L0、L1、L4-lite。具体用例、命令、风险和 Oracle 映射见 `test-plan.md`。

## 10. 数据、账号与环境方案摘要

- 测试数据使用 `QF_ORD_<短运行号>_` 命名空间和明确所有者。
- 测试账号至少覆盖订单管理员、页面权限角色、批量打印角色、寄送操作角色、无权限角色、直访角色；账号密码只从外部安全存储注入。
- 数据库使用只读账号执行断言，不保存凭据。
- 数据清理只针对本运行创建的精确 ID 和前缀，禁止全表删除、整库清空和跨运行误删。
- 模板准备独立基线清单，记录路径、版本、CRLF、SHA256 和可复现性。
- 实体打印必须有设备、操作者、时间、页数、照片和签字。
- F4 前必须重新采集当前提交、服务端口、MySQL、Redis、JDK、Node、浏览器、时区和工具版本。

未关闭前置：`D-ORD-003` 至 `D-ORD-008`。这些事项不阻止 F1 生成可评审方案，但在 F4 执行前必须关闭或走正式例外。

## 11. 回滚、降级与观测方案摘要

### 11.1 本运行

本运行只新增 `qualityflow` 文档和证据，没有业务变更。回滚方式是撤销本运行新增的 F1 文档和索引更新，不影响 `prop_new`。

### 11.2 后续业务变更

- 代码回滚：使用已批准版本或上一稳定构建，不从工作树临时拼装。
- 外部质量拦截降级：质量引擎故障时标记 `error`/`not_run`，不得自动放行。
- 模板回滚：使用配置和版本切换回上一稳定模板，保留失败版本和哈希。
- 数据回滚：优先前向修复；恢复备份前评估新增业务事实丢失风险。
- 文件回滚：不覆盖历史文件；新增版本并以数据库记录和哈希追踪。
- 监控：HTTP 5xx、401/403、409、4601～4603、重复 `requestId`、确认寄出失败、文件生成失败、版本冲突、关键表计数和日志异常。

详见 `rollback.md`。

## 12. 跨模块依赖与兼容性

| 依赖 | 风险 | 控制 |
|---|---|---|
| 登录和权限 | 401/403、菜单、路由、按钮和接口不一致 | 权限矩阵、直访、副作用检查 |
| `sys_menu`/`sys_config` | 菜单缺失、配置键覆盖、模板路径错误 | 只读 SQL、配置键比对、版本回退 |
| 数据库约束 | 唯一键、外键、索引缺失导致重复或部分写入 | 迁移前后结构核对、并发测试 |
| 模板引擎与文件库 | PDF/XLSX 打不开、字段错、页数错 | 文件解析、页数、字段、SHA256、金样 |
| 邮件与通知 | 使用旧草稿、收件人或正文错误 | 保存前版本、正文快照、文件记录 |
| 浏览器/下载 | 页面假成功、下载失败或文件名错误 | UI+API+文件三路断言 |
| 打印设备 | 自动文件成功但纸质版截断或错页 | 指定验收人、实体打印签字 |
| 时区和业务日期 | 浏览器与服务器日期偏移 | `Asia/Tokyo`、边界日期、UI/API/DB/日志对照 |
| 质量引擎与业务进程 | 质量工具故障影响业务 | 外部调用、只读优先、失败不伪装成功 |

## 13. F1 检查映射

| 检查 | 结论 | 证据 |
|---|---|---|
| `PLAN-001` | 影响覆盖前后端、SQL、模板、权限和测试 | `impact.json`、`evidence/f1/source-inventory.json` |
| `PLAN-002` | 接口、错误码和权限要求已形成基线契约 | `contracts/api-contracts.md`、`contracts/error-codes.md` |
| `PLAN-003` | 本轮无迁移；未来迁移前后检查和恢复规则明确 | `data-plan.md`、`rollback.md` |
| `PLAN-004` | 菜单、路由、按钮和接口权限影响已明确 | `contracts/permission-matrix.json` |
| `PLAN-005` | L0～L5、风险等级和 Oracle 已映射 | `test-plan.md`、`evidence/f1/oracle-mapping.json` |
| `PLAN-006` | 数据、账号、环境和清理方式明确，前置阻塞已登记 | `data-plan.md` |
| `PLAN-007` | 回滚、降级、监控和恢复方案明确 | `rollback.md` |
| `PLAN-008` | 跨模块依赖和兼容性风险已识别 | 本文件第 12 节、`impact.json` |
| `PLAN-009` | 待独立方案评审确认 | `evidence/manual/g1-review-checklist.md` |

## 14. G1 准入待办

在 G1 审批前必须完成：

1. 独立评审人核对本方案与 F0 需求、风险和 Oracle 的一致性。
2. 对 `prop:orderBatchPrint:page` 是否应具备寄送写权限作明确裁定。
3. 对 `path_rules.backend` 漏掉 `ruoyi-admin` Controller 明确修复责任人、时间和变更单。
4. 确认 `D-ORD-003` 至 `D-ORD-008` 的关闭计划可满足 F4，不将未准备项写成已通过。
5. 对“本轮无数据库迁移”形成明确确认。
6. 对 `PLAN-009` 记录评审意见、严重度、责任人、期限和关闭状态。

## 15. 结论

F1 已形成可评审的方案基线，覆盖前后端、SQL、模板、权限、测试、数据、环境和回滚，并明确了质量能力与业务代码的解耦方式。当前不宣布 G1 通过：

- 方案产物已生成。
- 独立评审尚未发生。
- 业务权限语义和 Controller 路径配置缺口仍需评审裁定。
- 订单业务功能仍为未验证状态。

## 16. G1 评审结论

- G1 结论：`pass`。
- 审批人：张树旸（业务负责人/安全接口人）。
- 审批依据：用户明确回复“可以评审通过”。
- `prop:orderBatchPrint:page` 允许调用寄送后续写接口和单个文件接口。
- 同意补充 `ruoyi-admin` 四个 Controller 的 `qualityflow` 路径规则。
- 默认 `500` 暂不统一为 `409`，保留现状并记录。
- 后续补充稳定业务错误子码和订单写/寄送写权限拆分。
- 本轮确认无数据库迁移。
- `D-ORD-003` 至 `D-ORD-008` 属于 F4 前置，不阻断 G1，但阻断 F4 准出。

G1 通过只表示方案与计划准入，不代表订单功能、权限、数据库、文件或实体打印已验证。当前不自动进入 F2。
