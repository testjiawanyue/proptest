# 订单管理模块需求追溯矩阵

> 变更号：`ORDER-PILOT-BASELINE-001`  
> 运行号：`20261124-135107-00a6df7-01`  
> 事实源：`E:\proptest\spec\spec11-24`  
> 说明：本矩阵中的验证状态全部是“候选、未执行”。本文件不证明当前实现通过，历史 Validation 正文也不能替代当前运行证据。

## 1. 追溯口径

追溯链为：

```text
Spec 来源
  -> REQ/BR 编号
  -> Validation 标题或补充章节
  -> 风险等级
  -> 验证层 L0-L5
  -> 订单 Oracle / 证据类型
```

规则：

- 裸 `VAL-xx` 会产生跨 Feature 重名，因此统一写成 `FEAT-10/VAL-xx`、`FEAT-11/VAL-xx`、`FEAT-19/VAL-xx`。
- 当前只登记候选验收，不把 Validation 文档中的历史结论或人工验收记录当成当前提交证据。
- `待映射` 表示需要 F1 补充测试设计或 Oracle，不代表可以不验证。
- 每个候选最终必须落到 `result.json` 的检查项、原始证据路径或明确阻塞原因。

## 2. 覆盖统计

| 项目 | 数量 |
|---|---:|
| 标题级 VAL 用例 | 75 |
| 非 VAL 编号的补充规则/验收章节 | 45 |
| 标题级条目合计 | 120 |
| FEAT-10 VAL 用例 | 34 |
| FEAT-11 VAL 用例 | 31 |
| FEAT-19 VAL 用例 | 10 |

### 2.1 需求覆盖计数

- `CR-ORD-001`：2 个 VAL 候选
- `CR-ORD-002`：1 个 VAL 候选
- `CR-ORD-003`：1 个 VAL 候选
- `CR-ORD-004`：5 个 VAL 候选
- `CR-ORD-005`：2 个 VAL 候选
- `CR-ORD-006`：1 个 VAL 候选
- `REQ-BAT-101`：1 个 VAL 候选
- `REQ-BAT-102`：3 个 VAL 候选
- `REQ-BAT-103`：2 个 VAL 候选
- `REQ-BAT-104`：4 个 VAL 候选
- `REQ-BAT-105`：3 个 VAL 候选
- `REQ-BAT-106`：1 个 VAL 候选
- `REQ-BAT-107`：1 个 VAL 候选
- `REQ-ORD-101`：5 个 VAL 候选
- `REQ-ORD-102`：3 个 VAL 候选
- `REQ-ORD-103`：4 个 VAL 候选
- `REQ-ORD-104`：5 个 VAL 候选
- `REQ-ORD-105`：4 个 VAL 候选
- `REQ-ORD-106`：3 个 VAL 候选
- `REQ-ORD-107`：2 个 VAL 候选
- `REQ-ORD-108`：14 个 VAL 候选
- `REQ-ORD-109`：4 个 VAL 候选
- `REQ-ORD-110`：6 个 VAL 候选
- `REQ-ORD-111`：1 个 VAL 候选
- `REQ-ORD-112`：1 个 VAL 候选
- `REQ-ORD-113`：2 个 VAL 候选
- `REQ-SHP-101`：2 个 VAL 候选
- `REQ-SHP-102`：5 个 VAL 候选
- `REQ-SHP-103`：3 个 VAL 候选
- `REQ-SHP-104`：3 个 VAL 候选
- `REQ-SHP-105`：5 个 VAL 候选
- `REQ-SHP-106`：4 个 VAL 候选
- `REQ-SHP-107`：3 个 VAL 候选
- `REQ-SHP-108`：9 个 VAL 候选
- `REQ-SHP-109`：2 个 VAL 候选
- `REQ-SHP-110`：5 个 VAL 候选
- `REQ-SHP-111`：5 个 VAL 候选
- `REQ-SHP-112`：1 个 VAL 候选
- `REQ-SHP-113`：2 个 VAL 候选
- `REQ-SHP-114`：1 个 VAL 候选

## 3. VAL 用例追溯

| Feature/用例 | 标题 | 关联需求 | 风险 | 验证层 | Oracle候选 | 证据要求 | 当前状态 |
|---|---|---|---|---|---|---|---|
| FEAT-10-order/VAL-01 | 页面字段、入口与分页（spec 4.2～4.4） | REQ-ORD-101, REQ-ORD-112, CR-ORD-003 | P2 | L0/L1/L4-lite | 待映射 | UI/API证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-02 | 关键词与客户入口（spec 4.4～4.6） | REQ-ORD-101, REQ-ORD-113 | P2 | L0/L1/L4-lite | 待映射 | UI/API证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-03 | 制造番号查询（spec 4.4） | REQ-ORD-101, REQ-ORD-108 | P2 | L0/L1/L4-lite | 待映射 | UI/API证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-04 | 组合条件与日期边界（spec 4.4～4.5） | REQ-ORD-101, CR-ORD-002 | P2 | L0/L1/L4-lite | 待映射 | UI/API证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-05 | 区块、字段与空态（spec 5.3～5.4） | REQ-ORD-102 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-06 | 出货记录展开与抽屉（spec 5.4～5.5） | REQ-ORD-102, REQ-ORD-108 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-07 | 抽屉确认发货（spec 5.5～5.7） | REQ-ORD-102, REQ-ORD-108, CR-ORD-006 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-08 | 取消订单及取消原因（spec 5.5～5.7、7.3） | REQ-ORD-107 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-09 | 解除关联弹窗与结果（spec 5.5～5.7） | REQ-ORD-108 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-10 | 解除边界与正常回收（spec 5.6、7.2～7.3） | REQ-ORD-108, CR-ORD-004 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-11 | 操作记录（spec 3.4、5.4、6.7） | REQ-ORD-109 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-12 | 默认值与必填（spec 3.1～3.2、6.4、6.6） | REQ-ORD-103 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-13 | 三方主体选择与默认联动（spec 6.4～6.5） | REQ-ORD-104 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-14 | 三方地址、联系人归属及清除（spec 3.3、6.5） | REQ-ORD-104, CR-ORD-004 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-15 | 就地维护及保存边界（spec 6.5～6.7） | REQ-ORD-103, REQ-ORD-104 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-16 | 多订单行与数量（spec 3.2、6.5～6.6） | REQ-ORD-103, REQ-ORD-105 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-17 | 客户订单号保存、修改与查找（spec 3.1、4.4、6.7） | REQ-ORD-101, REQ-ORD-113 | P2 | L0/L1/L4-lite | 待映射 | UI/API证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-18 | 编辑入口与交付数量底线（spec 5.4、6.4～6.7、7.2） | REQ-ORD-105, REQ-ORD-109 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-19 | 已交付后更换配送资料（spec 3.3、6.5～6.7） | REQ-ORD-104, REQ-ORD-108 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-20 | 历史多名称订单（spec 5.4、6.7） | REQ-ORD-105, REQ-ORD-108 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-21 | 保存、返回与身份（spec 6.2、6.5～6.7） | REQ-ORD-103, REQ-ORD-104 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-22 | 编号前缀、共用序列与年度重置（spec 7.1） | REQ-ORD-106 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-22a | 销售前缀切换与存量编号保留（2026-11-19，自动验证与覆盖边界见OpenSpec） | REQ-ORD-106 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-23 | 历史原值保护（spec 7.1） | REQ-ORD-106 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-24 | 订单 → 发货 → 产品列表（spec 5.7、6.7、7.2） | REQ-ORD-105, REQ-ORD-108 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-25 | 错误交付解除后重新出货（spec 5.5～5.7、7.2） | REQ-ORD-108 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-26 | 取消后受付与历史（spec 5.7、7.3） | REQ-ORD-107, REQ-ORD-108 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-27 | 分次发货文件与履约隔离 | REQ-ORD-111, REQ-ORD-108 | P0 | L0-L5 | ORD-FILE-01, ORD-DATA-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-GR01 | 默认、两态与存量（spec §3.1、§7.5） | REQ-ORD-110 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-GR02 | 创建、编辑与草稿（spec §6.4、§7.5） | REQ-ORD-110 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-GR03 | 详情局部保存及布局（spec §4.4、§5.4～5.5、§7.5） | REQ-ORD-110 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-GR04 | 取消、权限与并发（spec §7.5、正式权限规格） | REQ-ORD-110, CR-ORD-001 | P0 | L0-L5 | ORD-AUTH-01, ORD-DIRECT-ACCESS-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-GR05 | 保存失败、未知结果及读取失败（spec §7.5） | REQ-ORD-109, REQ-ORD-110 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-10-order/VAL-GR06 | 动作互斥、草稿保护与迟到响应（spec §7.5） | REQ-ORD-109, REQ-ORD-110 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-01 | 准备中抽屉结构与底部状态（spec 4.1～4.4） | REQ-SHP-101, REQ-SHP-102, REQ-SHP-112 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-02 | 单个编号录入（spec 4.4～4.6） | REQ-SHP-103 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-03 | 连续编号录入（spec 4.4～4.6） | REQ-SHP-103 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-04 | 自动保存与保存边界（spec 4.5～4.7） | REQ-SHP-104 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-04a | 局部保存与刷新保留其他未保存草稿（spec 4.5） | REQ-SHP-104 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-05 | 单笔生成三类文件（spec 4.4～4.8、6.1） | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-06 | 已寄出抽屉结构与只读清单（spec 4.1～4.6） | REQ-SHP-102, REQ-SHP-110 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-07 | 已寄出属性修改（spec 3.2、4.5～4.7） | REQ-SHP-105, REQ-SHP-110 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-08 | 运单号维护与邮件版本化（spec 3.1～3.2、4.4～4.7、6.2～6.3） | REQ-SHP-105, REQ-SHP-107 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-08a | 邮件使用已保存资料、不隐式保存草稿（spec 4.5、6.2） | REQ-SHP-104, REQ-SHP-107 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-08b | 邮件生成时机与复制边界（spec 6.2） | REQ-SHP-107 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-09 | 准备中删除（spec 4.5～4.7、7） | REQ-SHP-110 | P0 | L0-L5 | ORD-IDEMPOTENCY-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-10 | 弹窗字段与取消（spec 5.1～5.5） | REQ-SHP-105, REQ-SHP-108 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-11 | 未选快递公司阻断（spec 5.4～5.6） | REQ-SHP-105, REQ-SHP-108 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-12 | 运单号选填与去重（spec 5.4～5.7、6.3） | REQ-SHP-105, REQ-SHP-108 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-13 | 确认寄出业务结果（spec 4.7、5.7、6.4～6.5） | REQ-SHP-108, REQ-SHP-109 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-14 | 确认失败边界（spec 4.6、5.6） | REQ-SHP-109 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-FAIL-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-21 | 订单详情 → 寄送 → 打印 → 确认 → 订单结果（spec 6.1～6.6） | REQ-SHP-108, REQ-SHP-111, REQ-ORD-108 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-23 | 错误交付纠正边界（spec 3.2、6.4～6.5） | REQ-SHP-108, REQ-ORD-108 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-22 | 同订单两笔发货的保障确认书隔离 | REQ-SHP-106, REQ-SHP-111 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-09b | 正式寄出后的服务端删除保护 | REQ-SHP-110 | P0 | L0-L5 | ORD-IDEMPOTENCY-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-24 | 订单类型不限制产品与首次日期更正（2026-09-29 裁决，待执行） | REQ-SHP-108, REQ-SHP-113 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-25 | 解除基准不删除寄送历史（待执行） | REQ-SHP-110, REQ-SHP-111 | P0 | L0-L5 | ORD-IDEMPOTENCY-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-26 | 准备独占产品（2026-09-29 裁决，待执行） | REQ-SHP-103, REQ-SHP-111 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-27 | 清空基准后重新寄出（待执行） | REQ-SHP-108, REQ-SHP-111 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-01a | 寄送抽屉下单方（2026-10-24用户修订） | REQ-SHP-101, REQ-SHP-102 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-01b | 納品先完整主体显示（2026-10-23用户补充） | REQ-SHP-102, CR-ORD-004 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-01c | 新建寄送采用两方部门（2026-11-18） | REQ-SHP-102, CR-ORD-004 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-28 | 正常出货首次生产质检资格（问题01B，2026-10-26） | REQ-SHP-108, REQ-SHP-113, REQ-ORD-108 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-WB-MODAL | 订单面单弹窗（2026-11-04，待本轮验证） | REQ-SHP-106, REQ-SHP-114 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-11-shipment/VAL-WB-DEPT | 订单面单收件名称与部门（2026-11-18） | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-19-order-batch-print/VAL-15 | 页面结构、空态与数据范围（spec 4.1～4.4） | REQ-BAT-101, REQ-BAT-102, CR-ORD-001 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-19-order-batch-print/VAL-16 | 表格列与产品摘要（spec 4.4） | REQ-BAT-102 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-19-order-batch-print/VAL-16a | 納品先部门和担当者电话（2026-11-18） | REQ-BAT-102, CR-ORD-004 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-19-order-batch-print/VAL-17 | 勾选、张数与汇总（spec 4.4～4.6） | REQ-BAT-103 | P1 | L0-L4 | ORD-LIMIT-01 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-19-order-batch-print/VAL-18 | 批量打印动作（spec 4.5～4.7、5.1） | REQ-BAT-103, REQ-BAT-104, REQ-BAT-105 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-19-order-batch-print/VAL-19 | 修改工作单后刷新（spec 4.2、4.5） | REQ-BAT-106 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选验收，不是当前通过） |
| FEAT-19-order-batch-print/VAL-20 | 快递公司选择边界（spec 4.4～4.6） | REQ-BAT-104 | P0 | L0-L5 | ORD-CARRIER-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-19-order-batch-print/VAL-22 | 批量打印 → 修改工作单 → 确认寄出（spec 4～5） | REQ-BAT-104, REQ-BAT-107 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-19-order-batch-print/VAL-23 | 一次提交整批连续打印（2026-09-29 最终裁决，待执行） | REQ-BAT-105 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |
| FEAT-19-order-batch-print/VAL-WB-MODAL | 批量弹窗接续（2026-11-04，历史） | REQ-BAT-104, REQ-BAT-105 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选验收，不是当前通过） |

## 4. 补充规则与验收章节

以下章节不是独立编码的 `VAL-*` 用例，但包含现行业务规则、字段核对、模板、邮件、版式或历史回归要求。F1 必须把它们转换成可执行检查或明确标记为人工验收。

| Feature/补充章节 | 标题 | 关联需求 | 风险 | 验证层 | Oracle候选 | 证据要求 | 当前状态 |
|---|---|---|---|---|---|---|---|
| FEAT-10-order | POSTAL-20261119 邮编输入与历史兼容 | CR-ORD-003, REQ-ORD-113 | P2 | L0/L1/L4-lite | 待映射 | UI/API证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | ヤマト制造番号显示范围补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | ヤマト收件资料覆盖补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | ヤマト名称与颜色需求补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 佐川制造番号显示范围补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 佐川出荷日补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 佐川箱数补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 佐川配送时段补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書输出方式补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書抬头来源补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書编号补充（旧版；v3按2026-11-02要求） | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書发行方信息补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書発送日补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書担当补充（旧版；v3纸面删除） | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01, ORD-IDEMPOTENCY-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書商品名补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書数量、单位及清单补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書備考补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書标题与敬称补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書模板与历史补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 保障确认书固定正文补充 | REQ-SHP-106, REQ-ORD-111 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 保障确认书客户签署区补充 | REQ-SHP-106, REQ-ORD-111 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 保障确认书注文管理番号补充 | REQ-SHP-106, REQ-ORD-111 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 保障确认书完整清单及续页补充 | REQ-SHP-106, REQ-ORD-111 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 保障确认书PDF方向与正文补充 | REQ-SHP-106, REQ-ORD-111 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 保障确认书模板与历史补充 | REQ-SHP-106, REQ-ORD-111 | P0 | L0-L5 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单Excel面单模板版本补充 | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单邮件参数模板补充 | REQ-SHP-107 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单邮件正文开头补充 | REQ-SHP-107 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单邮件客户信息来源补充 | REQ-SHP-107 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单邮件商品名默认内容补充 | REQ-SHP-107 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单邮件商品名本次覆盖补充 | REQ-SHP-107 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单邮件発送予定日补充 | REQ-SHP-107 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 面单资源复用与邮件参数补充（2026-10-23需求确认，未执行） | REQ-SHP-107 | P1 | L0-L4 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 完整邮件正文采用版核对（2026-10-23需求确认，待实施验证） | REQ-SHP-107 | P1 | L0-L4 | ORD-STATE-01, ORD-DATA-01, ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 人工反馈模板更新回归（2026-10-23） | REQ-SHP-106, CR-ORD-005 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 納品書地址竖向对齐回归（2026-10-23） | REQ-SHP-106, CR-ORD-005 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 面单商品名完整填值补充（2026-10-23） | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 订单納品書v3纸面简化验收（2026-11-02） | REQ-SHP-106, CR-ORD-005 | P0 | L0-L5 | ORD-FILE-01 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 2026-11-02 納品先字号追加裁决 | REQ-SHP-106 | P0 | L0-L5 | 待映射 | UI+API+DB/文件/权限证据，必要时人工签字 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | 2026-11-04 发货通知邮件更新 | REQ-SHP-107 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | POSTAL-20261119 邮编输入与历史兼容 | CR-ORD-003, REQ-ORD-113 | P2 | L0/L1/L4-lite | 待映射 | UI/API证据 | 未执行（候选规则/验收章节） |
| FEAT-11-shipment | SINGLE-WAYBILL-UI-20261121 单个面单布局回归 | REQ-SHP-106, CR-ORD-005 | P1 | L0-L4 | ORD-FILE-01 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-19-order-batch-print | ヤマト制造番号显示范围补充 | REQ-BAT-102 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-19-order-batch-print | 佐川容量与共享模板资源补充（2026-10-23，待实施验证） | REQ-BAT-104, REQ-BAT-105, CR-ORD-005 | P1 | L0-L4 | 待映射 | UI/API/DB或文件证据 | 未执行（候选规则/验收章节） |
| FEAT-19-order-batch-print | POSTAL-20261119 邮编输入与历史兼容 | CR-ORD-003, REQ-ORD-113 | P2 | L0/L1/L4-lite | 待映射 | UI/API证据 | 未执行（候选规则/验收章节） |

## 5. 必查 Oracle

| Oracle | 业务事实 | 候选覆盖 |
|---|---|---|
| `ORD-STATE-01` | 寄送确认后订单状态、寄送记录和操作时间一致 | FEAT-10/VAL-07、VAL-24～26；FEAT-11/VAL-13、VAL-21、VAL-23、VAL-28 |
| `ORD-DATA-01` | 面单数量、订单明细和数据库记录一致 | FEAT-10/VAL-24～27；FEAT-11/VAL-13、VAL-21、VAL-27；FEAT-19/VAL-17～18 |
| `ORD-FILE-01` | PDF 或 Excel 文件字段、页数、文件名和版本正确 | FEAT-11/VAL-05、VAL-08、VAL-22、VAL-WB-MODAL、VAL-WB-DEPT；FEAT-19/VAL-18、VAL-23、VAL-WB-MODAL |
| `ORD-AUTH-01` | 无权限账号不能访问或操作订单、寄送和文件 | FEAT-10/VAL-GR04；FEAT-11/VAL-01；FEAT-19/VAL-15 |
| `ORD-CARRIER-01` | 承运商切换前后 prepare/create 状态一致 | FEAT-19/VAL-18、VAL-20、VAL-22 |
| `ORD-LIMIT-01` | 超过100台时有明确提示或拒绝 | 待补充订单数量边界用例；FEAT-19/VAL-17 仅覆盖批量面单张数 |
| `ORD-DIRECT-ACCESS-01` | 无权限直接访问页面和接口的拒绝行为一致 | FEAT-10/VAL-GR04；FEAT-11/VAL-01；FEAT-19/VAL-15 |
| `ORD-FILE-FAIL-01` | 文件生成失败时 UI、API、数据库和文件版本一致 | FEAT-11/VAL-14；FEAT-19/VAL-18 |
| `ORD-IDEMPOTENCY-01` | 并发保存、删除、确认寄出不产生重复或部分写入 | FEAT-11/VAL-13、VAL-14、VAL-09b；FEAT-10/VAL-GR06 |

## 6. 已识别的覆盖缺口

1. 75 个 VAL 标题中，部分用例只描述人工验收步骤，尚未转换成自动化断言或可重复的人工证据包。
2. 45 个补充章节包含大量字段核对和模板历史规则，需要在 F1 中拆成可执行检查，不能只作为说明文字。
3. `ORD-LIMIT-01` 的“超过100台”业务边界在当前三个 Validation 标题中没有直接用例，必须补测。
4. 实体打印、纸质页数、截断、字体和签核必须有人工证据，不能用文件生成成功代替。
5. 当前测试账号、只读数据库、数据清理和模板 CRLF 基线尚未准备，相关候选目前只能登记为阻塞前置。
6. 环境参考指纹采集于不同提交，F4 前必须重新采集当前环境和当前提交的指纹。

## 7. 追溯结论

- 40 条需求／规则条目已建立索引。
- 75 个 VAL 标题和 45 个补充章节已纳入追溯或补充清单。
- 当前没有任何一条业务功能因为本文件而获得“通过”结论。
- F1 需要继续补充接口契约、数据计划、账号矩阵、模板基线和人工打印计划；F4 需要产生真实运行证据。
