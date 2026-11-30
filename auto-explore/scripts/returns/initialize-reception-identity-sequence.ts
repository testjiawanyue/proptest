import "dotenv/config";
import mysql from "mysql2/promise";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const evidenceDir = "E:/proptest/qualityflow/runs/ORDER-F4-REAL-001/20261126-114111-00a6df7-01/evidence/return-delivery-note";
const db = await mysql.createConnection({ host: process.env.QF_ORDER_DB_READONLY_HOST, port: Number(process.env.QF_ORDER_DB_READONLY_PORT), user: process.env.QF_ORDER_DB_READONLY_USER, password: process.env.QF_ORDER_DB_READONLY_PASSWORD, database: process.env.QF_ORDER_DB_READONLY_NAME });
const writer = await mysql.createConnection({ host: process.env.DB_HOST, port: Number(process.env.DB_PORT), user: process.env.DB_USER, password: process.env.DB_PASSWORD, database: process.env.DB_NAME, multipleStatements: false });
const query = async (sql: string, params: unknown[] = []) => (await db.execute(sql, params))[0] as any[];
const evidence: any = { capturedAt: new Date().toISOString(), targetKey: { sequence_scope: "reception_id", sequence_year: 0, last_used_value: 0 }, mutation: "not_started" };
try {
  if (process.env.DB_NAME !== process.env.QF_ORDER_DB_READONLY_NAME || process.env.DB_USER === process.env.QF_ORDER_DB_READONLY_USER) throw new Error("写账号/只读账号/目标库配置不满足保护条件");
  const [roIdentity] = await query("SELECT CURRENT_USER() currentUser,DATABASE() databaseName");
  const [writerIdentity] = (await writer.execute("SELECT CURRENT_USER() currentUser,DATABASE() databaseName"))[0] as any[];
  if (roIdentity.databaseName !== process.env.QF_ORDER_DB_READONLY_NAME || writerIdentity.databaseName !== process.env.DB_NAME) throw new Error("连接目标库与预期不一致");
  evidence.identity = { readonly: { user: roIdentity.currentUser, database: roIdentity.databaseName }, writer: { user: writerIdentity.currentUser, database: writerIdentity.databaseName } };
  evidence.tableDefinition = (await query("SHOW CREATE TABLE prop_fulfillment_sequence"))[0];
  evidence.sequenceRowsBefore = await query("SELECT sequence_scope,sequence_year,last_used_value FROM prop_fulfillment_sequence ORDER BY sequence_scope,sequence_year");
  evidence.targetRowsBefore = await query("SELECT sequence_scope,sequence_year,last_used_value FROM prop_fulfillment_sequence WHERE sequence_scope='reception_id' AND sequence_year=0");
  const refs = await query("SELECT DISTINCT table_name,column_name FROM information_schema.columns WHERE table_schema=DATABASE() AND ((column_name='reception_id' AND table_name LIKE 'prop\\_%') OR (table_name='prop_reception_batch' AND column_name='batch_id') OR (table_name='prop_reception_package' AND column_name='package_id') OR (table_name='prop_reception_image' AND column_name='image_id') OR (table_name='prop_reception_request' AND column_name='result_id')) ORDER BY table_name,column_name");
  evidence.identityReferenceRowsBefore = [];
  for (const ref of refs) {
    const table = String(ref.table_name).replace(/`/g, "``");
    const column = String(ref.column_name).replace(/`/g, "``");
    const rows = await query(`SELECT COUNT(*) row_count,COALESCE(MAX(\`${column}\`),0) max_id FROM \`${table}\``);
    evidence.identityReferenceRowsBefore.push({ table: ref.table_name, column: ref.column_name, count: Number(rows[0].row_count), maxId: Number(rows[0].max_id) });
  }
  const nonEmpty = evidence.identityReferenceRowsBefore.filter((x: any) => x.count !== 0);
  if (evidence.targetRowsBefore.length !== 0) throw new Error("永久身份行已存在，拒绝重复初始化");
  if (nonEmpty.length) throw new Error(`存在已使用的受付相关身份引用，拒绝初始化：${nonEmpty.map((x: any) => `${x.table}.${x.column}=${x.count}`).join(",")}`);
  const backupPath = path.join(evidenceDir, "reception-sequence-backup-before.json");
  await mkdir(evidenceDir, { recursive: true });
  await writeFile(backupPath, JSON.stringify({ capturedAt: evidence.capturedAt, database: evidence.identity.readonly.database, tableDefinition: evidence.tableDefinition, rows: evidence.sequenceRowsBefore }, null, 2), "utf8");
  evidence.backupPath = backupPath;
  await writer.beginTransaction();
  try {
    await writer.query("SELECT sequence_scope,sequence_year,last_used_value FROM prop_fulfillment_sequence FOR UPDATE");
    const [target] = (await writer.execute("SELECT COUNT(*) row_count FROM prop_fulfillment_sequence WHERE sequence_scope='reception_id' AND sequence_year=0"))[0] as any[];
    if (Number(target.row_count) !== 0) throw new Error("事务内发现目标身份行已出现，拒绝插入");
    const [currentCounts] = (await writer.execute("SELECT (SELECT COUNT(*) FROM prop_reception_batch) batches,(SELECT COUNT(*) FROM prop_reception_package) packages,(SELECT COUNT(*) FROM prop_reception) receptions,(SELECT COUNT(*) FROM prop_reception_image) images"))[0] as any[];
    if (Object.values(currentCounts).some((v) => Number(v) !== 0)) throw new Error("事务内受付主数据已变化，拒绝插入");
    await writer.execute("INSERT INTO prop_fulfillment_sequence(sequence_scope,sequence_year,last_used_value) VALUES(?,?,?)", ["reception_id", 0, 0]);
    await writer.commit();
    evidence.mutation = "inserted_exactly_one_first-install_identity_row";
  } catch (error) {
    await writer.rollback();
    throw error;
  }
  evidence.sequenceRowsAfter = await query("SELECT sequence_scope,sequence_year,last_used_value FROM prop_fulfillment_sequence ORDER BY sequence_scope,sequence_year");
  evidence.targetRowsAfter = await query("SELECT sequence_scope,sequence_year,last_used_value FROM prop_fulfillment_sequence WHERE sequence_scope='reception_id' AND sequence_year=0");
  evidence.status = evidence.targetRowsAfter.length === 1 && Number(evidence.targetRowsAfter[0].last_used_value) === 0 ? "passed" : "failed";
  if (evidence.status !== "passed") throw new Error("插入后永久身份行核验失败");
} catch (error) {
  evidence.status = evidence.mutation === "not_started" ? "blocked" : "failed";
  evidence.error = String(error);
} finally {
  await writeFile(path.join(evidenceDir, "reception-sequence-initialization.json"), JSON.stringify(evidence, null, 2), "utf8");
  await db.end();
  await writer.end();
  console.log(JSON.stringify({ status: evidence.status, mutation: evidence.mutation, backupPath: evidence.backupPath, referenceCount: evidence.identityReferenceRowsBefore?.length, error: evidence.error, evidence: path.join(evidenceDir, "reception-sequence-initialization.json") }, null, 2));
}
