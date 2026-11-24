# 运行结果目录

本目录保存 F0～F4 的新运行结果。

## 1. 目录规则

```text
runs/
├─ index.json
├─ index.md
└─ <change-id>/
   ├─ index.json
   ├─ index.md
   └─ <run-id>/
      ├─ run-manifest.json
      ├─ index.json
      ├─ index.md
      ├─ config-snapshot/
      ├─ evidence/
      └─ stages/
```

## 2. 当前状态

当前只有全局索引占位，尚未创建真实变更运行。

真实运行必须通过：

```powershell
python E:\proptest\qualityflow\tools\qualityflow.py init-run ...
```

禁止手工创建空的“通过”结果。

## 3. 不可变规则

- 已完成的 `result.json` 不直接覆盖；重跑创建新 `run_id`。
- 配置快照创建后不修改。
- 原始日志、截图、Trace、SQL 和文件哈希不覆盖。
- 更正通过 `amendments.json` 记录。
- 索引由工具生成，不手工修改。

## 4. 当前索引

- `index.json`：机器查询。
- `index.md`：人工总览。