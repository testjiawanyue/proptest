# 订单管理接口契约基线

> 变更号：`ORDER-PILOT-BASELINE-001`  
> 来源：当前提交 `00a6df7` 的四个 Controller 和前端 API 封装  
> 性质：现状契约与 F1 验证基线，不代表已通过接口实测  
> 约束：本轮不修改任何接口

## 1. 通用协议

### 1.1 响应包络

JSON 接口沿用若依统一结构：

- `AjaxResult`：`code`、`msg`、`data`。
- `TableDataInfo`：`code`、`msg`、`total`、`rows`。
- 成功通常为 `code=200`。
- 业务失败通过 `code` 与 `msg` 返回。
- 未认证通常为 401；无权限通常为 403 或框架统一权限拒绝响应。
- 客户端不能只依据 HTTP 200 判定成功，必须检查 `code`。

### 1.2 幂等与并发

| 字段 | 适用写操作 | 规则 |
|---|---|---|
| `requestId` | 订单创建/修改、寄送创建/保存、文件生成、批量文件生成 | 同一身份重复提交时应返回同一业务结果；相同 `requestId` 但内容不同应拒绝为 `4601` |
| `revision` | 订单修改、取消、保障确认书、寄送保存/删除/确认、产品删除 | 必须匹配当前记录版本；冲突返回 409 |
| `orderRevision` | 创建寄送 | 必须匹配订单当前版本；冲突返回 409 |

### 1.3 文件响应

二进制下载接口：

- 成功返回文件字节流，主要包络字段不适用。
- PDF：`Content-Type: application/pdf`。
- Excel：`Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`。
- `Cache-Control: no-store`。
- `Content-Disposition` 必须包含正确文件名。
- 生成失败必须在写出响应体前返回错误，禁止返回损坏或空文件。

## 2. 订单接口

基础前缀：`/prop/order`  
统一权限：`prop:order:page`

| 编号 | 方法与路径 | 请求 | 成功数据 | 主要错误 |
|---|---|---|---|---|
| API-ORD-001 | `GET /list` | `PropOrderQuery`：`keyword`、`manufacturingNo`、`orderType`、`customerType`、`fulfillment`、`status`、`orderDateFrom/To`、`expectedDateFrom/To`；分页参数 | `TableDataInfo`，固定每页 10 条 | 401/403；查询参数非法 |
| API-ORD-002 | `GET /{orderId}` | 路径 `orderId` | 订单详情 | 404 订单不存在 |
| API-ORD-003 | `GET /{orderId}/operations` | 路径 `orderId`；分页参数 | 操作履历 `TableDataInfo` | 404 订单不存在 |
| API-ORD-004 | `POST /` | `PropOrderCommand` | 新建订单结果 | 409 校验失败；`4601` 请求内容冲突 |
| API-ORD-005 | `PUT /{orderId}` | `PropOrderCommand`，必须含 `requestId`、`revision` | 更新结果 | 404；409 版本/状态/校验失败；`4601` |
| API-ORD-006 | `PUT /{orderId}/guarantee-receipt` | `revision`、`guaranteeReceiptStatus` | 更新结果 | 404；409 版本/状态失败 |
| API-ORD-007 | `POST /{orderId}/cancel` | `revision`、`reason` | 取消结果 | 404；409 版本/状态失败 |
| API-ORD-008 | `GET /product-names` | 无 | 产品名选项 | 401/403 |
| API-ORD-009 | `POST /customer/{subjectId}/addresses` | `PropOrderAddressCommand` | 新建地址 | 400/409 校验失败；404 客户不存在 |
| API-ORD-010 | `PUT /customer/{subjectId}/addresses/{addressId}` | `PropCustomerAddress` | 更新地址 | 404；409 版本/归属/校验失败 |
| API-ORD-011 | `POST /customer/{subjectId}/addresses/{addressId}/contacts` | `PropOrderContactCommand` | 新建联系人 | 404；409 校验失败 |
| API-ORD-012 | `PUT /customer/{subjectId}/addresses/{addressId}/contacts/{contactId}` | `PropCustomerContact` | 更新联系人 | 404；409 版本/归属/校验失败 |

### 2.1 订单命令字段

`PropOrderCommand`：

```text
requestId, revision, orderNo, dateOrderConfirmed,
customerOrderNo, orderDate, expectedShipDate,
orderType, customerType, guaranteeReceiptStatus,
orderingParty, recipient, billingParty,
orderingDetails, billingDetails,
deliveryAddress, deliveryContact,
lines[], remark
```

F4 必须校验：

- 新建不依赖客户端伪造 `orderNo` 生成系统编号。
- 修改使用版本条件，不允许覆盖已取消订单。
- 三方资料和地址联系人快照在订单保存后不受主档变化影响。
- `lines[]` 的数量、产品和交付规则与订单详情、数据库一致。
- 重复 `requestId` 不产生第二张订单或第二次副作用。

## 3. 订单关系接口

基础前缀：`/prop/order/{orderId}/relations`  
统一权限：`prop:order:page`

| 编号 | 方法与路径 | 请求 | 成功数据 | 主要错误 |
|---|---|---|---|---|
| API-REL-001 | `GET /{relationId}` | `orderId`、`relationId` | 关系详情 | 404 关系不存在或归属不符 |
| API-REL-002 | `POST /{relationId}/release` | `baselineAction` | 解除结果 | 404；409 状态/基线动作非法 |

必须验证订单与关系归属一致，禁止通过其他订单 ID 读取或解除关系。

## 4. 寄送接口

### 4.1 创建寄送

| 编号 | 方法与路径 | 权限 | 请求 | 主要错误 |
|---|---|---|---|---|
| API-SHP-001 | `POST /prop/order/{orderId}/shipments` | `prop:order:page` | `PropShipmentCommand` | 404 订单；409 订单版本/状态/产品占用 |

### 4.2 后续寄送操作

| 编号 | 方法与路径 | 权限（任一） | 请求 | 主要错误 |
|---|---|---|---|---|
| API-SHP-002 | `GET /prop/shipment/{shipmentId}` | `prop:order:page` 或 `prop:orderBatchPrint:page` | `shipmentId` | 404 |
| API-SHP-003 | `PUT /prop/shipment/{shipmentId}` | 同上 | `PropShipmentCommand`，含 `requestId`、`revision` | 404；409 版本/校验；`4601` |
| API-SHP-004 | `DELETE /prop/shipment/{shipmentId}?revision=` | 同上 | `revision` 查询参数 | 404；409 已正式寄出或版本冲突 |
| API-SHP-005 | `POST /prop/shipment/{shipmentId}/products` | 同上 | `PropShipmentCommand` | 404；409 产品不可用/占用/数量超限 |
| API-SHP-006 | `GET /prop/shipment/{shipmentId}/products` | 同上 | 可选 `manufacturingNo`、`prefix`、`start`、`end` | 404；409 范围非法 |
| API-SHP-007 | `DELETE /prop/shipment/{shipmentId}/products/{productId}?revision=` | 同上 | `revision` 查询参数 | 404；409 版本/状态 |
| API-SHP-008 | `POST /prop/shipment/{shipmentId}/confirm` | 同上 | `PropShipmentCommand`，含 `requestId`、`revision` | 404；409；`4601` |
| API-SHP-009 | `POST /prop/shipment/{shipmentId}/files` | 同上 | 邮件生成命令 `requestId`、`revision`、`type`、`fields` 等 | 404；409；`4602` 原准备已删除 |
| API-SHP-010 | `GET /prop/shipment/{shipmentId}/files/{fileId}` | 同上 | 路径参数 | 404 文件或归属不存在 |

### 4.3 寄送命令字段

```text
requestId, orderRevision, revision, adoptedProductName,
shipDate, carrier, boxCount, trackingNumbers[],
fields[], saveMode, manufacturingNo, prefix, start, end, type
```

关键规则：

- `boxCount` 可为空或正整数；JSON 浮点值不能被静默四舍五入后当成合法值。
- `trackingNumbers[]` 不得重复；数量与箱数/文件规则一致。
- 产品范围一次最多 100 台。
- 保存模式、承运商、寄送日期和字段组合必须满足当前业务状态。
- 已正式寄出的准备不允许删除或再次修改。
- 文件生成不自动确认寄出。

## 5. 单文件接口

基础前缀：`/prop/shipment/{shipmentId}`  
权限：`prop:order:page` 或 `prop:orderBatchPrint:page`

| 编号 | 方法与路径 | 请求 | 主要响应 |
|---|---|---|---|
| API-DOC-001 | `GET /documents/prepare?type=` | `type` | 可生成文件的准备信息、版本、允许份数等 |
| API-DOC-002 | `POST /documents` | 文件生成 JSON | 文书记录、版本、状态 |
| API-DOC-003 | `GET /documents/result?type=&requestId=` | `type`、`requestId` | 幂等查询结果 |
| API-DOC-004 | `GET /files/{fileId}/content` | 路径参数 | 二进制文件 |

文件生成 JSON：

```text
requestId, type, revision, copies, sourceToken, issueDate, overrides
```

规则：

- `type` 仅为 `waybill`、`deliveryNote`、`guarantee`。
- `copies` 为 1～99；PDF 文件份数只能为 1。
- 相同 `requestId` 必须幂等；内容不同返回 `4601`。
- 文件记录必须绑定正确的 `shipmentId`、类型、版本、模板版本和正文快照。
- 下载文件必须可打开，文件名、页数和关键字段正确。

## 6. 批量打印接口

基础前缀：`/prop/shipment`  
权限：`prop:orderBatchPrint:page`

| 编号 | 方法与路径 | 请求 | 主要响应 |
|---|---|---|---|
| API-BAT-001 | `GET /batch-preparations` | 分页和筛选参数 | 可批量打印的准备列表 |
| API-BAT-002 | `POST /batch-labels/prepare` | 批量准备 JSON | 选择校验、汇总、准备标识 |
| API-BAT-003 | `POST /batch-labels` | 批量生成 JSON | 请求标识、生成结果 |
| API-BAT-004 | `POST /batch-labels/result` | 批量结果查询 JSON | 每项生成状态；缺失返回 `4603` |
| API-BAT-005 | `POST /batch-labels/content` | 批量内容 JSON；可选 `carrier` | Excel/二进制内容 |

批量生成 JSON：

```text
requestId, issueDate, items[]
items[]: shipmentId, revision, copies, sourceToken, overrides
```

规则：

- 同一批次必须为同一承运商。
- 所有准备必须为准备中且订单有效。
- 批量请求标识由 UUID 与所选 ID 摘要组成；身份不匹配返回 `4601`。
- 部分缺失或尚未生成返回 `4603`。
- 生成文件不得错误混入其他承运商或回写错误准备单。

## 7. 错误码与拒绝证据

错误码的详细映射见 `error-codes.md`。每个拒绝类测试至少记录：

1. HTTP 状态。
2. JSON `code` 和 `msg`。
3. 请求身份与权限键。
4. 请求前后数据库或文件副作用快照。
5. 服务端日志关联 ID（若已有）。
6. 是否为业务预期、前端缺陷、后端缺陷还是契约歧义。

## 8. 契约验证清单

- API-ORD-001～012。
- API-REL-001～002。
- API-SHP-001～010。
- API-DOC-001～004。
- API-BAT-001～005。

共 33 个路由操作。F1 只完成契约登记，F4 才产生实际请求响应证据。

## 9. G1 权限裁定

G1 已确认：

- `prop:orderBatchPrint:page` 允许调用寄送后续写接口和单个文件接口，当前契约不变。
- 允许补充 `ruoyi-admin` 四个 Controller 的 `qualityflow` 路径规则。
- 后续需要评估并拆分订单写、寄送写等页面级/按钮权限；拆分前 F4 按现状矩阵验证。

该裁定不表示权限矩阵已执行通过，所有允许、拒绝、直访和副作用仍需在 F4 取证。
