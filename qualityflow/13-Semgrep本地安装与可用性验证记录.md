# Semgrep本地安装与可用性验证记录

> 验证日期：2026-11-25
> 验证状态：Semgrep 1.187.0已安装；阶段3适配器端到端验证通过
> 变更边界：仅安装本地工具、修改`qualityflow`工具链配置和适配器，不修改`prop_new`业务源码

## 1. 结论

Semgrep已在Windows本地完成隔离安装，可以用于订单管理模块F2/G2阶段3的PR提交前静态检查。

已验证：

1. Semgrep CLI可在PowerShell和`qualityflow`子进程中执行。
2. 版本固定为`1.187.0`，与阶段3配置中的`expected_version`一致。
3. `p/java`规则包可下载并执行，实际加载60条Java规则。
4. `p/javascript`规则包可下载并解析；单独扫描可加载68条JavaScript规则。
5. 使用已知SQL注入样例能够实际命中规则。
6. 适配器可生成命令日志、原始JSON、归一化发现和SARIF 2.1.0。
7. 当实际版本与配置不一致时，SEC-002必须记录`error`，不得放行。

## 2. 安装组件

| 组件 | 版本/路径 | 验证结果 |
|---|---|---|
| 基础Python | `C:\Users\duliang\AppData\Local\Programs\Python\Python311\python.exe`，3.11.4 | 可用 |
| 独立虚拟环境 | `E:\proptest\tools\semgrep-venv` | 已创建 |
| Semgrep | `1.187.0` | 已安装 |
| Semgrep入口 | `E:\proptest\tools\semgrep-venv\Scripts\semgrep.exe` | 可执行 |
| Semgrep入口SHA-256 | `e4c6e661752ce3ca9476692da327a18522a9d99d29f9c74494486dad99f04d81` | 已记录 |
| 环境锁定 | `E:\proptest\tools\semgrep-smoke-test\pip-freeze.txt` | 已生成 |

安装方式：

```powershell
C:\Users\duliang\AppData\Local\Programs\Python\Python311\python.exe `
  -m venv E:\proptest\tools\semgrep-venv

E:\proptest\tools\semgrep-venv\Scripts\python.exe `
  -m pip install semgrep==1.187.0
```

首次直接使用`uv tool install`时，`uv`选择了LibreOffice内置Python，无法创建有效虚拟环境。最终改为独立Python 3.11虚拟环境，避免全局依赖污染，并固定完整依赖清单。

## 3. 冒烟验证

### 3.1 版本

执行：

```powershell
E:\proptest\tools\semgrep-venv\Scripts\semgrep.exe --version
```

结果：

```text
1.187.0
```

### 3.2 规则包

| 规则包 | 验证结果 | 说明 |
|---|---|---|
| `p/java` | 通过 | 加载60条Java规则 |
| `p/javascript` | 通过 | 单独扫描加载68条JavaScript规则；组合扫描时总规则集可解析 |
| 网络与规则错误 | 无 | JSON结果中的`errors`为空 |
| 指标上传 | 关闭 | 固定使用`--metrics=off` |

规则元数据包含：

```text
license: Semgrep Rules License v1.0
```

该信息由规则包自身提供。组织在正式推广前仍应按内部开源合规流程审查外部规则包使用范围。

### 3.3 已知问题检出

独立Java样例故意拼接SQL：

```java
statement.executeQuery("SELECT * FROM users WHERE id = " + userInput);
```

实际命中：

| 项目 | 结果 |
|---|---|
| 规则 | `java.lang.security.audit.formatted-sql-string.formatted-sql-string` |
| 严重级别 | `ERROR` |
| CWE | `CWE-89: SQL Injection` |
| 发现数 | 1 |
| 扫描版本 | `1.187.0` |

该结果证明Semgrep不仅能启动，还能加载真实安全规则并产生可处置发现。

## 4. 阶段3适配器端到端验证

验证脚本：

```text
E:\proptest\tools\semgrep-smoke-test\run_adapter_smoke.py
```

脚本读取正式阶段3配置，并直接调用：

```text
E:\proptest\qualityflow\adapters\f2_pr_selfcheck\semgrep_adapter.py
```

使用与订单阶段3一致的参数形式：

```text
semgrep.exe scan --json --metrics=off --config p/java --config p/javascript <changed-file>
```

实际结果：

| 项目 | 结果 |
|---|---|
| 适配器状态 | `failed` |
| 原因 | 样例命中1个ERROR级发现，预期阻断 |
| 发现数 | 1 |
| 规则 | `java.lang.security.audit.formatted-sql-string.formatted-sql-string` |
| 命令退出码 | 0 |
| JSON解析 | 成功 |
| SARIF版本 | 2.1.0 |

证据文件：

| 证据 | 路径 | SHA-256 |
|---|---|---|
| 命令日志 | `E:\proptest\tools\semgrep-smoke-test\adapter-run\raw\semgrep-command.log` | `2c27871ad15a6855cd7e73568668bc6859fdaffdba80207f3d01700bc97e64b3` |
| 原始JSON | `E:\proptest\tools\semgrep-smoke-test\adapter-run\raw\semgrep.json` | `0b17ebce4da80dba0b4c0a48e5554acf72d188027ee8d241f118e578900ba409` |
| SARIF | `E:\proptest\tools\semgrep-smoke-test\adapter-run\raw\semgrep.sarif` | `f52cae9fc3dfff404f551e087729853e9ad047b965a96fd01961cfc2b3df05a3` |
| 完整适配器结果 | `E:\proptest\tools\semgrep-smoke-test\adapter-run\adapter-result.json` | 以文件实际值为准 |

> 重跑冒烟脚本会更新时间戳和部分证据哈希，校验时应以`adapter-result.json`中记录的最新值为准。

## 5. 配置与适配器变更

阶段3配置已改为绝对路径并锁定版本：

```yaml
toolchain:
  semgrep: E:\proptest\tools\semgrep-venv\Scripts\semgrep.exe

semgrep:
  executable: E:\proptest\tools\semgrep-venv\Scripts\semgrep.exe
  expected_version: 1.187.0
  timeout_sec: 900
  configs:
    - p/java
    - p/javascript
```

同时完成以下加固：

1. Semgrep JSON中的实际版本必须与`expected_version`一致，否则SEC-002记录`error`。
2. Semgrep命令日志纳入SEC-002证据，便于审计参数、退出码和输出。
3. SARIF工具版本使用Semgrep实际版本，不再写`unknown`。
4. 子进程启动前移除宿主Python的`PYTHONHOME`、`PYTHONPATH`和`__PYVENV_LAUNCHER__`，避免LibreOffice Python污染Semgrep独立虚拟环境。
5. 保留`--metrics=off`，默认不上传扫描指标。

## 6. 可重复验证方法

```powershell
# 校验版本
E:\proptest\tools\semgrep-venv\Scripts\semgrep.exe --version

# 执行适配器端到端样例
python E:\proptest\tools\semgrep-smoke-test\run_adapter_smoke.py

# 运行质量工具自身回归测试
python -m unittest discover -s E:\proptest\qualityflow\tests -v

# 校验配置
python E:\proptest\qualityflow\tools\qualityflow.py validate-config
```

判定口径：

- 样例命中1个ERROR级发现且证据完整：验证通过。
- 版本不是`1.187.0`：验证失败。
- 规则加载失败、JSON不可解析或命令失败：SEC-002记录`error`。
- 没有订单变更文件：SEC-002记录`not_run`，不得写成通过。

## 7. 当前测试结果

```text
质量工具单元测试：29/29通过
配置校验：通过
流程：F0、F1、F2、F3、F4
门禁：G0、G1、G2、G3、G4
检查项：53
```

本次未扫描真实`prop_new`订单代码，未执行产品单元测试、API、数据库或UI验证。产品业务验证仍属于F4。
