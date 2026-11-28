# 技术栈 Profile

Profile 描述测试框架、输出位置和框架专用字段。可在请求 JSON 中内联 `profile`，也可通过 `--profile` 传入此目录或项目自有的 JSON；内联字段优先覆盖外部 profile。

内置文件只是通用示例，使用前必须复制到项目侧并修改目标类/模块、包名和输出路径。Profile 不包含业务预期，业务断言仍来自请求中的结构化用例。

可用 Profile 还包括 Contract Node Fetch、Integration Spring JUnit 5、E2E Playwright 和 Resilience Node `node:test`。Resilience 必须设置非生产环境、隔离数据和清理代码；只用于结构参考，不能未经确认直接运行。
