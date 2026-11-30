# F2 实现与PR提交前自检结果

> 变更号：`<change-id>`
> 运行号：`<run-id>`
> 模块：`<module>`
> 门禁：`G2`
> 结论：`pending / pass / conditional_pass / block / waive / not_run / error`

## 1. 变更与PR范围

| 字段 | 内容 |
|---|---|
| PR编号或URL |  |
| 基准提交 |  |
| 目标提交 |  |
| 工作树状态 | clean / dirty / unknown |
| 差异哈希 |  |
| 变更文件数 |  |
| 需求编号 |  |
| 审查模式 | local-diff / pull-request |

## 2. 阶段3检查

| 检查 ID | 项目 | 命令或工具 | 结果 | 证据 |
|---|---|---|---|---|
| SELF-001 | PR、提交和差异范围与需求追溯 | Git/PR元数据 |  |  |
| SELF-002 | 后端编译和打包 | Maven/JDK 17 |  |  |
| SELF-003 | 前端类型检查和生产构建 | npm |  |  |
| SELF-004 | Lint及新增问题比较 | npm/ESLint |  |  |
| SELF-005 | PR人工自审和发现登记 | 人工记录 |  |  |
| SELF-006 | 失败和评审发现分类 | 阶段3分类器 |  |  |
| SELF-007 | 执行前后工作树指纹 | Git |  |  |
| SEC-001 | Secret扫描 | 质量适配器 |  |  |
| SEC-002 | Semgrep静态扫描 | Semgrep |  |  |
| AI-001 | 外部AI评审导入 | CodeRabbit CLI或CodeRabbit/CNB CodeBuddy导出文件 |  |  |
| ARCH-001 | 模块和依赖边界 | 配置化检查 |  |  |

## 3. 代码审查发现

| 来源 | 严重级别 | 文件/行 | 结论 | 处置 | 责任人 |
|---|---|---|---|---|---|
| Semgrep / CodeRabbit / CNB CodeBuddy / 人工 | critical/high/medium/low |  |  |  |  |

## 4. 失败分类

| 检查 | 分类 | 是否新增 | 证据 | 责任人 | 下一步 |
|---|---|---|---|---|---|
|  | code/build、code/style、security、process/scope、review/manual、environment/tool、ai-review、unknown |  |  |  |  |

## 5. 阶段边界

- 本阶段不执行订单单元测试、组件测试、API、数据库、UI和业务Oracle。
- 单元测试与分层验证统一在F4执行。
- G2通过只表示提交前自检完成，不表示独立评审或系统准出通过。

## 6. G2结论

| 字段 | 内容 |
|---|---|
| 结论 |  |
| 理由 |  |
| 执行人 |  |
| 复核时间 |  |
| 是否允许进入F3 |  |
| 遗留问题 |  |

## 7. 产物清单

- [ ] `self-check.md`
- [ ] `gate-results.json`
- [ ] `failure-classification.json`
- [ ] `pr-review.json`
- [ ] `findings.json`
- [ ] `self-review.json`
- [ ] `raw/`
- [ ] `result.json`
- [ ] `result.md`
