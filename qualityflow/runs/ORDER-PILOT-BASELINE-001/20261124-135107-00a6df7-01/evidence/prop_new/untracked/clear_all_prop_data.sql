-- ============================================================================
-- PROP 测试环境数据清空脚本
-- 适用：MySQL 5.7+，仅建议用于 prop_dev_local / prop_uat 等测试库。
--
-- 默认范围：
--   - 清空全部 prop_* 业务表；
--   - 保留 RuoYi 系统表 sys_*、定时任务 QRTZ_*、代码生成 gen_*；
--   - 清空后重建两个必要哨兵行：
--       prop_product_sequence(sequence_id=1, next_value=1)
--       prop_customer_number_lock(lock_id=1)
--
-- 可选范围：
--   SET @clear_all_include_logs = 1;    -- 额外清空 sys_oper_log / sys_logininfor / sys_job_log
--   SET @clear_all_include_system = 1;  -- 连同 sys_*、QRTZ_*、gen_* 一起清空（会删除用户、菜单、字典）
--
-- 重要：
--   - 使用 TRUNCATE，DDL 会隐式提交，不能 ROLLBACK；
--   - 正式执行前必须备份数据库；
--   - 正式执行必须同时满足：
--       @clear_all_approved = 1;
--       @clear_all_backup_verified = 1;
--       @clear_all_confirm_db = '<当前数据库名>';
--   - 默认只做 dry-run，只打印每张表的行数，不删除。
--
-- 使用方式：
--   1. 先执行脚本做 dry-run；
--   2. 在同一个 mysql 会话中设置批准变量并调用 sp_clear_all_prop_data(1)。
-- ============================================================================

SET NAMES utf8mb4;
SET SESSION group_concat_max_len = 1048576;

SET @clear_all_approved = COALESCE(@clear_all_approved, 0);
SET @clear_all_backup_verified = COALESCE(@clear_all_backup_verified, 0);
SET @clear_all_confirm_db = COALESCE(@clear_all_confirm_db, '');
SET @clear_all_include_logs = COALESCE(@clear_all_include_logs, 0);
SET @clear_all_include_system = COALESCE(@clear_all_include_system, 0);
SET @clear_all_allow_prod = COALESCE(@clear_all_allow_prod, 0);

DELIMITER $$

DROP PROCEDURE IF EXISTS sp_clear_all_prop_data$$
CREATE PROCEDURE sp_clear_all_prop_data(IN p_execute TINYINT)
    SQL SECURITY INVOKER
BEGIN
    DECLARE v_db VARCHAR(64);
    DECLARE v_include_logs TINYINT;
    DECLARE v_include_system TINYINT;
    DECLARE v_done INT DEFAULT 0;
    DECLARE v_table VARCHAR(64);
    DECLARE v_count BIGINT DEFAULT 0;
    DECLARE v_total BIGINT DEFAULT 0;
    DECLARE v_table_count INT DEFAULT 0;
    DECLARE v_cross_fk INT DEFAULT 0;
    DECLARE v_sql LONGTEXT;

    DECLARE cur_tables CURSOR FOR
        SELECT table_name FROM tmp_clear_tables ORDER BY table_name;
    DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_done = 1;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        SET SESSION FOREIGN_KEY_CHECKS = 1;
        RESIGNAL;
    END;

    SET v_db = DATABASE();
    SET v_include_logs = COALESCE(@clear_all_include_logs, 0);
    SET v_include_system = COALESCE(@clear_all_include_system, 0);

    IF v_db IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '未选择数据库，已中止';
    END IF;

    IF p_execute IS NULL OR p_execute NOT IN (0, 1) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '参数 p_execute 只能为 0（dry-run）或 1（执行）';
    END IF;

    IF (LOWER(v_db) LIKE '%prod%' OR LOWER(v_db) LIKE '%prd%')
       AND COALESCE(@clear_all_allow_prod, 0) <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '检测到生产库名称，已中止；如确认是测试环境，请设置 @clear_all_allow_prod=1';
    END IF;

    IF p_execute = 1 THEN
        IF COALESCE(@clear_all_approved, 0) <> 1 THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '正式执行需要先设置 @clear_all_approved=1';
        END IF;
        IF COALESCE(@clear_all_backup_verified, 0) <> 1 THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '正式执行需要先设置 @clear_all_backup_verified=1';
        END IF;
        IF BINARY COALESCE(@clear_all_confirm_db, '') <> BINARY v_db THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '请将 @clear_all_confirm_db 设置为当前数据库名，确认目标库';
        END IF;
    END IF;

    -- ------------------------------------------------------------------------
    -- 1. 生成目标表清单
    -- ------------------------------------------------------------------------
    DROP TEMPORARY TABLE IF EXISTS tmp_clear_tables;
    DROP TEMPORARY TABLE IF EXISTS tmp_clear_plan;

    CREATE TEMPORARY TABLE tmp_clear_tables (
        table_name VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        PRIMARY KEY (table_name)
    ) ENGINE=InnoDB;

    INSERT INTO tmp_clear_tables (table_name)
    SELECT t.TABLE_NAME
      FROM information_schema.TABLES t
     WHERE t.TABLE_SCHEMA = v_db
       AND t.TABLE_TYPE = 'BASE TABLE'
       AND (
            t.TABLE_NAME LIKE 'prop!_%' ESCAPE '!'
            OR (v_include_logs = 1
                AND t.TABLE_NAME IN ('sys_oper_log', 'sys_logininfor', 'sys_job_log'))
            OR (v_include_system = 1
                AND (t.TABLE_NAME LIKE 'sys!_%' ESCAPE '!'
                     OR t.TABLE_NAME LIKE 'QRTZ!_%' ESCAPE '!'
                     OR t.TABLE_NAME LIKE 'gen!_%' ESCAPE '!'))
       );

    SELECT COUNT(*) INTO v_table_count FROM tmp_clear_tables;
    IF v_table_count = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '没有找到可清空的目标表，已中止';
    END IF;

    -- 如果目标范围之外还有表引用 prop_*，直接清空会导致跨范围孤儿，先拒绝。
    SELECT COUNT(*) INTO v_cross_fk
      FROM information_schema.KEY_COLUMN_USAGE k
     WHERE k.TABLE_SCHEMA = v_db
       AND k.REFERENCED_TABLE_NAME LIKE 'prop!_%' ESCAPE '!'
       AND NOT EXISTS (
           SELECT 1 FROM tmp_clear_tables t WHERE t.table_name = k.TABLE_NAME
       );
    IF v_cross_fk > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '存在目标范围之外的表引用 prop_*，已中止，避免产生孤儿数据';
    END IF;

    -- ------------------------------------------------------------------------
    -- 2. 统计每张表行数
    -- ------------------------------------------------------------------------
    CREATE TEMPORARY TABLE tmp_clear_plan (
        table_name VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        row_count BIGINT NOT NULL,
        PRIMARY KEY (table_name)
    ) ENGINE=InnoDB;

    SET v_done = 0;
    OPEN cur_tables;
    count_loop: LOOP
        FETCH cur_tables INTO v_table;
        IF v_done = 1 THEN
            LEAVE count_loop;
        END IF;

        SET @clear_sql = CONCAT('SELECT COUNT(*) INTO @clear_count FROM `', v_table, '`');
        PREPARE clear_stmt FROM @clear_sql;
        EXECUTE clear_stmt;
        DEALLOCATE PREPARE clear_stmt;

        SET v_count = COALESCE(@clear_count, 0);
        INSERT INTO tmp_clear_plan (table_name, row_count) VALUES (v_table, v_count);
        SET v_total = v_total + v_count;
    END LOOP;
    CLOSE cur_tables;

    SELECT 'clear_all_plan' AS section,
           table_name,
           row_count
      FROM tmp_clear_plan
     ORDER BY row_count DESC, table_name;

    SELECT 'clear_all_summary' AS section,
           IF(p_execute = 1, 'executing', 'dry_run') AS mode,
           v_table_count AS table_count,
           v_total AS total_rows,
           v_include_logs AS include_logs,
           v_include_system AS include_system;

    IF p_execute = 0 THEN
        SELECT 'clear_all_next' AS section,
               '确认清单和备份后设置批准变量，再调用 sp_clear_all_prop_data(1)' AS action;
    ELSE
        -- --------------------------------------------------------------------
        -- 3. 执行 TRUNCATE。DDL 自动提交，不能回滚。
        -- --------------------------------------------------------------------
        SET SESSION FOREIGN_KEY_CHECKS = 0;
        SET v_done = 0;
        OPEN cur_tables;
        truncate_loop: LOOP
            FETCH cur_tables INTO v_table;
            IF v_done = 1 THEN
                LEAVE truncate_loop;
            END IF;

            SET @clear_sql = CONCAT('TRUNCATE TABLE `', v_table, '`');
            PREPARE clear_stmt FROM @clear_sql;
            EXECUTE clear_stmt;
            DEALLOCATE PREPARE clear_stmt;
        END LOOP;
        CLOSE cur_tables;
        SET SESSION FOREIGN_KEY_CHECKS = 1;

        -- 重建业务编号所需的固定哨兵行；其他序列按现有代码在首次使用时自动初始化。
        INSERT INTO prop_product_sequence (sequence_id, next_value) VALUES (1, 1);
        INSERT INTO prop_customer_number_lock (lock_id) VALUES (1);

        SELECT 'clear_all_done' AS section,
               v_table_count AS cleared_tables,
               v_total AS cleared_rows,
               (SELECT COUNT(*) FROM prop_product_sequence) AS product_sequence_rows,
               (SELECT COUNT(*) FROM prop_customer_number_lock) AS customer_lock_rows;

        SELECT 'clear_all_note' AS section,
               CASE WHEN v_include_system = 1
                    THEN '系统表已清空；需要重新导入 RuoYi 基础数据后才能登录'
                    ELSE '系统表已保留；PROP 业务数据已清空' END AS note;
    END IF;
END$$

DELIMITER ;

-- 默认 dry-run。确认后按下面方式手工执行：
-- SET @clear_all_approved = 1;
-- SET @clear_all_backup_verified = 1;
-- SET @clear_all_confirm_db = 'prop_dev_local';
-- CALL sp_clear_all_prop_data(1);
CALL sp_clear_all_prop_data(0);
