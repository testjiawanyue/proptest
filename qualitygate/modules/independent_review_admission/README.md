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

1. 复制 `config/example.json` 并设置变更范围和必需评审项；如启用 CodeQL，先完成“首次安装与配置 CodeQL”并修正 `executable`。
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

> `config/example.json` 中的 `executable` 当前指向本机示例路径 `E:\proptest\tools\codeql\codeql.exe`。新环境必须改为本机实际绝对路径，或先将其目录加入 `PATH` 后改为 `codeql`。仅复制示例配置不能保证 CodeQL 可用。

### 首次安装与配置 CodeQL

本模块不会自动下载、安装或升级 CodeQL。启用 `codeql.enabled=true` 后，它只负责调用本机 CLI 创建数据库、执行查询并解析 SARIF；当 `codeql.required=true` 时，CLI 缺失、查询包缺失、数据库创建失败或安全分析失败都会按失败关闭原则阻断准入。

#### 1. 前置条件

- 下载与主机平台匹配的 CodeQL bundle：Windows 使用 `codeql-bundle-win64.tar.gz`，macOS 使用 `codeql-bundle-osx64.tar.gz`，Linux 使用 `codeql-bundle-linux64.tar.gz` 或 `codeql-bundle-linux-arm64.tar.gz`。CodeQL CLI 没有独立的“iOS 安装包”；iOS 应用应在 macOS 主机上分析和构建。
- 已安装 Python 3.10+ 和 Git。
- Java 项目已安装目标构建所需的 JDK、Maven，并可通过命令行完成编译。
- 首次下载 CLI 和查询包通常需要访问 GitHub；企业网络应提前配置 HTTPS 代理。
- CodeQL CLI 与查询包版本应保持兼容；升级 CLI 后应重新执行 `codeql pack download` 验证查询包。
- 下载和使用前应阅读并遵守 GitHub CodeQL 的许可条款。可运行 `codeql --license` 查看本机 CLI 展示的条款；商业或 CI 使用场景应先确认授权范围。

官方入口：

- [CodeQL CLI 安装说明](https://docs.github.com/zh/code-security/how-tos/find-and-fix-code-vulnerabilities/scan-from-the-command-line/set-up-codeql-cli)
- [CodeQL CLI bundle 发布页](https://github.com/github/codeql-action/releases)
- [CodeQL 查询包使用说明](https://docs.github.com/zh/code-security/how-tos/find-and-fix-code-vulnerabilities/scan-from-the-command-line/publish-and-use-packs)
- [CodeQL CLI 许可条款](https://github.com/github/codeql-cli-binaries/blob/main/LICENSE.md)

#### 2. 下载并解压 CodeQL CLI

CodeQL CLI 没有独立的“iOS 安装包”。iOS 应用的构建和安全分析应在 macOS 主机上执行；如果开发机是 Apple Silicon（arm64），当前发布页提供的 macOS bundle 仍命名为 `codeql-bundle-osx64.tar.gz`，无法启动时应安装 Rosetta 2。

##### Windows

从发布页下载 `codeql-bundle-win64.tar.gz`。以下命令假设压缩包位于用户下载目录，并解压到 `C:\tools\codeql`：

```powershell
$codeqlArchive = Join-Path $env:USERPROFILE 'Downloads\codeql-bundle-win64.tar.gz'
New-Item -ItemType Directory -Force 'C:\tools' | Out-Null
tar -xzf $codeqlArchive -C 'C:\tools'
Test-Path 'C:\tools\codeql\codeql.exe'
```

最后一条命令应输出 `True`。如果压缩包内部目录结构不同，请解压后确认 `codeql.exe` 的实际位置，不要照搬示例路径。

##### macOS（含 iOS 应用分析环境）

从发布页下载 `codeql-bundle-osx64.tar.gz`，在终端中执行：

```bash
mkdir -p "$HOME/tools"
tar -xzf "$HOME/Downloads/codeql-bundle-osx64.tar.gz" -C "$HOME/tools"
test -x "$HOME/tools/codeql/codeql" && "$HOME/tools/codeql/codeql" version
```

如果 Apple Silicon 机器提示 `bad CPU type in executable` 或类似架构错误，先安装 Rosetta 2：

```bash
softwareupdate --install-rosetta --agree-to-license
```

如后续需要创建 Swift 或 iOS 应用数据库，还应安装与目标项目匹配的 Xcode 和 Command Line Tools，并确保 `xcodebuild` 可用：

```bash
xcode-select --install
xcodebuild -version
```

`xcodebuild` 可能需要交互式接受 Xcode 许可；请按组织环境和 Apple 工具链要求完成。

##### Linux

x64 主机下载 `codeql-bundle-linux64.tar.gz`，ARM64 主机下载 `codeql-bundle-linux-arm64.tar.gz`：

```bash
mkdir -p "$HOME/tools"
tar -xzf "$HOME/Downloads/codeql-bundle-linux64.tar.gz" -C "$HOME/tools"
test -x "$HOME/tools/codeql/codeql" && "$HOME/tools/codeql/codeql" version
```

请将压缩包名称替换为实际下载的平台包。三个平台的解压结果都应包含可执行的 `codeql` 或 `codeql.exe`；若结构不同，以实际路径为准。

#### 3. 配置 CodeQL 可执行路径

有两种方式，任选一种。

##### 方式一：在配置中使用绝对路径

Windows 示例：

```json
"executable": "C:\\tools\\codeql\\codeql.exe"
```

macOS 示例：

```json
"executable": "/Users/your-name/tools/codeql/codeql"
```

Linux 示例：

```json
"executable": "/home/your-name/tools/codeql/codeql"
```

Windows JSON 中的反斜杠必须写成双反斜杠；macOS 和 Linux 使用正斜杠，无需转义。请将 `your-name` 替换为实际用户名和安装目录。

##### 方式二：将 CodeQL 加入 `PATH`

Windows PowerShell：

```powershell
$codeqlDir = 'C:\tools\codeql'
$env:Path += ";$codeqlDir"
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
[Environment]::SetEnvironmentVariable('Path', "$userPath;$codeqlDir", 'User')
```

macOS 或 Linux 当前终端临时生效：

```bash
export PATH="$HOME/tools/codeql:$PATH"
```

macOS 长期使用时，可将下面一行加入 `~/.zshrc`；使用 Bash 时加入 `~/.bash_profile` 或 `~/.bashrc`。Linux 可加入对应 Shell 的启动文件：

```bash
export PATH="$HOME/tools/codeql:$PATH"
```

重新打开终端后执行 `codeql version` 验证。当前终端中的临时 `PATH` 修改不会自动影响 IDE、CI 或其他终端窗口。

#### 4. 验证 CLI 和语言支持

未加入 `PATH` 时，可按平台直接调用绝对路径。

Windows PowerShell：

```powershell
& 'C:\tools\codeql\codeql.exe' version
& 'C:\tools\codeql\codeql.exe' resolve languages
```

macOS 或 Linux：

```bash
"$HOME/tools/codeql/codeql" version
"$HOME/tools/codeql/codeql" resolve languages
```

已加入 `PATH` 时，三个平台都可直接执行：

```bash
codeql version
codeql resolve languages
```

`version` 应输出 CodeQL CLI 版本号；`resolve languages` 输出中应包含目标语言。例如扫描 Java 时应看到 `java`；扫描 iOS 相关 Swift 工程时应确认当前 macOS bundle 和查询包支持 `swift`。语言支持取决于 CodeQL bundle、主机平台和查询包，不能只凭 CLI 启动成功判断。

#### 5. 下载并验证查询包

内置 Java 示例查询套件依赖 `codeql/java-queries`，首次使用必须下载。已加入 `PATH` 时执行：

```bash
codeql pack download codeql/java-queries
codeql resolve packs
```

Windows 未加入 `PATH` 时使用：

```powershell
& 'C:\tools\codeql\codeql.exe' pack download codeql/java-queries
& 'C:\tools\codeql\codeql.exe' resolve packs
```

macOS 或 Linux 未加入 `PATH` 时使用：

```bash
"$HOME/tools/codeql/codeql" pack download codeql/java-queries
"$HOME/tools/codeql/codeql" resolve packs
```

`resolve packs` 的输出中应出现 `codeql/java-queries` 及其版本。默认缓存目录通常为 Windows 的 `%USERPROFILE%\.codeql\packages`，以及 macOS/Linux 的 `~/.codeql/packages`。如果更换查询语言，还需要下载对应查询包，并同步修改配置中的 `language` 和 `query`。

iOS 的 Swift 工程应确认已下载并解析对应的 Swift 查询包；CodeQL 的 Swift 支持主要在 macOS bundle 中提供，不应在 Windows 上配置 `language: swift`。具体查询套件名称应以已下载查询包的 `resolve packs` 结果和项目实际支持范围为准。

公开查询包下载通常无需登录。若企业代理或私有 registry 返回 `401/403`，应通过 CI Secret、系统凭据管理或当前终端安全注入 `HTTPS_PROXY`、`GITHUB_TOKEN`，必要时使用 `codeql pack download --github-auth-stdin`。不要把 Token、代理密码或凭据写入 `config/example.json`、仓库文件或日志。

#### 6. 修改模块配置

将 `config/example.json` 复制为实际项目配置，并至少核对以下字段：

```json
{
  "codeql": {
    "enabled": true,
    "required": true,
    "executable": "C:\\tools\\codeql\\codeql.exe",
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

- `executable`：命令名或绝对路径；未加入 `PATH` 时必须使用绝对路径。Windows 示例为 `C:\\tools\\codeql\\codeql.exe`，macOS 或 Linux 示例为 `/Users/your-name/tools/codeql/codeql`。
- `language`：CodeQL 语言标识，例如 `java`、`javascript`、`python`；iOS Swift 工程使用 `swift` 时应运行在 macOS，并确认当前 bundle 和查询包支持该语言。
- `source_root`：完整源码树入口，默认 `{repo_root}`。CodeQL 会扫描该目录的完整代码库，而不是只扫描 Git 变更文件；因此历史代码中的问题也可能进入本次 SARIF。运行器仍使用 Git 差异完成变更范围、评审绑定和准入上下文。
- `build_command`：由 CodeQL 在 `source_root` 下调用的构建命令。示例中的 `ruoyi-admin` 仅适用于对应多模块 Maven 项目，其他项目必须替换；iOS/Swift 工程应改为在目标 macOS 环境中已手工验证通过的 `xcodebuild` 命令；无法可靠构建时应先修正 JDK、Maven、Xcode、模块名、依赖和离线仓库配置。
- `query`：查询套件引用。使用 `codeql/java-queries:codeql-suites/java-security-extended.qls` 前必须确保对应查询包已下载；Swift 工程必须改用实际可解析的 Swift 查询套件，并通过 `resolve packs` 验证。
- `timeout_sec`、`threads`、`ram_mb`：按源码规模和构建耗时调整。首次运行建议保留较充足超时和内存。

如果本轮不需要 CodeQL，应显式设置 `"enabled": false`，此时不会生成 CodeQL 检查结果。设置 `"enabled": true, "required": false` 会尝试扫描，但扫描失败仅作为 advisory 留痕，不能作为“CodeQL 已通过”的证据，不建议用于正式安全门禁。

#### 7. 首次启用前的验证顺序

先手工验证构建命令，确保它不是 CodeQL 启动后才暴露的环境问题：

Windows PowerShell：

```powershell
Set-Location 'E:\path\to\target-repository'
java -version
mvn -version
mvn --no-transfer-progress -pl ruoyi-admin -am -DskipTests compile
```

macOS 或 Linux：

```bash
cd /path/to/target-repository
java -version
mvn -version
mvn --no-transfer-progress -pl ruoyi-admin -am -DskipTests compile
```

iOS/Swift 工程还应先验证 Xcode 构建链路：

```bash
xcodebuild -version
xcodebuild -list -project YourApp.xcodeproj
```

使用项目自身的 Maven Wrapper 时，Windows 应改为 `.\mvnw.cmd ...`，macOS/Linux 应改为 `./mvnw ...`；其他构建系统应使用目标项目实际命令。

完成 CLI、语言、查询包和构建命令验证后，按本文“使用步骤”执行一次 `local-diff` 准入检查。满足以下条件才可视为首次安装完成：

- `codeql version` 正常输出版本；
- `codeql resolve languages` 包含目标语言；
- `codeql resolve packs` 包含配置使用的查询包；
- 手工执行 `build_command` 成功；
- 准入结果中的 `CODEQL` 检查为 `passed`，且输出目录生成了 `codeql-results.sarif` 和 `codeql-findings.json`。

#### 8. 常见问题排查

| 现象 | 常见原因 | 处理 |
|---|---|---|
| `CodeQL 无法启动` | `executable` 路径错误、文件不存在或进程不可执行 | Windows 执行 `Test-Path`，macOS/Linux 执行 `test -x`；再用 `codeql version` 验证，改用绝对路径或修正 `PATH` |
| Apple Silicon 提示 `bad CPU type` 或无法执行 | 当前 macOS bundle 为 x64，未安装 Rosetta 2 | 执行 `softwareupdate --install-rosetta --agree-to-license` 后重试 |
| `resolve languages` 中没有目标语言 | CodeQL bundle 不完整或选择了错误平台包 | 重新下载对应平台完整 bundle，确认解压目录包含对应语言组件 |
| iOS/Swift 工程无法创建数据库 | 未安装 Xcode/Command Line Tools、Scheme 无效或超出 Swift 支持范围 | 先手工验证 `xcodebuild`，在 macOS 上使用支持 Swift 的 bundle 和查询包 |
| query pack 找不到或查询无法解析 | 查询包未下载、查询套件路径错误、版本不兼容 | 重新执行 `codeql pack download codeql/java-queries` 或对应 Swift 查询包，再用 `codeql resolve packs` 检查版本 |
| `401`、`403` 或下载超时 | 代理、GitHub 认证、企业 registry 或网络策略限制 | 配置 `HTTPS_PROXY` 和凭据；检查 DNS、证书和防火墙，不要把 Token 写入配置 |
| `database create` 失败 | JDK、Maven、Xcode、依赖、模块名或 `build_command` 不正确 | 在 `source_root` 下手工执行同一构建命令并先修复 |
| `database analyze` 超时或内存不足 | 全量源码较大、查询范围过宽或资源限制过低 | 提高 `timeout_sec`、`ram_mb`，按环境能力调整 `threads` |
| 没有生成 SARIF，或 SARIF 无法解析 | 分析未真正完成、查询包异常、磁盘写入失败 | 查看 `raw/codeql-log.txt` 的 `database create` 和 `database analyze` 输出 |
| 工作树完整性检查失败 | 构建过程在仓库内生成了未忽略文件 | 将编译输出定向到 `{codeql_temp}`，清理或忽略构建产物后重跑 |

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
