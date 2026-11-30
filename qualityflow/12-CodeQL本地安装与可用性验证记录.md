# CodeQL本地安装与可用性验证记录

> 验证日期：2026-11-25
> 验证状态：工具链技术可用；业务仓库正式门禁证据未生成
> 变更边界：仅安装本地工具并验证独立样例，不修改`prop_new`业务代码、接口、页面或构建配置

## 1. 结论

本地 Windows CodeQL CLI 已完成安装和端到端冒烟验证，当前可以用于后续订单管理模块的阶段4独立评审。

已验证：

1. CodeQL CLI 可在 PowerShell 中执行。
2. Java 提取器可用。
3. 官方 Java 安全查询包可下载并固定版本。
4. 可在 JDK 17 下创建 Java CodeQL 数据库。
5. 可执行 Java Code Scanning 查询集。
6. 可生成 SARIF 2.1.0。
7. 对已知弱加密样例能够实际命中规则并输出发现。

当前仍不能直接生成订单模块的正式 G3 证据，原因如下：

- 私有代码使用 CodeQL 的许可尚未确认，配置中`license_confirmed`仍为`false`。
- `prop_new`工作树不干净。
- 尚未创建绑定当前提交、且F0/F1/F2均完成的新运行。
- 尚未使用真实`prop_new` Maven 构建执行订单模块 CodeQL 扫描。

## 2. 安装组件

| 组件 | 版本/路径 | 验证结果 |
|---|---|---|
| CodeQL CLI | `2.27.6`，`E:\proptest\tools\codeql\codeql.cmd` | 可执行 |
| CodeQL CLI Git SHA | `94ad80683a0316b5828a349df81edfda8805d15a` | 已记录 |
| 安装包 | `codeql-win64.zip`，399.54 MB | SHA-256校验一致 |
| 安装包 SHA-256 | `cad31b330723e63036c9f999a8621d3d759fe9af25f58e9d70f4d163afe88289` | 与官方校验文件一致 |
| Java查询包 | `codeql/java-queries@1.12.2` | 已下载并解析 |
| 查询包构建SHA | `ddc0325ff08acb437bfaf503904ab96360fb169a` | 来自`qlpack.yml` |
| 查询包路径 | `C:\Users\duliang\.codeql\packages\codeql\java-queries\1.12.2` | 存在 |
| JDK | `C:\Program Files\Java\jdk-17.0.2`，`17.0.2` | 可编译 |
| Maven | `D:\Maven\apache-maven-3.9.6\bin\mvn.cmd` | 已存在 |

CodeQL CLI 安装包来源：

```text
https://github.com/github/codeql-cli-binaries/releases/tag/v2.27.6
```

## 3. 验证步骤与结果

### 3.1 CLI版本

执行：

```powershell
E:\proptest\tools\codeql\codeql.cmd version --format=json
```

结果：

```text
productName: CodeQL
vendor: GitHub
version: 2.27.6
sha: 94ad80683a0316b5828a349df81edfda8805d15a
```

### 3.2 语言提取器

执行：

```powershell
E:\proptest\tools\codeql\codeql.cmd resolve languages --format=json
```

结果包含：

```text
java
javascript
python
csharp
...
```

当前订单阶段4配置使用`java`，与`prop_new`后端技术栈一致。

### 3.3 Java查询包

执行：

```powershell
E:\proptest\tools\codeql\codeql.cmd pack download codeql/java-queries
```

结果：

```text
Installed fresh codeql/java-queries@1.12.2
```

查询集已固定为：

```text
codeql/java-queries@1.12.2:codeql-suites/java-code-scanning.qls
```

查询集解析成功，实际展开80个查询，包括SQL注入、命令注入、路径穿越、XXE、反序列化、弱加密、不安全随机数等安全规则。

### 3.4 最小Java数据库

使用独立样例`E:\proptest\tools\codeql-smoke-test`，在JDK 17下执行：

```powershell
E:\proptest\tools\codeql\codeql.cmd database create <db> `
  --language=java `
  --source-root=E:\proptest\tools\codeql-smoke-test `
  --command="javac -encoding UTF-8 -d classes SmokeTest.java"
```

结果：

```text
Successfully created database
```

说明 Java 提取、编译命令追踪、TRAP导入和数据库最终化均正常。

### 3.5 完整安全查询集

执行：

```powershell
E:\proptest\tools\codeql\codeql.cmd database analyze <db> `
  codeql/java-queries@1.12.2:codeql-suites/java-code-scanning.qls `
  --format=sarif-latest `
  --output=result.sarif
```

结果：

| 项目 | 结果 |
|---|---|
| 执行查询数 | 80 |
| 扫描Java文件数 | 1 |
| SARIF版本 | 2.1.0 |
| SARIF大小 | 65.73 KB |
| 发现数 | 0 |
| SARIF SHA-256 | `CF740354236BC3CCFE746077CB3F6CAA0113A2B9F56B8008F79879CD3B0ED51C` |

该结果证明完整查询集可以加载、求值并输出SARIF。

### 3.6 已知问题检出验证

使用独立弱加密样例，故意调用：

```java
Cipher.getInstance("DES")
```

执行规则：

```text
codeql/java-queries@1.12.2:Security/CWE/CWE-327/BrokenCryptoAlgorithm.ql
```

结果：

| 项目 | 结果 |
|---|---|
| 规则 | `java/weak-cryptographic-algorithm` |
| 发现数 | 1 |
| SARIF大小 | 6.09 KB |
| SARIF SHA-256 | `2595E0617C71DE7043FFE8077818E1C55F434D5B5AB3796C282D3160D8C6D6FB` |

实际发现摘要：

```text
Cryptographic algorithm DES is insecure. It has a short key length of 56 bits.
```

该结果证明 CodeQL 不只是“能启动”，而是确实能够产生安全发现和可解析的SARIF证据。

## 4. 配置变更

阶段4配置已固定查询包版本：

```yaml
query_suite: codeql/java-queries@1.12.2:codeql-suites/java-code-scanning.qls
query_pack_version: 1.12.2
```

执行器增加一致性校验：

- 当`require_query_pack_version: true`时，查询集必须包含`@<query_pack_version>`。
- 查询包版本与查询集不一致时，REV-009记录`error`，不得放行。
- 元数据额外记录实际使用的`query_suite`。

## 5. 尚未执行的验证

以下项目必须在许可、干净提交和新运行准备好后执行：

1. 使用真实`prop_new` Maven 聚合构建创建Java数据库。
2. 扫描`ruoyi-admin`及其依赖模块中的订单管理相关代码。
3. 解析真实SARIF并生成`codeql-findings.json`。
4. 将CodeQL证据绑定到新运行的提交、工作树指纹和配置快照。
5. 由独立评审人完成REV-009及G3其余检查。

## 6. 正式执行前置条件

- 确认私有代码的 CodeQL 使用许可，并将`license_confirmed`改为`true`。
- 清理`prop_new`工作树，形成可追溯提交。
- 创建新运行，确保F0/F1/F2结果均为`pass`且绑定同一提交。
- 执行阶段4配置校验。
- 执行本地Windows CodeQL正式扫描。
- 最后运行`validate-run`校验全部证据。

## 7. CodeQL许可核查结果

### 7.1 核查结论

截至2026-11-25，`prop_new`私有代码使用CodeQL的许可状态为：

```text
unconfirmed
```

因此：

- `license_confirmed`必须保持`false`。
- 阶段4本地CodeQL只能记录`not_run`。
- 技术冒烟验证结果不能替代组织授权，也不能写成G3通过。
- CNB线上构建未启用，本次也未使用CNB CodeQL服务。

### 7.2 官方许可依据

本地CodeQL 2.27.6安装包内许可文件：

```text
E:\proptest\tools\codeql\LICENSE.md
```

文件信息：

| 项目 | 值 |
|---|---|
| 文件大小 | 7563字节 |
| SHA-256 | `d0d6cfdc857c1e0153bbd2b6f0d4ab42dfc38acec9b97b2f7f55c1f51ffe9fbf` |
| 条款名称 | GitHub CodeQL Terms and Conditions |

条款中的关键限制：

1. CodeQL按用户授权，不是无条件开源工具。
2. 未购买付费许可时，分析范围只包括学术研究、功能演示、OSI开源查询测试和OSI开源代码库。
3. 未经付费许可，不得在非开源代码库上使用CodeQL。
4. 条款明确说明：如果属于GitHub Advanced Security付费客户许可，则非开源代码库以及自动化分析、CI/CD相关限制不再适用。
5. 不允许通过技术方式绕过许可限制。

官方参考：

```text
https://github.com/github/codeql-cli-binaries/blob/main/LICENSE.md
https://docs.github.com/en/code-security/codeql-cli/getting-started-with-the-codeql-cli/about-the-codeql-cli
```

本地安装包中的条款是目前最直接、可审计的证据，正式许可结论应以其为准，并结合组织采购合同或授权后台记录。

### 7.3 当前授权证据检查

已检查：

| 检查项 | 结果 |
|---|---|
| `GITHUB_TOKEN`、`GHAS`、`CODEQL`等授权环境变量 | 未发现 |
| GitHub CLI `gh` | 未安装，无法查询组织许可 |
| 本地许可审批文件或授权记录 | 未发现 |
| CNB仓库内的CodeQL授权说明 | 未发现 |
| 组织确认人、授权范围和有效期 | 未提供 |

因此不能把`license_confirmed`改为`true`。仅修改配置布尔值属于伪造许可结论，不是许可确认。

### 7.4 当前配置

阶段4配置已补充以下可审计字段：

```yaml
codeql:
  enabled: true
  license_confirmed: false
  license_status: unconfirmed
  license_confirmed_by: null
  license_confirmed_at: null
  license_product: null
  license_scope: null
  license_basis: GitHub CodeQL Terms and Conditions（本地安装包LICENSE.md）
  license_valid_until: null
  license_evidence: null
  license_reviewed_at: "2026-11-25T13:49:44+08:00"
  license_reviewed_by: Codex本地自动核查
  license_terms_file: E:\proptest\tools\codeql\LICENSE.md
  license_terms_sha256: d0d6cfdc857c1e0153bbd2b6f0d4ab42dfc38acec9b97b2f7f55c1f51ffe9fbf
```

执行器新增门禁：

1. `license_confirmed: true`时，`license_status`必须为`confirmed`。
2. 必须填写确认人、确认时间、授权产品、授权范围、授权依据、有效期和授权证据。
3. 本地许可条款文件必须存在，且SHA-256一致。
4. 任一条件不满足时，REV-009记录`error`，不得执行正式CodeQL或生成G3正式证据。

### 7.5 获得授权后需要补充的内容

组织确认许可后，至少填写：

```yaml
license_confirmed: true
license_status: confirmed
license_confirmed_by: <组织授权确认人>
license_confirmed_at: <ISO8601确认时间>
license_product: <GitHub Advanced Security或组织有效授权产品>
license_scope: <覆盖的仓库、用户和扫描方式>
license_basis: <采购合同、订阅记录或授权后台依据>
license_valid_until: <有效期；永久授权需明确填写永久>
license_evidence: <可审计证据路径或受控记录编号>
```

同时保留：

- 授权证据文件或受控系统记录编号。
- 授权覆盖`prop_new`私有仓库和本地Windows CodeQL扫描方式。
- 授权有效期和到期复审时间。
- 若组织采购的是GitHub Code Security，应以采购记录和官方授权后台为准，不能仅凭产品名称推断。

若无法取得许可，建议改用已确认可用的Semgrep、CodeRabbit/CNB CodeBuddy人工评审和F4测试证据，不应通过本地安装绕过CodeQL许可。
