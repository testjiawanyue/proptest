-- F4 只读数据库身份探测模板。
-- 仅执行 SELECT 和 SHOW；不得在此模板中加入 DDL、DML、锁表或业务数据导出。
-- 连接信息通过 QF_ORDER_DB_READONLY_DSN 的外部引注入，不在质量仓库保存密码。

SELECT CURRENT_USER() AS current_user,
       DATABASE() AS current_schema,
       VERSION() AS mysql_version,
       @@read_only AS server_read_only;

-- 人工核对结果：应只看到目标库的 SELECT 权限，不得出现 INSERT、UPDATE、
-- DELETE、CREATE、DROP、ALTER、INDEX、REFERENCES 等写权限。
SHOW GRANTS;

SELECT grantee, table_schema, privilege_type
FROM information_schema.schema_privileges
WHERE table_schema = DATABASE()
ORDER BY grantee, privilege_type;

SELECT grantee, table_schema, table_name, privilege_type
FROM information_schema.table_privileges
WHERE table_schema = DATABASE()
ORDER BY grantee, table_name, privilege_type;
