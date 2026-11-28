# 通用变更自检结果

- 模块：prop-new-latest-commit
- 变更：00a6df7e
- 提交：00a6df7e9084fddbcfdc7b7362e7fdcfd625c093
- 结论：**block**

| 检查项 | 状态 | 必需 | 说明 |
|---|---|---:|---|
| SCOPE 变更范围检查 | passed | 是 | 范围检查通过，共 14 个变更文件 |
| SECRET 敏感信息扫描 | passed | 是 | 扫描 14 个变更文件，命中 0 项 |
| BACKEND_COMPILE 编译 PROP 后端及依赖模块 | passed | 是 | 命令执行成功 |
| DELIVERY_NOTE_TEST 运行 DeliveryNoteService 定向测试 | failed | 是 | 命令退出码为 1 |
| SELF_REVIEW 人工自审 | failed | 否 | 未提供自审文件 |
| WORKTREE_STABLE 执行期间工作树稳定性 | passed | 是 | 执行前后工作树指纹一致 |
