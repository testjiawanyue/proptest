/**
 * PRD-L1-002 的 db 证据：产品列表 Mapper 查询结果集断言。
 *
 * 用例本身是 Mapper 契约测试（只解析 XML，不触库），清单却要求 db 证据。
 * 这里用只读账号执行与 Mapper 等价的查询，把「查询参数 → 结果集」与接口返回对齐，
 * 作为该用例的 db 类型证据；不写入任何业务数据。
 */
import "dotenv/config";
import mysql from "mysql2/promise";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

const runDir = process.env.QF_PRD_RUN_DIR || "E:/proptest/qualityflow/runs/PRODUCT-LIST-001/20261202-142445-00a6df7-01";
const evidenceRoot = process.env.QF_PRD_EVIDENCE_DIR || path.join(runDir, "evidence", "f4-real");
const baseUrl = (process.env.APP_BASE_URL || "http://localhost:8090").replace(/\/$/, "");
const apiBase = `${baseUrl}${process.env.APP_API_PREFIX || "/dev-api"}`;
const password = process.env.APP_LOGIN_PASSWORD || "admin123";

mkdirSync(path.join(evidenceRoot, "db"), { recursive: true });

function writeJson(rel: string, value: unknown): void {
  const target = path.join(evidenceRoot, rel);
  mkdirSync(path.dirname(target), { recursive: true });
  writeFileSync(target, JSON.stringify(value, (_k, v) => (typeof v === "bigint" ? Number(v) : v), 2), "utf8");
}

async function login(username: string): Promise<string> {
  const r = await fetch(`${apiBase}/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const d: any = await r.json();
  if (!d.token) throw new Error(`登录失败 ${username}`);
  return d.token;
}

async function main(): Promise<void> {
  const token = await login(process.env.APP_LOGIN_USER || "admin");
  const conn = await mysql.createConnection({
    host: process.env.QF_ORDER_DB_READONLY_HOST || process.env.DB_HOST,
    port: Number(process.env.QF_ORDER_DB_READONLY_PORT || process.env.DB_PORT || 3306),
    user: process.env.QF_ORDER_DB_READONLY_USER,
    password: process.env.QF_ORDER_DB_READONLY_PASSWORD,
    database: process.env.QF_ORDER_DB_READONLY_NAME || process.env.DB_NAME,
  });

  const [sampleRows] = await conn.query(
    "SELECT manufacturing_no FROM prop_product WHERE deleted_time IS NULL AND manufacturing_no REGEXP '^[A-Za-z]+[0-9]+$' AND manufacturing_no REGEXP '[0-9]{2}$' ORDER BY CHAR_LENGTH(manufacturing_no), manufacturing_no LIMIT 1",
  );
  const manufacturingNo = String((sampleRows as any[])[0]?.manufacturing_no || "");
  if (!manufacturingNo) throw new Error("库中没有可用样本产品");
  const prefix = manufacturingNo.slice(0, -2);
  const suffix = manufacturingNo.slice(-2);

  // 1) 完整编号：结果集必须与接口一致
  const [one] = await conn.query(
    "SELECT product_id, manufacturing_no, m_no FROM prop_product WHERE deleted_time IS NULL AND manufacturing_no=?",
    [manufacturingNo],
  );
  const apiOne = await fetch(`${apiBase}/prop/production/product-list?manufacturingNo=${encodeURIComponent(manufacturingNo)}&pageSize=100`, {
    headers: { Authorization: `Bearer ${token}` },
  }).then((r) => r.json() as Promise<any>);
  const apiRow = (apiOne.rows || [])[0] || {};
  const oneMatch =
    (one as any[]).length === 1 &&
    apiOne.total === 1 &&
    String(apiRow.manufacturingNo) === String((one as any[])[0]?.manufacturing_no);

  // 2) 前缀：DB 计数与接口 total 对齐
  const [byPrefix] = await conn.query(
    "SELECT COUNT(*) c FROM prop_product WHERE deleted_time IS NULL AND manufacturing_no LIKE CONCAT(?, '%')",
    [prefix],
  );
  const apiPrefix = await fetch(`${apiBase}/prop/production/product-list?manufacturingNoPrefix=${encodeURIComponent(prefix)}&pageSize=100`, {
    headers: { Authorization: `Bearer ${token}` },
  }).then((r) => r.json() as Promise<any>);
  const prefixCount = Number((byPrefix as any[])[0]?.c ?? -1);
  const prefixMatch = prefixCount === Number(apiPrefix.total);

  // 3) 范围：与 Mapper manufacturingRange 同条件（等长 + 前缀二进制相等 + 数字后缀 + 二进制区间）
  const startFull = `${prefix}${suffix}`;
  const endFull = `${prefix}99`;
  const [byRange] = await conn.query(
    `SELECT COUNT(*) c FROM prop_product
      WHERE deleted_time IS NULL
        AND CHAR_LENGTH(manufacturing_no)=?
        AND BINARY LEFT(manufacturing_no,?)=BINARY ?
        AND SUBSTRING(manufacturing_no,?+1) REGEXP '^[0-9]+$'
        AND BINARY manufacturing_no BETWEEN BINARY ? AND BINARY ?`,
    [startFull.length, prefix.length, prefix, prefix.length, startFull, endFull],
  );
  const apiRange = await fetch(
    `${apiBase}/prop/production/product-list?prefix=${encodeURIComponent(prefix)}&startNo=${encodeURIComponent(suffix)}&endNo=99&pageSize=100`,
    { headers: { Authorization: `Bearer ${token}` } },
  ).then((r) => r.json() as Promise<any>);
  const rangeCount = Number((byRange as any[])[0]?.c ?? -1);
  const rangeMatch = rangeCount === Number(apiRange.total);

  const verdict = oneMatch && prefixMatch && rangeMatch ? "passed" : "failed";
  writeJson("db/l1-002-resultset.json", {
    case_id: "PRD-L1-002",
    captured_at: new Date().toISOString(),
    principal: process.env.QF_ORDER_DB_READONLY_USER,
    read_only: true,
    sample: { manufacturingNo, prefix },
    assertions: [
      {
        name: "完整编号查询结果集与接口一致",
        db_rows: one,
        api: { total: apiOne.total, rows: apiOne.rows },
        passed: oneMatch,
      },
      {
        name: "前缀查询计数与接口 total 一致",
        db_count: prefixCount,
        api_total: apiPrefix.total,
        passed: prefixMatch,
      },
      {
        name: "起止范围查询计数与接口 total 一致",
        db_count: rangeCount,
        api_total: apiRange.total,
        passed: rangeMatch,
      },
    ],
    verdict,
    note: "只读账号执行 Mapper 等价查询；不新增/修改任何业务数据。",
  });
  await conn.end();
  console.log(JSON.stringify({ verdict, manufacturingNo, prefixCount, rangeCount, evidence: "db/l1-002-resultset.json" }, null, 2));
  if (verdict !== "passed") process.exitCode = 1;
}

main().catch((e) => {
  console.error("[product-l1-db] 失败：", e);
  process.exitCode = 1;
});
