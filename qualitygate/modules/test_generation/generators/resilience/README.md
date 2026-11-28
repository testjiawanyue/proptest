# Resilience 韧性/非功能测试生成器

当前支持 Node `node:test`，从显式 Arrange/Act/Assert 代码生成幂等、重复提交、并发、超时或故障恢复场景。Profile 必须显式声明安全对象：`safety.environment`、`production: false`、`data_isolated: true`、`cleanup`。满足安全条件且场景有完整 arrange/act/assert 时才生成启用测试，并在 `finally` 执行清理。

安全条件或断言缺失时只能生成 `test.skip` 并标记待补充。故障注入点、并发时序、超时值和最终状态 Oracle 必须由项目明确提供。生成器不执行注入、不连接环境；调用方必须先确认目标绝非生产环境。
