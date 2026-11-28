# Contract 契约测试生成器

当前支持 `node-test-fetch`，根据请求中明确列出的 HTTP 方法、路径、预期状态码和响应断言，生成可运行的 Node `node:test` + Fetch API 契约测试。正式契约（OpenAPI、JSON Schema、接口文档）须作为 `requirement_sources` 或 `implementation_sources` 显式登记；生成器不会自行解析文档并推导断言。

Profile 必须配置 `framework`、`output_file`、`base_url`。每条 case 提供 `method`、`path`、`expected_status`、`assertions`；可选 `request_body` 和 `response_json`。断言代码在测试函数内使用 `response`（JSON 响应时另有 `actual`）。必要字段缺失时生成 `test.skip` 骨架并在报告中标记 `scaffolded-disabled`。

运行前由项目自行配置服务地址、鉴权和安全测试数据；生成器不启动服务、不执行测试，也不宣称契约符合。
