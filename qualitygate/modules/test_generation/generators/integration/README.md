# Integration 集成测试生成器

当前支持 `java-spring-junit5`，生成 `@SpringBootTest` JUnit 5 测试类。项目 Profile 可声明 package、类名、imports 和依赖注入字段；case 的 `arrange`、`act`、`assert` 是原样嵌入的 Java 代码。

完整提供三段代码时生成可执行测试方法；任一段缺失时生成 `@Disabled` 方法骨架并在报告标记待补充。必须在 `project_conventions`/Profile 中说明容器、fixture、事务、外部依赖替身、DB 隔离和清理约定；本生成器不猜测这些策略，不运行测试，也不修改业务源码。
