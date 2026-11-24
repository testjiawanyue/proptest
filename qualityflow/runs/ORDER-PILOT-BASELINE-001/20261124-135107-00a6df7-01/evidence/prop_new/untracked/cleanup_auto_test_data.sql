-- ============================================================================
-- 自动化测试数据清理脚本
-- 适用：MySQL 5.7+ / PROP 业务库（prop_dev_local、prop_uat 等测试环境）
--
-- 清理口径：
--   1. 扫描所有 prop_* 业务表的文本/JSON 列，命中 LIKE '%AUTO%' 的行作为根数据；
--   2. 可选：把生产链自动化用例生成的 PTG 前缀产品也作为根数据；
--   3. 沿外键向下扩展订单行、寄送、产品、部件、质检、生产事件等子数据；
--   4. 自动保护仍被非测试数据引用的父级数据，避免删除后出现悬空外键；
--   5. 不处理 sys_*、QRTZ_*、gen_*，不重置任何业务编号序列。
--
-- 安全说明：
--   - 默认只做 dry-run，只打印计划，不删除；
--   - 正式执行前必须自行备份数据库；
--   - 正式执行需要同时设置 @auto_cleanup_approved=1；
--   - 脚本不会自动 COMMIT，执行后请核对结果，再手工 COMMIT 或 ROLLBACK；
--   - 数据库名包含 prod/prd 时默认拒绝执行，确需执行须设置
--     @auto_cleanup_allow_prod=1；
--   - 只删除数据库记录，不删除 NAS/本地上传的图片或报表文件。
--
-- 使用方式（MySQL 命令行）：
--   mysql --default-character-set=utf8mb4 -u<user> -p <database> \
--         < cleanup_auto_test_data.sql
--
--   脚本末尾默认执行 dry-run。确认清单后：
--     SET @auto_cleanup_approved = 1;
--     CALL sp_cleanup_auto_test_data(1);
--     -- 核对下面的统计结果，确认无误后：
--     COMMIT;
--     -- 如发现问题：
--     ROLLBACK;
-- ============================================================================

SET NAMES utf8mb4;
SET SESSION group_concat_max_len = 1048576;

-- 扫描标记。默认区分大小写的数据库也可能匹配到大写 AUTO，测试数据统一使用大写。
SET @auto_cleanup_marker = COALESCE(@auto_cleanup_marker, 'AUTO');

-- 是否同时清理生产链 UI 自动化生成的 PTG 前缀产品。
-- 如果库中存在人工维护的 PTG 产品，请改为 0，或先只执行 dry-run 核对。
SET @auto_cleanup_include_prod_prefix = COALESCE(@auto_cleanup_include_prod_prefix, 1);
SET @auto_cleanup_prod_prefix = COALESCE(@auto_cleanup_prod_prefix, 'PTG');

-- 可选：只清理该时间之后创建的 PTG 产品，格式 '2026-11-01 00:00:00'。
-- 留空表示不限制时间。该条件只作用于 PTG 产品，不影响 AUTO 标记数据。
SET @auto_cleanup_prod_since = NULL;

-- 默认不批准正式执行。
SET @auto_cleanup_approved = COALESCE(@auto_cleanup_approved, 0);
SET @auto_cleanup_allow_prod = COALESCE(@auto_cleanup_allow_prod, 0);

DELIMITER $$

DROP PROCEDURE IF EXISTS sp_cleanup_auto_test_data$$
CREATE PROCEDURE sp_cleanup_auto_test_data(IN p_execute TINYINT)
    SQL SECURITY INVOKER
BEGIN
    DECLARE v_db VARCHAR(64);
    DECLARE v_marker VARCHAR(64);
    DECLARE v_pattern VARCHAR(160);
    DECLARE v_include_prod TINYINT;
    DECLARE v_prod_prefix VARCHAR(32);
    DECLARE v_prod_since VARCHAR(32);

    DECLARE v_done INT DEFAULT 0;
    DECLARE v_table VARCHAR(64);
    DECLARE v_column VARCHAR(64);
    DECLARE v_pks VARCHAR(255);
    DECLARE v_pk_expr LONGTEXT;
    DECLARE v_pk_expr_alias LONGTEXT;

    DECLARE v_child_table VARCHAR(64);
    DECLARE v_parent_table VARCHAR(64);
    DECLARE v_join_condition LONGTEXT;
    DECLARE v_child_pks VARCHAR(255);
    DECLARE v_parent_pks VARCHAR(255);
    DECLARE v_child_cols VARCHAR(255);
    DECLARE v_parent_first_pk VARCHAR(64);
    DECLARE v_child_pk_expr LONGTEXT;
    DECLARE v_parent_pk_expr LONGTEXT;
    DECLARE v_child_not_null LONGTEXT;

    DECLARE v_changed INT DEFAULT 0;
    DECLARE v_round INT DEFAULT 0;
    DECLARE v_affected BIGINT DEFAULT 0;
    DECLARE v_total BIGINT DEFAULT 0;
    DECLARE v_table_count INT DEFAULT 0;
    DECLARE v_planned_rows BIGINT DEFAULT 0;
    DECLARE v_orphan_count BIGINT DEFAULT 0;
    DECLARE v_sql LONGTEXT;

    DECLARE cur_columns CURSOR FOR
        SELECT table_name, column_name, pk_cols FROM tmp_auto_columns;
    DECLARE cur_fks CURSOR FOR
        SELECT child_table, parent_table, join_condition, child_pk_cols, parent_pk_cols,
               child_cols, parent_first_pk
          FROM tmp_auto_fks;
    DECLARE cur_tables CURSOR FOR
        SELECT d.table_name, p.pk_cols
          FROM (SELECT DISTINCT table_name FROM tmp_auto_delete) d
          JOIN tmp_auto_pks p ON p.table_name = d.table_name;
    DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        SET SESSION FOREIGN_KEY_CHECKS = 1;
        ROLLBACK;
        RESIGNAL;
    END;

    SET v_db = DATABASE();

    IF v_db IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '未选择数据库，已中止';
    END IF;

    IF p_execute IS NULL OR p_execute NOT IN (0, 1) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '参数 p_execute 只能为 0（dry-run）或 1（执行）';
    END IF;

    IF (LOWER(v_db) LIKE '%prod%' OR LOWER(v_db) LIKE '%prd%')
       AND COALESCE(@auto_cleanup_allow_prod, 0) <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '检测到生产库名称，已中止；如确认是测试环境，请设置 @auto_cleanup_allow_prod=1';
    END IF;

    IF p_execute = 1 AND COALESCE(@auto_cleanup_approved, 0) <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '正式执行需要先设置 @auto_cleanup_approved=1';
    END IF;

    SET v_marker = COALESCE(@auto_cleanup_marker, 'AUTO');
    SET v_pattern = CONCAT('%', v_marker, '%');
    SET v_include_prod = COALESCE(@auto_cleanup_include_prod_prefix, 1);
    SET v_prod_prefix = COALESCE(@auto_cleanup_prod_prefix, 'PTG');
    SET v_prod_since = NULLIF(TRIM(COALESCE(@auto_cleanup_prod_since, '')), '');

    -- ------------------------------------------------------------------------
    -- 元数据：主键、可扫描文本列、PROP 表之间的外键
    -- ------------------------------------------------------------------------
    DROP TEMPORARY TABLE IF EXISTS tmp_auto_pks;
    DROP TEMPORARY TABLE IF EXISTS tmp_auto_pks_child;
    DROP TEMPORARY TABLE IF EXISTS tmp_auto_pks_parent;
    DROP TEMPORARY TABLE IF EXISTS tmp_auto_columns;
    DROP TEMPORARY TABLE IF EXISTS tmp_auto_fks;
    DROP TEMPORARY TABLE IF EXISTS tmp_auto_delete;
    DROP TEMPORARY TABLE IF EXISTS tmp_auto_delete_child;
    DROP TEMPORARY TABLE IF EXISTS tmp_auto_keep;
    DROP TEMPORARY TABLE IF EXISTS tmp_auto_stage;
    DROP TEMPORARY TABLE IF EXISTS tmp_auto_orphans;

    CREATE TEMPORARY TABLE tmp_auto_pks (
        table_name VARCHAR(64) NOT NULL,
        pk_cols VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
        PRIMARY KEY (table_name)
    ) ENGINE=InnoDB;

    INSERT INTO tmp_auto_pks (table_name, pk_cols)
    SELECT k.TABLE_NAME,
           GROUP_CONCAT(k.COLUMN_NAME ORDER BY k.ORDINAL_POSITION SEPARATOR ',')
      FROM information_schema.KEY_COLUMN_USAGE k
     WHERE k.TABLE_SCHEMA = v_db
       AND k.CONSTRAINT_NAME = 'PRIMARY'
       AND k.TABLE_NAME LIKE 'prop!_%' ESCAPE '!'
     GROUP BY k.TABLE_NAME;

    -- MySQL 不允许在一条语句中多次打开同一个临时表，这里复制两份供外键元数据连接使用。
    CREATE TEMPORARY TABLE tmp_auto_pks_child (
        table_name VARCHAR(64) NOT NULL,
        pk_cols VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
        PRIMARY KEY (table_name)
    ) ENGINE=InnoDB;
    INSERT INTO tmp_auto_pks_child (table_name, pk_cols)
    SELECT table_name, pk_cols FROM tmp_auto_pks;

    CREATE TEMPORARY TABLE tmp_auto_pks_parent (
        table_name VARCHAR(64) NOT NULL,
        pk_cols VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
        PRIMARY KEY (table_name)
    ) ENGINE=InnoDB;
    INSERT INTO tmp_auto_pks_parent (table_name, pk_cols)
    SELECT table_name, pk_cols FROM tmp_auto_pks;

    CREATE TEMPORARY TABLE tmp_auto_columns (
        table_name VARCHAR(64) NOT NULL,
        column_name VARCHAR(64) NOT NULL,
        pk_cols VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
        PRIMARY KEY (table_name, column_name)
    ) ENGINE=InnoDB;

    INSERT INTO tmp_auto_columns (table_name, column_name, pk_cols)
    SELECT c.TABLE_NAME, c.COLUMN_NAME, p.pk_cols
      FROM information_schema.COLUMNS c
      JOIN tmp_auto_pks p ON p.table_name = c.TABLE_NAME
     WHERE c.TABLE_SCHEMA = v_db
       AND c.TABLE_NAME LIKE 'prop!_%' ESCAPE '!'
       AND c.DATA_TYPE IN ('char', 'varchar', 'tinytext', 'text', 'mediumtext', 'longtext', 'json');

    CREATE TEMPORARY TABLE tmp_auto_fks (
        constraint_name VARCHAR(64) NOT NULL,
        child_table VARCHAR(64) NOT NULL,
        parent_table VARCHAR(64) NOT NULL,
        join_condition LONGTEXT NOT NULL,
        child_pk_cols VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
        parent_pk_cols VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
        child_cols VARCHAR(255) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
        parent_first_pk VARCHAR(64) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
        PRIMARY KEY (child_table, parent_table, constraint_name)
    ) ENGINE=InnoDB;

    INSERT INTO tmp_auto_fks (constraint_name, child_table, parent_table, join_condition, child_pk_cols, parent_pk_cols,
                              child_cols, parent_first_pk)
    SELECT k.CONSTRAINT_NAME,
           k.TABLE_NAME,
           k.REFERENCED_TABLE_NAME,
           GROUP_CONCAT(CONCAT('c.`', k.COLUMN_NAME, '` = p.`', k.REFERENCED_COLUMN_NAME, '`')
                        ORDER BY k.ORDINAL_POSITION SEPARATOR ' AND '),
           cp.pk_cols,
           pp.pk_cols,
           GROUP_CONCAT(k.COLUMN_NAME ORDER BY k.ORDINAL_POSITION SEPARATOR ','),
           SUBSTRING_INDEX(pp.pk_cols, ',', 1)
      FROM information_schema.KEY_COLUMN_USAGE k
      JOIN tmp_auto_pks_child cp ON cp.table_name = k.TABLE_NAME
      JOIN tmp_auto_pks_parent pp ON pp.table_name = k.REFERENCED_TABLE_NAME
     WHERE k.TABLE_SCHEMA = v_db
       AND k.REFERENCED_TABLE_NAME IS NOT NULL
       AND k.TABLE_NAME LIKE 'prop!_%' ESCAPE '!'
       AND k.REFERENCED_TABLE_NAME LIKE 'prop!_%' ESCAPE '!'
     GROUP BY k.CONSTRAINT_NAME, k.TABLE_NAME, k.REFERENCED_TABLE_NAME, cp.pk_cols, pp.pk_cols;

    CREATE TEMPORARY TABLE tmp_auto_delete (
        table_name VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        pk_values VARBINARY(1024) NOT NULL,
        PRIMARY KEY (table_name, pk_values)
    ) ENGINE=InnoDB;

    CREATE TEMPORARY TABLE tmp_auto_keep (
        table_name VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        pk_values VARBINARY(1024) NOT NULL,
        PRIMARY KEY (table_name, pk_values)
    ) ENGINE=InnoDB;

    -- 保护判断需要同时查看“父行是否在删除集”和“子行是否在删除集”，
    -- MySQL 不允许同一临时表在同一语句中出现两次，因此保留一份删除集副本。
    CREATE TEMPORARY TABLE tmp_auto_delete_child (
        table_name VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        pk_values VARBINARY(1024) NOT NULL,
        PRIMARY KEY (table_name, pk_values)
    ) ENGINE=InnoDB;

    -- 临时表在同一语句中既读又写会被 MySQL 拒绝，用 stage 承接候选行后再合并。
    CREATE TEMPORARY TABLE tmp_auto_stage (
        table_name VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        pk_values VARBINARY(1024) NOT NULL,
        PRIMARY KEY (table_name, pk_values)
    ) ENGINE=InnoDB;

    CREATE TEMPORARY TABLE tmp_auto_orphans (
        orphan_id BIGINT NOT NULL AUTO_INCREMENT,
        child_table VARCHAR(64) NOT NULL,
        parent_table VARCHAR(64) NOT NULL,
        orphan_count BIGINT NOT NULL,
        PRIMARY KEY (orphan_id)
    ) ENGINE=MEMORY;

    -- ------------------------------------------------------------------------
    -- 1. 扫描所有 PROP 文本列中的 AUTO 标记，登记主键
    -- ------------------------------------------------------------------------
    IF v_marker <> '' THEN
        SET v_done = 0;
        OPEN cur_columns;
        columns_loop: LOOP
            FETCH cur_columns INTO v_table, v_column, v_pks;
            IF v_done = 1 THEN
                LEAVE columns_loop;
            END IF;

            SET v_pk_expr = CONCAT('CONCAT_WS(CHAR(31), `', REPLACE(v_pks, ',', '`, `'), '`)');
            SET @auto_sql = CONCAT(
                'INSERT IGNORE INTO tmp_auto_delete (table_name, pk_values) ',
                'SELECT ', QUOTE(v_table), ', ', v_pk_expr,
                ' FROM `', v_table, '` ',
                'WHERE CAST(`', v_column, '` AS CHAR) LIKE ', QUOTE(v_pattern)
            );
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            DEALLOCATE PREPARE auto_stmt;
        END LOOP;
        CLOSE cur_columns;
    END IF;

    -- 部件资料主表自身没有 AUTO 列：当它的全部版本都是测试资料时，把主表也纳入清理。
    -- 若同一资料下还有非测试版本，则保留主表，并由后续保护逻辑保留测试版本，避免误删。
    IF v_marker <> '' THEN
        SET v_pks = (SELECT pk_cols FROM tmp_auto_pks WHERE table_name = 'prop_part_profile');
        IF v_pks IS NOT NULL THEN
            SET v_pk_expr_alias = CONCAT('CONCAT_WS(CHAR(31), p.`', REPLACE(v_pks, ',', '`, p.`'), '`)');
            SET @auto_sql = CONCAT(
                'INSERT IGNORE INTO tmp_auto_delete (table_name, pk_values) ',
                'SELECT ''prop_part_profile'', ', v_pk_expr_alias,
                ' FROM prop_part_profile p ',
                'WHERE EXISTS (SELECT 1 FROM prop_part_profile_version v WHERE v.profile_id = p.profile_id) ',
                '  AND NOT EXISTS (',
                '      SELECT 1 FROM prop_part_profile_version v ',
                '       WHERE v.profile_id = p.profile_id ',
                '         AND NOT (CAST(v.part_name AS CHAR) LIKE ', QUOTE(v_pattern),
                '              OR CAST(v.specification AS CHAR) LIKE ', QUOTE(v_pattern),
                '              OR CAST(v.manufacturer AS CHAR) LIKE ', QUOTE(v_pattern), ')',
                '  )'
            );
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            DEALLOCATE PREPARE auto_stmt;
        END IF;
    END IF;

    -- ------------------------------------------------------------------------
    -- 2. 可选：生产链自动化用例生成的 PTG 产品
    -- ------------------------------------------------------------------------
    IF v_include_prod = 1 AND v_prod_prefix <> '' THEN
        SET v_pks = (SELECT pk_cols FROM tmp_auto_pks WHERE table_name = 'prop_product');
        IF v_pks IS NOT NULL THEN
            SET v_pk_expr_alias = CONCAT('CONCAT_WS(CHAR(31), p.`', REPLACE(v_pks, ',', '`, p.`'), '`)');
            SET @auto_sql = CONCAT(
                'INSERT IGNORE INTO tmp_auto_delete (table_name, pk_values) ',
                'SELECT ''prop_product'', ', v_pk_expr_alias,
                ' FROM prop_product p ',
                'WHERE (p.manufacturing_no LIKE ', QUOTE(CONCAT(v_prod_prefix, '%')),
                '    OR p.active_manufacturing_no LIKE ', QUOTE(CONCAT(v_prod_prefix, '%')),
                '    OR p.m_no LIKE ', QUOTE(CONCAT(v_prod_prefix, '%')), ')'
            );
            IF v_prod_since IS NOT NULL THEN
                SET @auto_sql = CONCAT(@auto_sql, ' AND p.create_time >= ', QUOTE(v_prod_since));
            END IF;
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            DEALLOCATE PREPARE auto_stmt;
        END IF;
    END IF;

    -- ------------------------------------------------------------------------
    -- 3. 沿外键向下扩展全部后代数据
    -- ------------------------------------------------------------------------
    SET v_round = 0;
    REPEAT
        SET v_changed = 0;
        SET v_done = 0;
        OPEN cur_fks;
        fk_closure_loop: LOOP
            FETCH cur_fks INTO v_child_table, v_parent_table, v_join_condition, v_child_pks, v_parent_pks,
                               v_child_cols, v_parent_first_pk;
            IF v_done = 1 THEN
                LEAVE fk_closure_loop;
            END IF;

            SET v_child_pk_expr = CONCAT('CONCAT_WS(CHAR(31), c.`', REPLACE(v_child_pks, ',', '`, c.`'), '`)');
            SET v_parent_pk_expr = CONCAT('CONCAT_WS(CHAR(31), p.`', REPLACE(v_parent_pks, ',', '`, p.`'), '`)');
            DELETE FROM tmp_auto_stage;
            SET @auto_sql = CONCAT(
                'INSERT IGNORE INTO tmp_auto_stage (table_name, pk_values) ',
                'SELECT DISTINCT ', QUOTE(v_child_table), ', ', v_child_pk_expr,
                ' FROM `', v_parent_table, '` p ',
                ' JOIN `', v_child_table, '` c ON ', v_join_condition,
                ' JOIN tmp_auto_delete d ON d.table_name = ', QUOTE(v_parent_table),
                '                      AND d.pk_values = ', v_parent_pk_expr
            );
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            DEALLOCATE PREPARE auto_stmt;
            INSERT IGNORE INTO tmp_auto_delete (table_name, pk_values)
            SELECT table_name, pk_values FROM tmp_auto_stage;
            SET v_changed = v_changed + ROW_COUNT();
        END LOOP;
        CLOSE cur_fks;

        -- 数字编号的部件本身没有 AUTO 标记，但被测试产品绑定/入库项/生产事件引用时
        -- 同样属于测试数据。这里把它们补录为根，再由下一轮外键闭包扩展其子数据。
        SET v_pks = (SELECT pk_cols FROM tmp_auto_pks WHERE table_name = 'prop_part_item');
        IF v_pks IS NOT NULL THEN
            SET v_pk_expr_alias = CONCAT('CONCAT_WS(CHAR(31), i.`', REPLACE(v_pks, ',', '`, i.`'), '`)');

            DELETE FROM tmp_auto_stage;
            SET @auto_sql = CONCAT(
                'INSERT IGNORE INTO tmp_auto_stage (table_name, pk_values) ',
                'SELECT DISTINCT ''prop_part_item'', ', v_pk_expr_alias,
                ' FROM prop_product_binding b ',
                ' JOIN tmp_auto_delete d ON d.table_name = ''prop_product_binding''',
                '                      AND d.pk_values = CONCAT_WS(CHAR(31), b.`binding_id`) ',
                ' JOIN prop_part_item i ON i.part_id = b.part_id'
            );
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            DEALLOCATE PREPARE auto_stmt;
            INSERT IGNORE INTO tmp_auto_delete (table_name, pk_values)
            SELECT table_name, pk_values FROM tmp_auto_stage;
            SET v_changed = v_changed + ROW_COUNT();

            DELETE FROM tmp_auto_stage;
            SET @auto_sql = CONCAT(
                'INSERT IGNORE INTO tmp_auto_stage (table_name, pk_values) ',
                'SELECT DISTINCT ''prop_part_item'', ', v_pk_expr_alias,
                ' FROM prop_intake_item it ',
                ' JOIN tmp_auto_delete d ON d.table_name = ''prop_intake_item''',
                '                      AND d.pk_values = CONCAT_WS(CHAR(31), it.`intake_item_id`) ',
                ' JOIN prop_part_item i ON i.part_id = it.part_id'
            );
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            DEALLOCATE PREPARE auto_stmt;
            INSERT IGNORE INTO tmp_auto_delete (table_name, pk_values)
            SELECT table_name, pk_values FROM tmp_auto_stage;
            SET v_changed = v_changed + ROW_COUNT();

            DELETE FROM tmp_auto_stage;
            SET @auto_sql = CONCAT(
                'INSERT IGNORE INTO tmp_auto_stage (table_name, pk_values) ',
                'SELECT DISTINCT ''prop_part_item'', ', v_pk_expr_alias,
                ' FROM prop_production_event e ',
                ' JOIN tmp_auto_delete d ON d.table_name = ''prop_production_event''',
                '                      AND d.pk_values = CONCAT_WS(CHAR(31), e.`event_id`) ',
                ' JOIN prop_part_item i ON i.part_id IN (e.part_id, e.related_part_id)'
            );
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            DEALLOCATE PREPARE auto_stmt;
            INSERT IGNORE INTO tmp_auto_delete (table_name, pk_values)
            SELECT table_name, pk_values FROM tmp_auto_stage;
            SET v_changed = v_changed + ROW_COUNT();
        END IF;

        SET v_round = v_round + 1;
    UNTIL v_changed = 0 OR v_round >= 100 END REPEAT;

    INSERT INTO tmp_auto_delete_child (table_name, pk_values)
    SELECT table_name, pk_values FROM tmp_auto_delete;

    -- ------------------------------------------------------------------------
    -- 4. 保护仍被非测试数据引用的行，并向上保护其全部父级
    -- ------------------------------------------------------------------------
    SET v_round = 0;
    REPEAT
        SET v_changed = 0;
        SET v_done = 0;
        OPEN cur_fks;
        fk_protect_loop: LOOP
            FETCH cur_fks INTO v_child_table, v_parent_table, v_join_condition, v_child_pks, v_parent_pks,
                               v_child_cols, v_parent_first_pk;
            IF v_done = 1 THEN
                LEAVE fk_protect_loop;
            END IF;

            SET v_child_pk_expr = CONCAT('CONCAT_WS(CHAR(31), c.`', REPLACE(v_child_pks, ',', '`, c.`'), '`)');
            SET v_parent_pk_expr = CONCAT('CONCAT_WS(CHAR(31), p.`', REPLACE(v_parent_pks, ',', '`, p.`'), '`)');
            DELETE FROM tmp_auto_stage;
            SET @auto_sql = CONCAT(
                'INSERT IGNORE INTO tmp_auto_stage (table_name, pk_values) ',
                'SELECT DISTINCT ', QUOTE(v_parent_table), ', ', v_parent_pk_expr,
                ' FROM `', v_parent_table, '` p ',
                ' JOIN `', v_child_table, '` c ON ', v_join_condition,
                ' JOIN tmp_auto_delete dp ON dp.table_name = ', QUOTE(v_parent_table),
                '                       AND dp.pk_values = ', v_parent_pk_expr,
                ' LEFT JOIN tmp_auto_delete_child dc ON dc.table_name = ', QUOTE(v_child_table),
                '                            AND dc.pk_values = ', v_child_pk_expr,
                ' WHERE dc.pk_values IS NULL'
            );
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            DEALLOCATE PREPARE auto_stmt;
            INSERT IGNORE INTO tmp_auto_keep (table_name, pk_values)
            SELECT table_name, pk_values FROM tmp_auto_stage;
            SET v_changed = v_changed + ROW_COUNT();
        END LOOP;
        CLOSE cur_fks;
        SET v_round = v_round + 1;
    UNTIL v_changed = 0 OR v_round >= 100 END REPEAT;

    -- 被保护行的父级也必须保留，否则删除父级仍会破坏外键。
    SET v_round = 0;
    REPEAT
        SET v_changed = 0;
        SET v_done = 0;
        OPEN cur_fks;
        fk_keep_parent_loop: LOOP
            FETCH cur_fks INTO v_child_table, v_parent_table, v_join_condition, v_child_pks, v_parent_pks,
                               v_child_cols, v_parent_first_pk;
            IF v_done = 1 THEN
                LEAVE fk_keep_parent_loop;
            END IF;

            SET v_child_pk_expr = CONCAT('CONCAT_WS(CHAR(31), c.`', REPLACE(v_child_pks, ',', '`, c.`'), '`)');
            SET v_parent_pk_expr = CONCAT('CONCAT_WS(CHAR(31), p.`', REPLACE(v_parent_pks, ',', '`, p.`'), '`)');
            DELETE FROM tmp_auto_stage;
            SET @auto_sql = CONCAT(
                'INSERT IGNORE INTO tmp_auto_stage (table_name, pk_values) ',
                'SELECT DISTINCT ', QUOTE(v_parent_table), ', ', v_parent_pk_expr,
                ' FROM `', v_parent_table, '` p ',
                ' JOIN `', v_child_table, '` c ON ', v_join_condition,
                ' JOIN tmp_auto_keep kc ON kc.table_name = ', QUOTE(v_child_table),
                '                     AND kc.pk_values = ', v_child_pk_expr,
                ' JOIN tmp_auto_delete dp ON dp.table_name = ', QUOTE(v_parent_table),
                '                       AND dp.pk_values = ', v_parent_pk_expr
            );
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            DEALLOCATE PREPARE auto_stmt;
            INSERT IGNORE INTO tmp_auto_keep (table_name, pk_values)
            SELECT table_name, pk_values FROM tmp_auto_stage;
            SET v_changed = v_changed + ROW_COUNT();
        END LOOP;
        CLOSE cur_fks;
        SET v_round = v_round + 1;
    UNTIL v_changed = 0 OR v_round >= 100 END REPEAT;

    DELETE d FROM tmp_auto_delete d
      JOIN tmp_auto_keep k ON k.table_name = d.table_name AND k.pk_values = d.pk_values;

    -- ------------------------------------------------------------------------
    -- 5. 执行删除（不自动提交）
    -- ------------------------------------------------------------------------
    IF p_execute = 1 THEN
        START TRANSACTION;
        SET SESSION FOREIGN_KEY_CHECKS = 0;

        SET v_done = 0;
        OPEN cur_tables;
        delete_loop: LOOP
            FETCH cur_tables INTO v_table, v_pks;
            IF v_done = 1 THEN
                LEAVE delete_loop;
            END IF;

            SET v_pk_expr = CONCAT('CONCAT_WS(CHAR(31), t.`', REPLACE(v_pks, ',', '`, t.`'), '`)');
            SET @auto_sql = CONCAT(
                'DELETE t FROM `', v_table, '` t ',
                ' JOIN tmp_auto_delete d ON d.table_name = ', QUOTE(v_table),
                '                      AND d.pk_values = ', v_pk_expr
            );
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            SET v_affected = ROW_COUNT();
            SET v_total = v_total + v_affected;
            DEALLOCATE PREPARE auto_stmt;
        END LOOP;
        CLOSE cur_tables;

        SET SESSION FOREIGN_KEY_CHECKS = 1;

        -- 禁用外键检查执行删除后，逐条外键核对是否产生孤儿行。
        DELETE FROM tmp_auto_orphans;
        SET v_done = 0;
        OPEN cur_fks;
        fk_orphan_loop: LOOP
            FETCH cur_fks INTO v_child_table, v_parent_table, v_join_condition, v_child_pks, v_parent_pks,
                               v_child_cols, v_parent_first_pk;
            IF v_done = 1 THEN
                LEAVE fk_orphan_loop;
            END IF;

            SET v_child_not_null = CONCAT('c.`', REPLACE(v_child_cols, ',', '` IS NOT NULL AND c.`'), '` IS NOT NULL');
            SET @auto_sql = CONCAT(
                'INSERT INTO tmp_auto_orphans (child_table, parent_table, orphan_count) ',
                'SELECT ', QUOTE(v_child_table), ', ', QUOTE(v_parent_table), ', COUNT(*) ',
                ' FROM `', v_parent_table, '` p ',
                ' RIGHT JOIN `', v_child_table, '` c ON ', v_join_condition,
                ' WHERE p.`', v_parent_first_pk, '` IS NULL AND ', v_child_not_null
            );
            PREPARE auto_stmt FROM @auto_sql;
            EXECUTE auto_stmt;
            DEALLOCATE PREPARE auto_stmt;
        END LOOP;
        CLOSE cur_fks;

        SET v_orphan_count = (SELECT COALESCE(SUM(orphan_count), 0) FROM tmp_auto_orphans);
        IF v_orphan_count > 0 THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '清理后发现悬空外键，已回滚；请查询 tmp_auto_orphans 定位';
        END IF;
    END IF;

    -- ------------------------------------------------------------------------
    -- 6. 输出计划/结果
    -- ------------------------------------------------------------------------
    SELECT 'auto_cleanup_plan' AS section,
           table_name,
           COUNT(*) AS row_count
      FROM tmp_auto_delete
     GROUP BY table_name
     ORDER BY row_count DESC, table_name;

    SELECT 'auto_cleanup_keep' AS section,
           table_name,
           COUNT(*) AS kept_row_count
      FROM tmp_auto_keep
     GROUP BY table_name
     ORDER BY kept_row_count DESC, table_name;

    SET v_table_count = (SELECT COUNT(DISTINCT table_name) FROM tmp_auto_delete);
    SET v_planned_rows = (SELECT COUNT(*) FROM tmp_auto_delete);

    SELECT 'auto_cleanup_summary' AS section,
           IF(p_execute = 1, 'executed_not_committed', 'dry_run') AS mode,
           v_table_count AS table_count,
           v_planned_rows AS planned_rows,
           v_total AS deleted_rows,
           v_orphan_count AS orphan_rows;

    IF p_execute = 1 THEN
        SELECT 'auto_cleanup_next' AS section,
               '核对无误后执行 COMMIT；发现问题请执行 ROLLBACK' AS action;
    ELSE
        SELECT 'auto_cleanup_next' AS section,
               '确认清单后设置 @auto_cleanup_approved=1，再 CALL sp_cleanup_auto_test_data(1)' AS action;
    END IF;
END$$

DELIMITER ;

-- 默认只做 dry-run。确认清单后再手工调用执行版本。
CALL sp_cleanup_auto_test_data(0);

