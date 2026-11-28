# 通用变更自检结果

- 模块：change-selfcheck-semgrep-verification
- 变更：SEMGREP-E2E-BLOCK
- 提交：472cf3a713f63e0d6e20d115ea08b0166fed9f27
- 结论：**block**

| 检查项 | 状态 | 必需 | 说明 |
|---|---|---:|---|
| SCOPE 变更范围检查 | passed | 是 | 范围检查通过，共 1 个变更文件 |
| SECRET 敏感信息扫描 | passed | 是 | 扫描 1 个变更文件，命中 0 项 |
| SEMGREP Semgrep 静态分析 | error | 是 | Semgrep 未返回有效 JSON（退出码 1）：Expecting value: line 1 column 1 (char 0) |
| SELF_REVIEW 人工自审 | failed | 否 | 未提供自审文件 |
| WORKTREE_STABLE 执行期间工作树稳定性 | passed | 是 | 执行前后工作树指纹一致 |
