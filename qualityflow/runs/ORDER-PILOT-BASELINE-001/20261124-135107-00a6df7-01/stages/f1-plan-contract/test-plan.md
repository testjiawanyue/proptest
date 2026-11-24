# 订单管理 F1 测试计划

> 变更号：`ORDER-PILOT-BASELINE-001`  
> 运行号：`20261124-135107-00a6df7-01`  
> 状态：`planned-not-executed`  
> 说明：本文件定义 F2/F4 如何执行和取证，不表示任何测试已经运行或通过

## 1. 测试目标

1. 证明订单、寄送、关系、文件和批量打印的当前实现符合 `spec11-24`。
2. 覆盖 F0 识别的 23 项风险，P0 必须完成 L0～L5。
3. 对 9 个业务 Oracle 产生 UI、API、DB、文件和权限中的多路独立证据。
4. 对权限允许、拒绝、直访和副作用进行一致验证。
5. 对重复提交、版本冲突、并发占用、失败注入和实体打印保留可复查证据。
6. 所有失败可归类为业务缺陷、实现缺陷、测试缺陷、环境问题、数据问题、需求歧义或工具故障。

## 2. 分层定义

| 层级 | 目的 | 主要活动 | 合格证据 |
|---|---|---|---|
| L0 | 静态与构建质量 | 后端编译、测试编译、前端 lint/typecheck/build、Secret、模板哈希、SQL 静态检查 | 命令、版本、退出码、原始日志、哈希 |
| L1 | 单组件规则 | Java 单测、Node Test、前端状态与规则测试 | JUnit XML/日志、Node TAP、断言摘要 |
| L2 | 服务与契约 | API 契约、错误码、鉴权、事务、Mapper、文件生成 | 请求响应、SQL 查询、文件元数据和内容 |
| L3 | 定向回归 | 订单/寄送/批量打印和历史缺陷回归 | 回归清单、通过/失败记录、缺陷关联 |
| L4 | 业务链路 | UI+API+DB+文件四路核对 | Playwright Trace、截图、响应、DB 快照、文件 SHA256 |
| L5 | 高风险专项 | 权限矩阵、并发、幂等、失败注入、模板金样、实体打印 | 专项矩阵、并发记录、恢复证据、签字 |

## 3. 风险到层级映射

| 风险 | 等级 | 最低层级 | 重点验证 |
|---|---|---|---|
| `RISK-SPEC-001` | P0 | L0、L1 | 当前 Spec 快照与配置路径、哈希一致 |
| `RISK-SPEC-002` | P0 | L0 | 不把历史 Validation 当当前证据 |
| `RISK-ORD-010` | P0 | L0～L5 | 数量、有效交付、剩余可发、累计出货在 UI/API/DB 一致 |
| `RISK-ORD-011` | P0 | L0～L5 | 关系解除后历史保留、无重复归属、数量正确 |
| `RISK-ORD-012` | P1 | L0～L4 | 三方资料快照不受主档变化影响 |
| `RISK-ORD-013` | P1 | L0～L4 | 订单编号年度、前缀、连续性和唯一性 |
| `RISK-ORD-014` | P0 | L0～L5 | 取消后禁止寄出、占用释放、历史关系保留 |
| `RISK-ORD-015` | P1 | L0～L4 | 保障确认书状态、版本冲突、取消后修改 |
| `RISK-ORD-016` | P0 | L0～L5 | 菜单、路由、按钮、接口、直访、副作用一致 |
| `RISK-SHP-010` | P0 | L0～L5 | 并发占用、唯一约束、服务端拒绝 |
| `RISK-SHP-011` | P0 | L0～L5 | 确认寄出的事务完整性和状态一致性 |
| `RISK-SHP-012` | P0 | L0～L5 | 同请求幂等、超时重试、不同正文冲突 |
| `RISK-SHP-013` | P0 | L0～L5 | 模板版本、字段、页数、方向、文件名、哈希 |
| `RISK-SHP-014` | P0 | L0～L5 | 渲染失败无假成功、无部分文件版本 |
| `RISK-SHP-015` | P1 | L0～L4 | 邮件草稿保存后生成、正文版本正确 |
| `RISK-SHP-016` | P0 | L0～L5 | 准备删除隔离；正式寄出后冻结 |
| `RISK-SHP-017` | P0 | L0～L5 | 分批寄送文件、关系、数量和删除互不影响 |
| `RISK-BAT-010` | P1 | L0～L4 | 勾选、汇总、张数、空值和 99 上限 |
| `RISK-BAT-011` | P0 | L0～L5 | 混合承运商拒绝、批量文件与回写一致 |
| `RISK-X-020` | P0 | L0～L5 | `Asia/Tokyo`、事件时刻、基准月和截止日边界 |
| `RISK-X-021` | P0 | L0～L5 | 账号、只读数据库、数据隔离和清理可用 |
| `RISK-X-022` | P0 | L0～L5 | 实体打印页数、完整、清晰、签核 |
| `RISK-X-023` | P2 | L0、L1、L4-lite | 输入宽度、全半角、历史邮编兼容 |

## 4. L0 构建与静态检查

### 4.1 后端

建议命令（F2 执行，当前未执行）：

```powershell
Set-Location E:\proptest\prop_new
mvn -pl ruoyi-prop,ruoyi-admin -am test
```

检查：

- Java 17 编译通过。
- 相关测试类和测试依赖可加载。
- MyBatis XML 可解析，无重复 statement、参数错位或全表误更新。
- Mapper 中版本条件、锁、状态条件和唯一约束路径存在。
- 不读取或输出数据库密码、Token 和 Cookie。
- 记录 Maven、JDK、操作系统和命令输出。

### 4.2 前端

建议命令（F2 执行，当前未执行）：

```powershell
Set-Location E:\proptest\prop_new\ruoyi-ui
npm run lint
npm run typecheck
npm run build:test
npm run test
```

检查：

- Lint 和类型检查无新增错误。
- 生产/测试构建成功。
- 页面路由、组件路径、API 路径与菜单 SQL 一致。
- 前端不把按钮隐藏当作权限保证。
- 下载和错误提示能区分 HTTP 错误、业务 `code` 和文件失败。

### 4.3 模板与 Secret

- 对最新及历史模板执行 SHA256，并保存 manifest 版本。
- 检查 CRLF/LF、文件可打开、模板路径存在于配置和资源。
- 扫描工作树和证据目录中的密码、Bearer Token、Cookie、私钥和客户敏感数据。
- Secret 命中只记录脱敏摘要和位置，不在证据中复制原文。

### 4.4 SQL 静态检查

- 当前 SQL 资产只读比对，不执行。
- 检查危险语句、无条件 UPDATE/DELETE、菜单覆盖、配置键覆盖和 DDL 隐式提交。
- 迁移变更必须另有 preflight、备份、后置校验和补偿方案。

## 5. L1 单元与规则测试

### 5.1 后端重点测试

| 测试类 | 目的 |
|---|---|
| `PropOrderMapperContractTest` | 请求仲裁、快照、版本更新、编号序列、筛选和 SQL 资源加载 |
| `PropShipmentServiceTest` | 寄送状态、保存、产品、确认、幂等、邮件、模板和基线规则 |
| `PropShipmentQualificationMapperTest` | 资格字段 TinyInt/Integer/Null 映射 |
| `PropShipmentSpringAssemblyTest` | Jackson、Service、MyBatis 装配和请求身份拒绝 |
| `PropShipmentDocumentControllerTest` | 权限注解、二进制失败前响应、Mapper 注入和 no-store |

### 5.2 前端重点测试

| 测试文件 | 目的 |
|---|---|
| `prop-order-command-state.test.mjs` | 订单命令状态、保存、版本和错误处理 |
| `prop-order-framework.test.mjs` | 订单页面框架、路由、表单和交互 |
| `prop-shipment.test.mjs` | 寄送抽屉、产品、物流、确认和状态 |
| `prop-shipment-documents.test.mjs` | 单个文件、类型、份数、下载和失败 |
| `batch-identity-http.test.mjs` | 批量请求身份和 HTTP 映射 |

### 5.3 回归集合

- `prop-postal-code.test.mjs`
- `navigation-routes.test.mjs`
- `business-time.test.mjs`
- `input-width.test.mjs`
- 与订单、寄送、菜单、时区、历史和模板相关的历史缺陷用例。

## 6. L2 接口与契约测试

每个接口至少覆盖：

1. 正常请求。
2. 未登录。
3. 无权限。
4. 资源不存在。
5. 版本冲突。
6. 非法字段或边界值。
7. 重复请求。
8. 失败后的 DB/文件副作用。

### 6.1 必须覆盖的 API 组

- 订单：12 个路由操作。
- 关系：2 个路由操作。
- 寄送：10 个路由操作。
- 单个文件：4 个路由操作。
- 批量打印：5 个路由操作。

### 6.2 关键边界

- 订单数量为 0、1、2、99、100、101 台。
- 份数为 0、1、2、99、100。
- PDF 份数为 0、1、2。
- 箱数为空、0、负数、小数、正整数。
- 跟踪号为空、单个、重复、数量不匹配。
- 邮编为 7 位数字、`123-4567`、全半角、空格、错误位数。
- 制造番号为 64 和 65 字符。
- 日期跨日、跨月、20 日截止和 `Asia/Tokyo` 边界。
- 承运商为 Yamato、Sagawa、Fukuyama 和未知值。
- 文件类型为合法三种和未知类型。

## 7. L3 定向回归

必须回归：

- 订单列表筛选、排序和分页。
- 订单详情与操作履历。
- 新建、编辑、取消和保障确认书。
- 地址、联系人快照。
- 产品关系解除和历史保留。
- 寄送创建、保存、产品增删、删除和确认。
- 单个面单、納品書、保障确认书和邮件文件。
- 批量准备、批量面单、结果查询和下载。
- 日本日期、输入宽度和邮编历史兼容。
- 菜单、路由和权限变更。

## 8. L4 业务链路与 Oracle

| Oracle | 最低证据 | 执行场景 |
|---|---|---|
| `ORD-STATE-01` | UI + API + DB + 文件/邮件 | 准备寄送、确认寄出、重复确认、订单详情和操作履历 |
| `ORD-DATA-01` | UI + API + DB | 订单数量 2，加入 1/2/超限产品，核对关系和剩余数量 |
| `ORD-FILE-01` | UI + API + DB + 文件内容 | 邮件、面单、納品書、保障确认书生成与重复生成 |
| `ORD-AUTH-01` | UI + API + DB/文件副作用 | 管理员、批量打印、无权限、未登录、直访 |
| `ORD-CARRIER-01` | UI + API + DB + 文件 | 保存前后切换承运商，检查 prepare/create |
| `ORD-LIMIT-01` | UI + API + DB | 99、100、101 台边界和提示/拒绝一致性 |
| `ORD-DIRECT-ACCESS-01` | UI + API | 页面 URL、接口、文件下载直访 |
| `ORD-FILE-FAIL-01` | UI + API + DB + 文件 | 模板错误、渲染异常、空文件、超时和重试 |
| `ORD-IDEMPOTENCY-01` | API + DB + 文件 | 并发相同/不同 requestId，保存、删除、确认寄出 |

Oracle 的最小结构见 `evidence/f1/oracle-mapping.json`。

## 9. L5 专项测试

### 9.1 权限矩阵

- 7 类身份：order-admin、order-page-only、shipment-operator、batch-print-only、order-and-batch、no-permission、unauthenticated。
- 6 类观察：菜单、路由、按钮、API、直访、副作用。
- 对每个写接口同时检查数据库和文件副作用。

### 9.2 并发与幂等

- 两个请求同时占用同一产品。
- 两个寄送准备同时选择同一产品。
- 同一订单并发创建寄送。
- 相同 `requestId` 同时发送两次。
- 相同 `requestId` 不同正文。
- 保存/删除/确认过程中版本被其他请求更新。
- 客户端超时后重试。
- 批量打印部分成功、部分失败、全部失败。

### 9.3 失败注入

- 文件模板缺失或损坏。
- PDF/XLSX 渲染异常。
- 输出流中途失败。
- 邮件正文或地址字段异常。
- 数据库唯一键冲突。
- 事务执行中途异常。
- Redis/会话/认证服务不可用。
- 浏览器下载中断。

### 9.4 文件金样与实体打印

自动检查：

- 文件名、扩展名、MIME、大小、页数、字段、表格行数、版式、方向和 SHA256。
- 同一输入重复生成的确定性；时间戳等允许变化字段需单独说明。
- 版本单调递增，历史版本可追踪且不被覆盖。

人工检查：

- 指定验收人和设备。
- 打印投入、页数、完整性、清晰度、无截断、无错页。
- 盖章、签核和业务格式。
- 记录时间、文档版本、文件 SHA256、照片和签字。

## 10. 测试数据与账号

- 账号和凭据只从外部安全存储或运行环境注入。
- 测试数据前缀为 `QF_ORD_<短运行号>_`。
- 每个数据对象记录所有者、用途、创建时间和关联测试。
- 数据库断言使用只读账号。
- 清理仅针对明确 ID 和前缀，失败时保留现场。
- 不使用真实客户敏感数据，不在日志输出 Token/Cookie/密码。

详细规则见 `data-plan.md`。

## 11. 证据输出

F2 建议输出：

```text
stages/f2-implementation-selfcheck/raw/
  backend-test.log
  frontend-lint.log
  frontend-typecheck.log
  frontend-build.log
  frontend-test.log
  template-hashes.json
  secret-scan.json
```

F4 建议输出：

```text
stages/f4-layered-verification/raw/
  l0/
  l1/
  l2/
  l3/
  l4/
  l5/
evidence/ui/
evidence/api/
evidence/db/
evidence/files/
evidence/security/
evidence/manual/
```

每个证据必须带：

- `run_id`、`change_id`、`commit`、`environment_fingerprint`。
- 执行时间、执行人、命令或工具版本。
- 原始输出或文件 SHA256。
- 所属风险、Oracle、检查 ID。
- 是否脱敏及脱敏规则。

## 12. 通过条件

- L0 所有必需构建和静态检查通过，或有明确非本次引入的基线差异。
- P0 风险完成 L0～L5，且拥有至少两类独立业务事实证据。
- P0 权限、文件、并发和数据库一致性不得仅凭 UI 截图通过。
- 9 个 Oracle 均有 `passed`、`failed`、`blocked` 或 `unconfirmed` 明确状态。
- 实体打印有指定验收人和签字记录。
- 任何 `failed`、`error`、`not_run`、`unconfirmed` 均不得写成通过。
- G4 最终结论由人工审批，不由自动脚本代替。

## 13. 执行前置与阻塞

| 编号 | 前置 | 不满足时的处理 |
|---|---|---|
| `D-ORD-003` | 账号矩阵和角色 | 权限 F4 不得判 pass；登记阻塞 |
| `D-ORD-004` | 只读数据库账号 | 数据一致性 Oracle 不得判 pass |
| `D-ORD-005` | 数据种子、隔离和清理 | 不执行写链路测试或使用受控夹具 |
| `D-ORD-006` | 模板 CRLF/manifest 哈希 | 文件版本类结论不得判 pass |
| `D-ORD-007` | 实体打印验收安排 | 只能报告“自动文件生成”，不能报告“实体打印通过” |
| `D-ORD-008` | 当前环境重采 | F4 不得开始正式判定 |
| `D-ORD-009` | 批量打印权限语义 | 权限矩阵结论暂缓或登记业务偏差 |
| `D-ORD-010` | Controller 路径配置缺口 | 影响分析和增量回归不得声明覆盖完整 |

## 14. 当前状态

- 测试计划已定义。
- 所有测试均为 `not_run`。
- 本阶段没有执行 Maven、npm、HTTP、DB、浏览器、文件或打印测试。
