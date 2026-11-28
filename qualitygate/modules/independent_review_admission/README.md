# 通用独立评审与合并准入

本能力是独立的评审与准入门禁。它不读取其他流程的运行结果，不要求任何前序或后序阶段结果；一次运行仅依赖目标 Git 仓库、项目适配配置、人工评审检查单、人工准入裁定，以及配置中声明的可选自动检查。

项目/模块差异由配置和输入材料承载，运行器不内置业务、仓库、产品、模块编号或特定静态分析工具。它用于收集可审计的评审证据、验证评审人与审批流程、阻断未关闭高危发现，并形成 `pass`、`conditional_pass` 或 `block` 结论。它不代替评审人判断业务事实，也不等于系统测试或生产发布批准。

## 主要能力

- 绑定仓库、基准、目标提交、变更文件、作者、评审人、审批人和工作树指纹；
- 可配置允许/禁止路径，检查差异范围；
- 强制评审人与作者分离，且审批人不得是实现作者；
- 按配置校验人工评审项和每项依据；
- 统一登记发现、严重级别、处置、责任人、期限和位置；未关闭的 critical/high 发现阻断准入；
- 可配置运行任意自动检查命令（如静态扫描、许可证检查或构建验证），用 argv 数组执行，不经 shell；
- 可选内置 CodeQL 深度数据流安全扫描：创建目标源码数据库、运行查询套件、解析 SARIF 并按严重级别阻断；
- 校验 allow / conditional / block 裁定；条件准入须有例外编号、未来到期时间、准入条件和残余风险；
- 核验评审期间工作树未发生变化；归档配置快照、命令日志、证据哈希、机器结果和 Markdown 报告。

## 使用步骤

1. 复制 `config/example.json` 并设置变更范围和必需评审项。
2. 按 `templates/review-checklist.json` 填写独立评审记录；逐项填写结论和依据。
3. 按 `templates/admission-decision.json` 填写评审人、审批人、裁定和理由。条件准入还要填写条件、残余风险、例外编号和未来到期时间。
4. 在目标仓库运行：

```powershell
python E:\proptest\qualitygate\modules\independent_review_admission\review_gate.py `
  --config E:\proptest\qualitygate\modules\independent_review_admission\config\example.json `
  --repo-root E:\path\to\repository `
  --base-ref origin/main `
  --mode local-diff `
  --author "实现人" `
  --reviewer "独立评审人" `
  --approver "审批人" `
  --checklist E:\path\to\review-checklist.json `
  --decision E:\path\to\admission-decision.json `
  --change-id CHANGE-123 `
  --output-dir E:\proptest\qualitygate\runs\CHANGE-123
```

PR 模式用 `--mode pull-request --base-ref <base> --head-ref <head>`；运行前需将本地 HEAD 检出到 head。运行器会检查此条件，避免用一个提交的工作树冒充另一个提交的评审证据。`--base-ref` 应是本地可解析的 commit/branch/tag。

## 可选自动检查配置

`automated_checks` 可以为空，也可以配置：

```json
{
  "id": "STATIC_SCAN",
  "title": "静态扫描",
  "required": true,
  "command": ["scanner", "scan", "{repo_root}"],
  "cwd": "{repo_root}",
  "timeout_sec": 900
}
```

支持 `{repo_root}`、`{base_ref}`、`{head_ref}` 占位符。命令不经 shell 执行；复杂流程请由项目自己提供脚本并以数组参数调用。所有命令日志会保存，配置、参数或输出不得包含密码、Token 等秘密。非必需命令失败会作为 advisory 留痕，不直接阻断；必需命令失败或异常则阻断。

## CodeQL 深度安全扫描

`codeql` 是独立内置门禁，不需要把扫描包装到 `automated_checks`。配置 `enabled=true` 后，运行器在临时目录中对 `source_root` 创建 CodeQL 数据库，执行查询套件并将 SARIF 保存在准入产物目录；数据库扫描结束后自动清理，避免把大型数据库留在结果目录。默认规则套件为 Java 安全扩展套件，面向代码到代码的数据流/污点路径分析。项目可按语言和威胁模型换用 CodeQL 支持的语言及适配的安全查询套件。

```json
{
  "codeql": {
    "enabled": true,
    "required": true,
    "executable": "codeql",
    "language": "java",
    "source_root": "{repo_root}",
    "build_command": "mvn --no-transfer-progress -pl ruoyi-admin -am -DskipTests compile",
    "query": "codeql/java-queries:codeql-suites/java-security-extended.qls",
    "blocking_levels": ["error"],
    "blocking_security_severity": 7.0,
    "timeout_sec": 3600,
    "threads": 0,
    "ram_mb": 8192
  }
}
```

`executable` 指向 CodeQL CLI；编译型语言应按项目实际构建链路设置 `build_command`，该值由 CodeQL CLI 执行，必须来自受信任配置。命令支持 `{repo_root}`、`{source_root}` 和 `{codeql_temp}` 占位符；可将编译输出写入 `{codeql_temp}`，避免把临时产物留在被评审工作树。省略 `build_command` 时使用 CodeQL 对语言的自动构建能力。数据库创建和查询分析各自受 `timeout_sec` 限制。SARIF 默认不包含源码片段或文件内容；`codeql-results.sarif` 保留原始结果，`codeql-findings.json` 记录规则、严重级别、安全评分、位置与摘要。默认 `error` 级别或 `security-severity` 大于等于 7.0 的发现阻断；可通过 `blocking_levels` 和 `blocking_security_severity` 调整，设为 `null` 可关闭分值阈值。必需扫描无法启动、超时、数据库构建失败或 SARIF 异常时失败关闭。确保安装匹配的 CodeQL query packs，且 CodeQL 使用满足其许可条款。

## 裁定和失败关闭规则

- `allow`：必需评审项、自动检查和证据均通过，且没有未关闭高危发现时才可形成 `pass`。
- `conditional`：必须有条件、残余风险、唯一例外编号和未过期的到期时间；若必需检查失败或存在未关闭高危发现，仍然 `block`。
- `block`：明确阻断。
- 缺少评审材料、评审人不独立、审批人是实现作者、工作树被评审过程改动、检查失败/异常或发现无责任期限，均不得被解释为通过。

退出码：`0` = `pass` 或 `conditional_pass`；`1` = 门禁阻断；`2` = 配置、输入或运行错误。

## 产物

输出目录包括 `config-snapshot.json`、`git-context.json`、`review-checklist.json`、`admission-decision.json`、`findings.json`、启用时的 `codeql-results.sarif` 与 `codeql-findings.json`、`worktree-integrity.json`、`result.json`、`review-report.md` 和 `raw/` 命令日志。机器结果记录提交号、配置哈希、检查状态及证据哈希。

## 边界

- 本模块不要求或检查任何其他阶段、审批系统、PR 平台、需求系统或 CI 状态。
- 通用评审条目和路径由使用方配置；示例 ID 仅为可修改的模板默认值，不绑定任何业务模块。
- 自动检查命令的退出码只表明该命令的执行结果；命令自身的检查质量、规则覆盖和误报由使用方负责。
- CodeQL 数据流扫描质量取决于数据库抽取是否覆盖真实构建、语言/查询套件选择和依赖可解析情况；它不等于完整人工安全评审或运行时渗透测试。
- 未关闭 critical/high 发现一律阻断。对中低级别未关闭发现要求明确责任人和期限；是否接受由人工裁定负责。
- `conditional_pass` 是有期限和条件的准入，不等同无条件通过。
