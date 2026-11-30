/**
 * 只读盘点 F4 attempt-10 隔离数据并生成清理 dry-run 证据。
 * 本脚本只执行 SELECT/SHOW，不执行 DELETE、UPDATE 或 DDL。
 */
import "dotenv/config";
import mysql from "mysql2/promise";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

const runDir = "E:/proptest/qualityflow/runs/ORDER-F4-REAL-001/20261126-114111-00a6df7-01";
const outDir = path.join(runDir, "evidence/f4-real-attempt-10/cleanup");
const ids = { orderIds: [15, 16], shipmentIds: [60], productIds: [390], partIds: [] as number[] };

async function main(): Promise<void> {
  const db = await mysql.createConnection({
    host: process.env.QF_ORDER_DB_READONLY_HOST || "127.0.0.1",
    port: Number(process.env.QF_ORDER_DB_READONLY_PORT || 13306),
    user: process.env.QF_ORDER_DB_READONLY_USER || "",
    password: process.env.QF_ORDER_DB_READONLY_PASSWORD || "",
    database: process.env.QF_ORDER_DB_READONLY_NAME || "prop_dev_local",
    dateStrings: true,
  });
  try {
    const [[identity]] = await db.query<any[]>(
      "SELECT DATABASE() AS database_name, CURRENT_USER() AS database_principal, @@hostname AS database_host",
    );
    const [grants] = await db.query<any[]>("SHOW GRANTS FOR CURRENT_USER()");
    const [fkRows] = await db.query<any[]>(
      `SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name, REFERENCED_TABLE_NAME AS referenced_table, REFERENCED_COLUMN_NAME AS referenced_column
       FROM information_schema.KEY_COLUMN_USAGE
       WHERE TABLE_SCHEMA = DATABASE()
         AND REFERENCED_TABLE_NAME IN ('prop_order','prop_shipment','prop_product','prop_part_item')
       ORDER BY REFERENCED_TABLE_NAME, TABLE_NAME, COLUMN_NAME`,
    );

    const roots = [
      { table: "prop_order", column: "order_id", values: ids.orderIds },
      { table: "prop_shipment", column: "shipment_id", values: ids.shipmentIds },
      { table: "prop_product", column: "product_id", values: ids.productIds },
    ];
    const checked = new Map<string, { table: string; column: string; ids: number[]; count: number; referenced_table: string }>();
    for (const root of roots) {
      checked.set(`${root.table}.${root.column}`, { table: root.table, column: root.column, ids: root.values, count: 0, referenced_table: root.table });
    }
    for (const fk of fkRows) {
      const root = roots.find((r) => r.table === fk.referenced_table && r.column === fk.referenced_column);
      if (!root) continue;
      const key = `${fk.table_name}.${fk.column_name}`;
      checked.set(key, {
        table: fk.table_name,
        column: fk.column_name,
        ids: root.values,
        count: 0,
        referenced_table: fk.referenced_table,
      });
    }

    const counts: any[] = [];
    for (const item of checked.values()) {
      const marks = item.ids.map(() => "?").join(",");
      const [rows] = await db.query<any[]>(
        `SELECT COUNT(*) AS row_count FROM \`${item.table}\` WHERE \`${item.column}\` IN (${marks})`,
        item.ids,
      );
      item.count = Number(rows[0].row_count);
      counts.push(item);
    }

    const [orderNoRows] = await db.query<any[]>(
      "SELECT order_id, customer_order_no, order_status FROM prop_order WHERE order_id IN (?,?) ORDER BY order_id",
      ids.orderIds,
    );
    const [shipmentRows] = await db.query<any[]>(
      "SELECT shipment_id, order_id FROM prop_shipment WHERE shipment_id IN (?) ORDER BY shipment_id",
      ids.shipmentIds,
    );
    const [productRows] = await db.query<any[]>(
      "SELECT product_id, manufacturing_no FROM prop_product WHERE product_id IN (?) ORDER BY product_id",
      ids.productIds,
    );
    const currentRows = [...orderNoRows, ...shipmentRows, ...productRows];
    const candidateDeleteOrder = [
      "prop_work_disposition (by relation_id after enumerating scoped relations)",
      "prop_product_first_shipment_fact (product_id)",
      "prop_inspection (product_id)",
      "prop_intake_item (product_id)",
      "prop_production_event (product_id/part_id/related_part_id)",
      "prop_reception / prop_reception_batch (must be zero or explicitly handled)",
      "prop_return_item (product_id)",
      "prop_product_order_relation (shipment_id/product_id)",
      "prop_shipment_file (shipment_id)",
      "prop_shipment_reservation (shipment_id)",
      "prop_shipment_product (shipment_id)",
      "prop_order_create_request (order_id)",
      "prop_order_operation (order_id)",
      "prop_order_line (order_id)",
      "prop_product_binding (product_id/part_id)",
      "prop_product baseline detach (product_id)",
      "prop_shipment (shipment_id)",
      "prop_order (order_id)",
      "prop_product (product_id)",
      "prop_part_item (part_id; none identified in this attempt)",
    ];
    const report = {
      run_id: "20261126-114111-00a6df7-01",
      change_id: "ORDER-F4-REAL-001",
      attempt: "f4-real-attempt-10",
      generated_at: new Date().toISOString(),
      mode: "dry-run-read-only",
      executed_mutation: false,
      database: identity.database_name,
      principal: identity.database_principal,
      host: identity.database_host,
      grants,
      target_ids: ids,
      target_rows: { orders: orderNoRows, shipments: shipmentRows, products: productRows },
      foreign_key_inventory: fkRows,
      scoped_reference_counts: counts,
      nonzero_scoped_references: counts.filter((x) => x.count > 0),
      candidate_delete_order: candidateDeleteOrder,
      guard: "需要人工确认后另行执行；本脚本未执行任何写操作。",
    };
    const cleanupPlan = {
      run_id: report.run_id,
      change_id: report.change_id,
      attempt: report.attempt,
      generated_at: report.generated_at,
      database: report.database,
      isolation_scope: ids,
      exact_target_rows: report.target_rows,
      dependency_counts: report.scoped_reference_counts,
      deletion_order: candidateDeleteOrder,
      execution_status: "awaiting-explicit-user-confirmation",
      safety: "只允许按上述主键和从属引用精确清理；不得按 QF4_% 通配符删除。受付/批次引用需要重新计数并且必须为 0。",
    };
    const residualCheck = {
      run_id: report.run_id,
      change_id: report.change_id,
      attempt: report.attempt,
      checked_at: report.generated_at,
      database: report.database,
      principal: report.principal,
      mutation_executed: false,
      residuals_present: currentRows.length > 0,
      target_counts: { orders: orderNoRows.length, shipments: shipmentRows.length, products: productRows.length },
      nonzero_scoped_references: report.nonzero_scoped_references,
      note: "这是清理前只读残留检查；由于尚未获准执行删除，残留数据预期仍存在。",
    };
    mkdirSync(outDir, { recursive: true });
    writeFileSync(path.join(outDir, "cleanup-dry-run.json"), JSON.stringify(report, null, 2), "utf8");
    writeFileSync(path.join(outDir, "cleanup-plan.json"), JSON.stringify(cleanupPlan, null, 2), "utf8");
    writeFileSync(path.join(outDir, "residual-check.json"), JSON.stringify(residualCheck, null, 2), "utf8");
    console.log(JSON.stringify({
      output: path.join(outDir, "cleanup-dry-run.json"),
      plan: path.join(outDir, "cleanup-plan.json"),
      residual_check: path.join(outDir, "residual-check.json"),
      database: report.database,
      principal: report.principal,
      executed_mutation: false,
      target_counts: { orders: orderNoRows.length, shipments: shipmentRows.length, products: productRows.length },
      nonzero_scoped_references: report.nonzero_scoped_references,
    }, null, 2));
  } finally {
    await db.end();
  }
}

main().catch((error) => {
  console.error("F4 清理 dry-run 失败：", error instanceof Error ? error.message : String(error));
  process.exitCode = 1;
});
