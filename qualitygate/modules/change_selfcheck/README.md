# 通用变更自检门禁

本模块将提交前自检封装为**独立、按配置运行**的能力，适用于不同业务和代码模块。它不修改被测业务仓库，不读取 `qualityflow`，不要求 F1/G1 或其他前置阶段结果。它只对本次给定的 Git 差异和配置中显式声明的检查负责；结论不是独立代码评审或发布准出结论。

## 能力范围

- Git 变更文件与差异上下文采集；
- 按模块允许/禁止路径检查变更范围；
- 配置化构建、类型检查、Lint、测试等命令，使用 argv 数组执行，不经 shell；
- 对变更文本文件执行可配置的 Secret 特征扫描，证据不保存命中原文；
- 可选调用 Semgrep 扫描本次变更文件，保存脱敏结构化发现并按严重级别阻断；
- 可选架构禁用规则扫描；
- 校验人工自审清单；
- 可选导入外部评审结果，作为非阻断辅助信息；
- 比较执行前后工作树指纹，产出 JSON、Markdown、日志和哈希证据。

缺省策略为失败关闭：必需检查失败、错误、未执行，或没有有效人工自审时，结论为 `block`。外部评审结果不单独决定通过或阻断。

## 最小运行

1. 复制 `config/example.json`，按目标模块修改路径、命令、扫描规则和自审项。
2. 确认本机已安装 Python 3.10+ 和 Git；根据模块需要安装构建工具。
3. 在任意目录准备符合配置的人工自审 JSON（如果保留 `self_review.required=true`）。
4. 运行：

```powershell
python E:\proptest\qualitygate\modules\change_selfcheck\run.py `
  --config E:\proptest\qualitygate\modules\change_selfcheck\config\example.json `
  --repo-root E:\path\to\target-repository `
  --base-ref origin/main `
  --mode local-diff `
  --change-id FEATURE-123 `
  --review-file E:\path\to\self-review.json `
  --output-dir E:\proptest\qualitygate\runs\FEATURE-123
```

PR 提交范围可用 `--mode pull-request --base-ref <base> --head-ref <head>`。该模式检查 base 与 head 的提交差异；本地模式检查 base 到当前工作树的差异并包括未跟踪文件。

## 命令配置

每个 `commands` 项包含 `id`、`title`、`command`（非空参数数组）、`cwd`、`timeout_sec` 和 `required`。可使用 `{repo_root}`、`{base_ref}`、`{head_ref}` 占位符。命令不通过 shell 执行；需要管道或复杂逻辑时，应将其封装成仓库内脚本，再以参数数组调用。命令日志会落盘，禁止在命令行参数或输出中打印密码、Token 等秘密。

## Semgrep 配置

Semgrep 是独立的一等检查项，不需要把它包装进通用 `commands`。在配置中启用后，运行器只将本次 Git 差异里仍存在的文件传给 Semgrep；`config` 可填写 `auto`、Semgrep Registry 规则集或本地规则文件/目录。使用 `auto` 或 Registry 规则集时需要 Semgrep 能访问规则源；离线环境应使用仓库内的本地规则。

```json
{
  "semgrep": {
    "enabled": true,
    "required": true,
    "executable": "semgrep",
    "config": "auto",
    "blocking_severities": ["ERROR"],
    "timeout_sec": 600
  }
}
```

目标环境须安装 Semgrep CLI 并确保 `executable` 可启动。`executable` 可设为命令名/路径字符串，也可设为参数数组前缀，用于 Python 虚拟环境等特殊启动方式；扫描参数由运行器追加。默认仅 `ERROR` 级别发现阻断；可将 `WARNING`、`INFO` 加入 `blocking_severities`。扫描器启动失败、超时、输出无效或 Semgrep 报告分析错误时，该检查记为错误；必需检查会按失败关闭策略阻断。结构化结果只保留规则编号、文件、行号、严重级别和规则消息，不保存 Semgrep 返回的源码片段。Semgrep 的规则覆盖、误报和规则集维护仍由项目配置负责。

## 人工自审 JSON 示例

```json
{
  "reviewer": "审查人",
  "reviewed_at": "2026-11-27T12:00:00+08:00",
  "checklist": [
    {"id": "SCOPE", "result": "passed", "note": "变更符合任务范围"},
    {"id": "CONTRACT", "result": "passed", "note": "契约检查完成"},
    {"id": "SECURITY", "result": "passed", "note": "安全风险已检查"},
    {"id": "ERROR_PATH", "result": "passed", "note": "异常路径已检查"},
    {"id": "TEST_IMPACT", "result": "passed", "note": "测试影响已检查"}
  ],
  "findings": []
}
```

## 产物

输出目录包含 `result.json`（机器结论）、`result.md`（摘要）、`git-context.json`、`worktree-fingerprint.json`、`secret-scan.json`、启用时的 `semgrep-scan.json`、可选架构/自审/外部评审文件，以及 `raw/` 下的各命令日志。证据路径相对本次输出目录，结果记录 SHA-256。

退出码：`0` 表示必需检查通过；`1` 表示门禁阻断；`2` 表示输入、配置或运行错误。

## 通用化边界与限制

- 模块差异通过 JSON 配置提供，不在引擎中写订单等业务分支。
- 允许路径若非空，则每个变更文件必须至少匹配一条；请为目标仓库完整配置，否则将按阻断处理。
- Secret 扫描是配置正则扫描，不等价于完整商业 Secret 检测产品；应按技术栈调规则，并处理误报。
- Semgrep 只分析 Git 差异文件，不代表全仓扫描；是否阻断由 `blocking_severities` 与 `required` 配置决定。
- 架构扫描只执行显式配置的正则规则，不自动推断架构。
- 该模块不运行整合测试环境中的 UI/API/DB/业务 Oracle；这些能力应由专用测试执行器负责。
- `result.json` 绑定本次提交和证据，但不验证代码托管平台身份、CI 签名或远端 PR 状态。
