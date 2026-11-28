# E2E Playwright 生成器

当前支持 `playwright-test`，生成 Playwright Test 文件。Profile 指定 `base_url`，并可声明已存在页面对象的 import/class；case 必须提供经过确认的登录/数据准备 `setup`、页面对象调用 `steps` 和关键 `assertions`，代码块按原文嵌入测试函数。

缺少任一代码块时生成 `test.skip` 骨架并标记待补充。不要将密码或真实客户数据写进请求文件。页面路径、定位器、账号、测试数据清理、Trace/截图配置由目标项目提供；生成器不猜定位器、不登录、不执行测试。
