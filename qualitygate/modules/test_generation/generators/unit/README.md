# Unit 生成模块

已实现框架：

- `java-junit5`：生成 JUnit 5 测试类；
- `node-test`：生成 Node 原生 `node:test` 测试文件。

模块由 `validator.py` 校验 profile、需求编号映射和用例唯一性；`java_junit5.py` 与 `node_test.py` 负责代码渲染。Arrange/Act/Assert 不完整时只生成明确禁用的脚手架。
