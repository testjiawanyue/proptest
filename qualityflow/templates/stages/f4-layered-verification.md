# F4 分层验证结果

> 变更号：`<change-id>`  
> 运行号：`<run-id>`  
> 模块：`<module>`  
> 门禁：G4  
> 结论：`pending / pass / conditional_pass / block / waive / not_run / error`
> 机器模板：`config/f4/order-test-manifest.json`、`templates/f4/*.json`
> 执行入口：`python tools/qualityflow.py run-f4 --run-dir <run-dir>`

## 1. 验证环境

| 字段 | 内容 |
|---|---|
| 运行号 |  |
| 变更号 |  |
| 环境名称 |  |
| 环境指纹 |  |
| 提交号 |  |
| 工作树状态 |  |
| 构建号或制品摘要 |  |
| 测试数据版本 |  |
| 账号矩阵版本 |  |
| 开始/结束时间 |  |

约束：环境快照必须标记 `current=true`、`production=false`，且采集时间在配置有效期内。运行号、变更号、提交号和环境指纹必须与 `run-manifest.json` 一致。

## 2. 分层验证矩阵

| 层级 | 是否适用 | 执行内容 | 结果 | 证据 | 责任人 | 未执行原因 |
|---|---|---|---|---|---|---|
| L0 工程与静态 |  |  |  |  |  |  |
| L1 单元与组件 |  |  |  |  |  |  |
| L2 契约与集成 |  |  |  |  |  |  |
| L3 变更影响与回归 |  |  |  |  |  |  |
| L4 业务与系统 |  |  |  |  |  |  |
| L5 非功能与韧性 |  |  |  |  |  |  |

## 3. 业务事实证据

| 业务对象 | UI | API | 数据库 | 文件 | 权限 | 综合结果 |
|---|---|---|---|---|---|---|
|  |  |  |  |  |  |  |

每个证据单元必须记录当前运行目录内的路径、类型和 SHA256。风险等级不适用的证据源写 `skipped/applicable=false` 并说明原因，不得用空值代替。

## 4. 业务 Oracle

| Oracle 编号 | 业务事实 | 必需断言 ID | 断言结果 | 证据源 | 综合结果 | 责任人 |
|---|---|---|---|---|---|---|
| ORD-STATE-01 |  | `ORD-STATE-01-A1...An` |  | UI/API/DB |  |  |
| ORD-DATA-01 |  | `ORD-DATA-01-A1...An` |  | UI/API/DB |  |  |
| ORD-FILE-01 |  | `ORD-FILE-01-A1...An` |  | UI/API/DB/文件 |  |  |
| ORD-AUTH-01 |  | `ORD-AUTH-01-A1...An` |  | UI/API/权限 |  |  |

必需断言必须按定义中的 ID 全部出现。通过断言必须有当前运行的 `evidence_ref`；缺少断言、证据源或当前证据时，Oracle 只能为 `unconfirmed`。

## 5. 权限矩阵

| 角色 | 菜单 | 路由 | 按钮 | 直接 URL | 接口 | 数据/文件副作用 | 结果 |
|---|---|---|---|---|---|---|---|
|  |  |  |  |  |  |  |  |

账号基线：`order-admin`（`admin`，订单管理全部权限）和 `no-permission`（`admin1`，无订单管理权限）。未登录场景使用无凭据请求，不新增账号。`admin1` 同时用于直接 URL/API 越权检查；批量打印跨功能权限语义按 D-ORD-009 延期，不得由当前结果推导为通过。

## 6. 文件与验证范围

| 文件或动作 | 自动检查 | 结果 | 证据 |
|---|---|---|---|
| 纳品书 |  |  |  |
| 保障确认书 |  |  |  |
| 面单 |  |  |  |
| 实体打印（延期至真实场景） |  | `deferred-not-verified` |  |

延期项必须逐条登记 `id / status / validate_in`；延期不是通过。人工签字环节已移除，G4 结论只由测试证据决定。

## 7. 缺陷与裁定

| 编号 | 现象 | 需求依据 | 代码/数据证据 | 裁定 | 严重级别 | 责任人 | 状态 |
|---|---|---|---|---|---|---|---|
|  |  |  |  | 真实缺陷/需求偏差/环境问题/待定/不修改 |  |  |  |

## 8. 残余风险

| 编号 | 风险 | 补偿控制 | 责任人 | 到期时间 | 是否允许条件通过 |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

## 9. G4 结论

| 字段 | 内容 |
|---|---|
| 结论 |  |
| 理由 |  |
| 条件/例外编号 |  |
| 到期时间 |  |
| 是否允许进入后续发布准备 |  |

## 10. 产物清单

- [ ] `preflight.json`
- [ ] `environment-snapshot.json`
- [ ] `account-matrix-summary.json`
- [ ] `verification-report.md`
- [ ] `layers.json`
- [ ] `oracle-results.json`
- [ ] `defects.json`
- [ ] `manual-acceptance.json`（验证范围与延期项登记）
- [ ] `inputs/`
- [ ] `raw/inputs.json`
- [ ] `result.json`
- [ ] `result.md`

## 11. 执行边界

- `run-f4 --validate-only` 只检查配置和输入结构，不执行订单测试，不构成 G4 证据。
- `run-f4 --preview` 只写入 `stages/f4-layered-verification/preview/`，不得替代正式 `result.json`。
- 正式 `run-f4` 必须先通过 G3，并确认当前仓库 HEAD、工作树和环境指纹与运行清单一致。
- 历史 V5 报告、旧 G2/G3 结果和模板占位文件只能作为参考，不能冒充当前运行证据。
