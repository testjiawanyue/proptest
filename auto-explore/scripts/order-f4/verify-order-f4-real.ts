/**
 * ORDER-F4 真实分层验证。
 * 仅验证 admin/admin123 与 admin1/admin123；测试数据使用 QF4_ 唯一隔离标识。
 * 所有数据库断言通过 qf_order_ro 只读连接执行；prop_dev_user 只用于精确种入和清理夹具。
 */
import "dotenv/config";
import { chromium, type Browser, type BrowserContext, type Page } from "playwright";
import mysql from "mysql2/promise";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync, readFileSync } from "node:fs";
import path from "node:path";

type Db = {
  query: <T = Record<string, unknown>>(sql: string, params?: unknown[]) => Promise<T[]>;
  execute: (sql: string, params?: unknown[]) => Promise<any>;
  close: () => Promise<void>;
};
type DbOptions = { host: string; port: number; user: string; password: string; database: string };
type ApiResult = { status: number; code: number; msg: string; data: any; rawText: string };

const runDir = process.env.QF4_RUN_DIR || "E:/proptest/qualityflow/runs/ORDER-F4-REAL-001/20261126-114111-00a6df7-01";
const evidenceRoot = process.env.QF4_EVIDENCE_DIR || path.join(runDir, "evidence", "f4-real");
const baseUrl = (process.env.APP_BASE_URL || "http://127.0.0.1:8091").replace(/\/$/, "");
const apiBase = `${baseUrl}/dev-api`;
const runId = process.env.QF4_RUN_ID || "20261126-114111-00a6df7-01";
const changeId = process.env.QF4_CHANGE_ID || "ORDER-F4-REAL-001";
const commit = process.env.QF4_COMMIT || "00a6df7e9084fddbcfdc7b7362e7fdcfd625c093";
const envFingerprint = process.env.QF4_ENV_FINGERPRINT || "qf4-c725e3d966e72afcfa16f508";
const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..+$/, "");
const isolationId = `QF4_${stamp}_${randomBytes(3).toString("hex")}`;
const startedAt = new Date().toISOString();
const checks: any[] = [];
const apiLog: any[] = [];

for (const dir of ["api", "db", "ui/admin", "ui/admin1", "permission", "file", "seed", "cleanup", "concurrency", "runtime"]) {
  mkdirSync(path.join(evidenceRoot, dir), { recursive: true });
}

function jsonSafe(value: any): any {
  if (Buffer.isBuffer(value)) return value.toString("hex");
  if (value instanceof Date) return value.toISOString();
  if (Array.isArray(value)) return value.map(jsonSafe);
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, jsonSafe(v)]));
  return value;
}
function writeJson(rel: string, value: any): string {
  const target = path.join(evidenceRoot, rel);
  mkdirSync(path.dirname(target), { recursive: true });
  writeFileSync(target, JSON.stringify(jsonSafe(value), null, 2), "utf8");
  return target;
}
function writeText(rel: string, value: string | Buffer): string {
  const target = path.join(evidenceRoot, rel);
  mkdirSync(path.dirname(target), { recursive: true });
  writeFileSync(target, value);
  return target;
}
function evidenceRel(target: string): string {
  return path.relative(runDir, target).replace(/\\/g, "/");
}
function check(id: string, passed: boolean, message: string, evidence: string[], statusOverride?: string): void {
  const status = statusOverride || (passed ? "passed" : "failed");
  checks.push({ id, status, message, evidence, at: new Date().toISOString() });
  console.log(`[${status}] ${id}: ${message}`);
}
function passed(id: string, message: string, evidence: string[]): void { check(id, true, message, evidence); }
function failed(id: string, message: string, evidence: string[]): void { check(id, false, message, evidence); }
function unconfirmed(id: string, message: string, evidence: string[]): void { check(id, false, message, evidence, "unconfirmed"); }
function must(condition: any, message: string): asserts condition { if (!condition) throw new Error(message); }

function envDb(): DbOptions {
  return {
    host: process.env.DB_HOST || "127.0.0.1",
    port: Number(process.env.DB_PORT || 13306),
    user: process.env.DB_USER || "",
    password: process.env.DB_PASSWORD || "",
    database: process.env.DB_NAME || "prop_dev_local",
  };
}
function readonlyDb(): DbOptions {
  return {
    host: process.env.QF_ORDER_DB_READONLY_HOST || "127.0.0.1",
    port: Number(process.env.QF_ORDER_DB_READONLY_PORT || 13306),
    user: process.env.QF_ORDER_DB_READONLY_USER || "",
    password: process.env.QF_ORDER_DB_READONLY_PASSWORD || "",
    database: process.env.QF_ORDER_DB_READONLY_NAME || "prop_dev_local",
  };
}
async function connectDb(options: DbOptions): Promise<Db> {
  const conn = await mysql.createConnection({ ...options, dateStrings: true, namedPlaceholders: true });
  return {
    query: async <T = Record<string, unknown>>(sql: string, params: unknown[] = []) => {
      const [rows] = await conn.query(sql, params);
      return rows as T[];
    },
    execute: async (sql: string, params: unknown[] = []) => {
      const [result] = await conn.execute(sql, params);
      return result;
    },
    close: async () => { await conn.end(); },
  };
}

async function api(token: string, method: string, endpoint: string, body?: unknown, label?: string): Promise<ApiResult> {
  const response = await fetch(`${apiBase}${endpoint}`, {
    method,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const rawText = await response.text();
  let parsed: any = {};
  try { parsed = JSON.parse(rawText); } catch { parsed = { msg: rawText.slice(0, 500) }; }
  const result = { status: response.status, code: Number(parsed.code ?? -1), msg: String(parsed.msg ?? ""), data: parsed.data, rawText };
  apiLog.push({ label: label || `${method} ${endpoint}`, request: { method, url: `${apiBase}${endpoint}`, body }, response: result, at: new Date().toISOString() });
  writeJson("api/api-call-log.json", apiLog);
  return result;
}
async function apiLogin(username: string, password: string): Promise<string> {
  const result = await api("", "POST", "/login", { username, password }, `API登录 ${username}`);
  const raw = JSON.parse(result.rawText || "{}");
  must(result.code === 200 && raw.token, `${username} API 登录失败：${result.msg}`);
  writeJson(`permission/${username}-login.json`, { username, status: result.status, code: result.code, tokenPresent: Boolean(raw.token), tokenStored: false });
  return String(raw.token);
}

async function loginUi(ctx: BrowserContext, username: string, password: string): Promise<Page> {
  const page = await ctx.newPage();
  page.setDefaultTimeout(20000);
  await page.goto("/login");
  await page.getByPlaceholder(/账号|用户名|user|アカウント/i).first().fill(username);
  await page.getByPlaceholder(/密码|password|パスワード/i).first().fill(password);
  await page.getByRole("button", { name: /登\s*录|登录|login|ログイン/i }).first().click();
  await page.waitForURL((url) => !url.pathname.includes("/login"), { timeout: 25000 });
  await page.waitForTimeout(1200);
  return page;
}
async function menuText(page: Page): Promise<string> {
  return (await page.locator(".ant-menu").allInnerTexts().catch(() => [])).join(" | ").replace(/\s+/g, " ").trim();
}
async function selectSubject(page: Page, rootSelector: string, keyword: string): Promise<void> {
  await page.locator(rootSelector).click();
  const modal = page.locator(".ant-modal:visible").filter({ has: page.locator(".order-selector") }).last();
  await modal.waitFor({ state: "visible", timeout: 15000 });
  const node = modal.locator(".tree-title", { hasText: keyword }).first();
  if (!(await node.isVisible().catch(() => false))) {
    const input = modal.getByPlaceholder("会社名・支店／現場名・顧客番号で検索");
    await input.fill(keyword);
    await input.press("Enter");
    await page.waitForTimeout(900);
  }
  await node.waitFor({ state: "visible", timeout: 12000 });
  await node.click();
  await modal.locator(".order-preview").waitFor({ state: "visible", timeout: 12000 });
  await page.waitForTimeout(450);
  const apply = modal.getByRole("button", { name: "この内容を適用" });
  await apply.waitFor({ state: "visible", timeout: 12000 });
  await apply.click();
  await modal.waitFor({ state: "hidden", timeout: 12000 }).catch(() => undefined);
  await page.waitForTimeout(450);
}
async function createOrderViaUi(page: Page, customerOrderNo: string): Promise<{ orderId: number; request: any; response: ApiResult }> {
  const responsePromise = page.waitForResponse(
    (r) => new URL(r.url()).pathname === "/dev-api/prop/order" && r.request().method() === "POST",
    { timeout: 30000 },
  );
  await page.locator(".sticky-actions button", { hasText: "注文を作成" }).click();
  const response = await responsePromise;
  const rawText = await response.text();
  let parsed: any = {};
  try { parsed = JSON.parse(rawText); } catch { parsed = {}; }
  const result = { status: response.status(), code: Number(parsed.code ?? -1), msg: String(parsed.msg ?? ""), data: parsed.data, rawText };
  const request = response.request().postDataJSON();
  writeJson("api/order-create-ui-request.json", request);
  writeJson("api/order-create-ui-response.json", result);
  must(result.code === 200, `UI 创建订单失败：HTTP ${result.status} code=${result.code} msg=${result.msg}`);
  const orderId = Number(result.data?.orderId ?? result.data);
  must(Number.isFinite(orderId) && orderId > 0, `UI 创建订单未返回 orderId：${result.rawText}`);
  return { orderId, request, response: result };
}

async function seedOrderViaUi(page: Page, customerOrderNo: string, colorNote: string, quantity = 2): Promise<void> {
  await page.goto("/orders/index");
  await page.locator(".order-page").waitFor({ state: "visible", timeout: 20000 });
  await page.waitForTimeout(800);
  await page.locator(".order-page .toolbar button", { hasText: "注文を作成" }).first().click();
  await page.waitForURL((url) => url.pathname === "/orders/new", { timeout: 20000 });
  await page.locator("#orderForm_ordering").waitFor({ state: "visible", timeout: 20000 });
  await page.waitForTimeout(700);
  await page.locator(".customer-type-field .ant-radio-button-wrapper", { hasText: /^非代理$/ }).click();
  await page.locator("#orderForm_ordering").waitFor({ state: "visible", timeout: 10000 });
  await page.waitForFunction(() => {
    const button = document.querySelector("#orderForm_ordering") as HTMLButtonElement | null;
    return Boolean(button && !button.disabled);
  }, undefined, { timeout: 10000 });
  await selectSubject(page, "#orderForm_ordering", "公司名称1");
  await selectSubject(page, "#orderForm_recipient", "公司名称1");



  const productField = page.locator(".ant-form-item", { hasText: "お客様向け商品名" }).last();
  await productField.locator(".ant-select").click();
  const option = page.locator(".ant-select-dropdown:visible .ant-select-item-option", { hasText: "一命多助" }).first();
  await option.waitFor({ state: "visible", timeout: 12000 });
  await option.click();
  const line = page.locator(".line-row").first();
  await line.waitFor({ state: "visible", timeout: 12000 });
  await line.getByPlaceholder("ご希望の色（任意）").fill(colorNote);
  await line.locator(".ant-input-number input").fill(String(quantity));
  await page.locator(".ant-form-item", { hasText: "お客様注文番号" }).locator("input").first().fill(customerOrderNo);
  await page.waitForTimeout(300);
}
async function openShipmentDrawer(page: Page, orderId: number): Promise<any> {
  await page.goto(`/orders/${orderId}`);
  await page.locator(".order-detail-page").waitFor({ state: "visible", timeout: 20000 });
  await page.waitForTimeout(1000);
  const card = page.locator(".ant-card").filter({ has: page.locator(".ant-card-head-title", { hasText: /出荷履歴/ }) }).last();
  const rows = card.locator("tr.ant-table-row");
  await rows.first().waitFor({ state: "visible", timeout: 15000 });
  await rows.first().getByRole("button", { name: "表示" }).click();
  const drawer = page.locator(".prop-shipment-drawer");
  await drawer.waitFor({ state: "visible", timeout: 15000 });
  await page.waitForTimeout(800);
  return drawer;
}
async function screenshot(page: Page, rel: string): Promise<string> {
  const target = path.join(evidenceRoot, rel);
  mkdirSync(path.dirname(target), { recursive: true });
  await page.screenshot({ path: target, fullPage: true });
  return target;
}

const GLOBAL_TABLES = [
  "prop_order", "prop_order_line", "prop_order_operation", "prop_order_create_request",
  "prop_shipment", "prop_shipment_product", "prop_shipment_reservation", "prop_shipment_file",
  "prop_product_order_relation", "prop_product_first_shipment_fact", "prop_product",
  "prop_product_binding", "prop_part_item", "prop_work_disposition", "prop_inspection",
  "prop_intake_item", "prop_production_event", "prop_reception", "prop_return_item",
];
async function globalCounts(db: Db): Promise<Record<string, number>> {
  const result: Record<string, number> = {};
  for (const table of GLOBAL_TABLES) {
    const rows = await db.query<{ c: number }>(`SELECT COUNT(*) c FROM ${table}`);
    result[table] = Number(rows[0]?.c ?? 0);
  }
  return result;
}
async function fixtureSnapshot(db: Db, ids: any): Promise<any> {
  const { orderId, shipmentId, productIds } = ids;
  const inProducts = productIds.length ? productIds : [-1];
  const ph = inProducts.map(() => "?").join(",");
  return jsonSafe({
    order: orderId ? await db.query("SELECT * FROM prop_order WHERE order_id=?", [orderId]) : [],
    orderLines: orderId ? await db.query("SELECT * FROM prop_order_line WHERE order_id=? ORDER BY line_id", [orderId]) : [],
    orderOperations: orderId ? await db.query("SELECT * FROM prop_order_operation WHERE order_id=? ORDER BY operation_id", [orderId]) : [],
    orderCreateRequests: orderId ? await db.query("SELECT * FROM prop_order_create_request WHERE order_id=?", [orderId]) : [],
    shipment: shipmentId ? await db.query("SELECT *, HEX(create_payload_hash) create_payload_hash_hex FROM prop_shipment WHERE shipment_id=?", [shipmentId]) : [],
    shipmentProducts: shipmentId ? await db.query("SELECT * FROM prop_shipment_product WHERE shipment_id=? ORDER BY shipment_product_id", [shipmentId]) : [],
    reservations: shipmentId ? await db.query("SELECT * FROM prop_shipment_reservation WHERE shipment_id=? ORDER BY product_id", [shipmentId]) : [],
    relations: shipmentId ? await db.query("SELECT * FROM prop_product_order_relation WHERE shipment_id=? ORDER BY relation_id", [shipmentId]) : [],
    files: shipmentId ? await db.query("SELECT file_id,shipment_id,file_type,version,request_id,HEX(payload_hash) payload_hash_hex,snapshot_json,rendered_content,template_version,create_by,create_time FROM prop_shipment_file WHERE shipment_id=? ORDER BY file_id", [shipmentId]) : [],
    products: await db.query(`SELECT product_id,manufacturing_no,active_manufacturing_no,initial_production_inspection_passed,first_shipment_date,lifecycle_base_month,baseline_shipment_id,external_first_shipment_fact_id,name_adopted_shipment_id,external_product_name,scrapped_time,deleted_time FROM prop_product WHERE product_id IN (${ph}) ORDER BY product_id`, inProducts),
  });
}
function stableFixture(before: any, after: any): boolean {
  const keys = ["order", "orderLines", "orderOperations", "orderCreateRequests", "shipment", "shipmentProducts", "reservations", "relations", "files", "products"];
  return keys.every((key) => {
    if (key === "orderOperations") {
      return JSON.stringify((before[key] || []).map((x: any) => [x.operation_type, x.description])) === JSON.stringify((after[key] || []).map((x: any) => [x.operation_type, x.description]));
    }
    return JSON.stringify(before[key] || []) === JSON.stringify(after[key] || []);
  });
}
function preparedRevision(snapshot: any): number {
  return Number(snapshot?.shipment?.[0]?.revision || 0);
}

async function cleanupFixture(db: Db, ids: any): Promise<any> {
  const statements: Array<{ name: string; sql: string; params: unknown[] }> = [];
  const { orderId, shipmentId, productIds, partIds } = ids;
  const p = productIds.length ? productIds : [-1];
  const ph = p.map(() => "?").join(",");
  if (shipmentId) {
    statements.push({ name: "work_disposition.by_relation", sql: "DELETE FROM prop_work_disposition WHERE relation_id IN (SELECT relation_id FROM prop_product_order_relation WHERE shipment_id=?)", params: [shipmentId] });
    statements.push({ name: "relation", sql: "DELETE FROM prop_product_order_relation WHERE shipment_id=?", params: [shipmentId] });
    statements.push({ name: "file", sql: "DELETE FROM prop_shipment_file WHERE shipment_id=?", params: [shipmentId] });
    statements.push({ name: "reservation", sql: "DELETE FROM prop_shipment_reservation WHERE shipment_id=?", params: [shipmentId] });
    statements.push({ name: "shipment_product", sql: "DELETE FROM prop_shipment_product WHERE shipment_id=?", params: [shipmentId] });
  }
  if (orderId) {
    statements.push({ name: "order_create_request", sql: "DELETE FROM prop_order_create_request WHERE order_id=?", params: [orderId] });
    statements.push({ name: "order_operation", sql: "DELETE FROM prop_order_operation WHERE order_id=?", params: [orderId] });
    statements.push({ name: "order_line", sql: "DELETE FROM prop_order_line WHERE order_id=?", params: [orderId] });
  }
  statements.push({ name: "first_shipment_fact", sql: `DELETE FROM prop_product_first_shipment_fact WHERE product_id IN (${ph})`, params: p });
  statements.push({ name: "inspection", sql: `DELETE FROM prop_inspection WHERE product_id IN (${ph})`, params: p });
  statements.push({ name: "intake_item", sql: `DELETE FROM prop_intake_item WHERE product_id IN (${ph})`, params: p });
  statements.push({ name: "production_event", sql: `DELETE FROM prop_production_event WHERE product_id IN (${ph})`, params: p });
  statements.push({ name: "reception", sql: `DELETE FROM prop_reception WHERE product_id IN (${ph})`, params: p });
  statements.push({ name: "return_item", sql: `DELETE FROM prop_return_item WHERE product_id IN (${ph})`, params: p });
  statements.push({ name: "product_binding", sql: `DELETE FROM prop_product_binding WHERE product_id IN (${ph})`, params: p });
  statements.push({ name: "product_baseline_detach", sql: `UPDATE prop_product SET first_shipment_date=NULL,lifecycle_base_month=NULL,baseline_shipment_id=NULL,external_first_shipment_fact_id=NULL,name_adopted_shipment_id=NULL WHERE product_id IN (${ph})`, params: p });
  if (shipmentId) statements.push({ name: "shipment", sql: "DELETE FROM prop_shipment WHERE shipment_id=?", params: [shipmentId] });
  if (orderId) statements.push({ name: "order", sql: "DELETE FROM prop_order WHERE order_id=?", params: [orderId] });
  const parts = partIds.length ? partIds : [-1];
  const pph = parts.map(() => "?").join(",");
  statements.push({ name: "part_item", sql: `DELETE FROM prop_part_item WHERE part_id IN (${pph})`, params: parts });
  statements.push({ name: "product", sql: `DELETE FROM prop_product WHERE product_id IN (${ph})`, params: p });

  writeJson("cleanup/cleanup-plan.json", {
    isolationId, generatedAt: new Date().toISOString(), database: envDb().database,
    statements: statements.map((s) => ({ name: s.name, sql: s.sql, params: s.params })),
  });
  const dryRun: any[] = [];
  for (const s of statements) {
    if (/^DELETE/i.test(s.sql)) {
      const select = s.sql.replace(/^DELETE FROM /i, "SELECT COUNT(*) c FROM ");
      const countRows = await db.query<{ c: number }>(select, s.params);
      dryRun.push({ name: s.name, expectedAffected: Number(countRows[0]?.c ?? 0), sql: s.sql, params: s.params });
    }
  }
  writeJson("cleanup/dry-run.json", { isolationId, generatedAt: new Date().toISOString(), counts: dryRun });

  const executed: any[] = [];
  await db.query("START TRANSACTION");
  try {
    for (const s of statements) {
      const result = await db.execute(s.sql, s.params);
      executed.push({ name: s.name, affectedRows: Number(result.affectedRows ?? 0) });
    }
    await db.query("COMMIT");
    const resultDoc = { isolationId, committed: true, executed, finishedAt: new Date().toISOString() };
    writeJson("cleanup/cleanup-result.json", resultDoc);
    return resultDoc;
  } catch (error) {
    await db.query("ROLLBACK").catch(() => undefined);
    const resultDoc = { isolationId, committed: false, executed, error: error instanceof Error ? error.message : String(error), finishedAt: new Date().toISOString() };
    writeJson("cleanup/cleanup-result.json", resultDoc);
    throw error;
  }
}

async function main(): Promise<void> {
  let seedDb: Db | null = null;
  let readDb: Db | null = null;
  let browser: Browser | null = null;
  let adminCtx: BrowserContext | null = null;
  let admin1Ctx: BrowserContext | null = null;
  let adminPage: Page | null = null;
  let admin1Page: Page | null = null;
  const ids: any = {
    orderId: 0, shipmentId: 0, productIds: [], partIds: [], bindingIds: [],
    customerOrderNo: `${isolationId}-ORDER`, colorNote: `${isolationId}-COLOR`, productNos: [],
  };
  let beforeCounts: Record<string, number> = {};
  let fatal: string | null = null;
  let cleanupResult: any = null;

  try {
    seedDb = await connectDb(envDb());
    readDb = await connectDb(readonlyDb());

    const identity = await readDb.query<any>("SELECT CURRENT_USER() currentUser, DATABASE() db, VERSION() version");
    let updateDenied = false;
    let updateError = "";
    try { await readDb.execute("UPDATE prop_order SET remark=remark WHERE order_id=-1"); }
    catch (error: any) { updateDenied = Number(error?.errno) === 1142 || /denied/i.test(String(error?.message)); updateError = String(error?.message || error); }
    const grants = await readDb.query<any>("SHOW GRANTS FOR CURRENT_USER()");
    writeJson("db/readonly-db-probe.json", { identity, grants, updateDenied, updateError, principal: readonlyDb().user, database: readonlyDb().database });
    check("RO-DB-PROBE", updateDenied && /qf_order_ro@/i.test(JSON.stringify(identity)), "只读数据库账号连接成功且写操作被 MySQL 拒绝", ["db/readonly-db-probe.json"]);

    beforeCounts = await globalCounts(readDb);
    writeJson("seed/before-snapshot.json", { isolationId, capturedAt: new Date().toISOString(), database: readonlyDb().database, counts: beforeCounts });

    const adminToken = await apiLogin("admin", "admin123");
    const admin1Token = await apiLogin("admin1", "admin123");

    browser = await chromium.launch({ headless: (process.env.HEADLESS || "true") === "true" });
    adminCtx = await browser.newContext({ baseURL: baseUrl, locale: "zh-CN" });
    await adminCtx.tracing.start({ screenshots: true, snapshots: true });
    adminPage = await loginUi(adminCtx, "admin", "admin123");
    const adminMenu = await menuText(adminPage);
    await screenshot(adminPage, "ui/admin/admin-home.png");
    check("UI-ADMIN-MENU", /订单管理|注文/.test(adminMenu), `admin 顶部菜单：${adminMenu.slice(0, 180)}`, ["ui/admin/admin-home.png"]);

    await seedOrderViaUi(adminPage, ids.customerOrderNo, ids.colorNote, 2);
    const created = await createOrderViaUi(adminPage, ids.customerOrderNo);
    ids.orderId = created.orderId;
    await adminPage.waitForTimeout(1500);
    await screenshot(adminPage, "ui/admin/order-created.png");

    const orderRows = await readDb.query<any>("SELECT order_id,order_no,generated_no,customer_order_no,order_status,revision FROM prop_order WHERE order_id=?", [ids.orderId]);
    must(orderRows.length === 1, `只读库未查询到 UI 创建的订单 ${ids.orderId}`);
    const lines = await readDb.query<any>("SELECT line_id,product_name_id,product_name,color_note,quantity FROM prop_order_line WHERE order_id=? ORDER BY line_id", [ids.orderId]);
    const totalQuantity = lines.reduce((sum: number, line: any) => sum + Number(line.quantity || 0), 0);
    writeJson("db/order-created.json", { order: orderRows, lines, totalQuantity });
    check("UI-ORDER-CREATE", orderRows[0].customer_order_no === ids.customerOrderNo && lines.length === 1 && totalQuantity === 2, "admin 通过真实 UI 创建订单，只读库快照与请求一致", ["ui/admin/order-created.png", "api/order-create-ui-request.json", "api/order-create-ui-response.json", "db/order-created.json"]);

    const productNames = await readDb.query<any>("SELECT data_id,display_value,status FROM prop_base_data WHERE data_type='external_product_name' AND status='0' ORDER BY data_id");
    const chosenName = productNames.find((x) => x.display_value === "一命多助")?.display_value;
    must(chosenName, "只读库未找到启用的产品名「一命多助」");

    const maxM = await seedDb.query<any>("SELECT COALESCE(MAX(CAST(SUBSTRING(m_no,2) AS UNSIGNED)),0) n FROM prop_product WHERE m_no REGEXP '^M[0-9]{6}$'");
    let mSeq = Number(maxM[0]?.n || 0);
    for (let i = 1; i <= 3; i += 1) {
      const no = `${isolationId}-P${i}`;
      ids.productNos.push(no);
      mSeq += 1;
      const mNo = `M${String(mSeq).padStart(6, "0")}`;
      const productInsert = await seedDb.execute(
        `INSERT INTO prop_product
          (manufacturing_no,active_manufacturing_no,m_no,storage_path,deleted_time,deleted_by,create_by,create_time,remark,
           initial_production_inspection_passed,external_product_name,scrapped_time)
         VALUES (?,?,?,NULL,NULL,NULL,'F4-QF',NOW(),?,1,?,NULL)`,
        [no, no, mNo, `QF4 隔离夹具 ${isolationId}`, chosenName],
      );
      const productId = Number(productInsert.insertId);
      ids.productIds.push(productId);
      const partNo = `${no}-BODY`;
      const partInsert = await seedDb.execute(
        `INSERT INTO prop_part_item
          (part_no,active_part_no,part_type,source_type,number_scope,current_profile_id,current_profile_version_id,create_by,create_time,remark)
         VALUES (?,?,'jacket','assembly','jacket',1,1,'F4-QF',NOW(),?)`,
        [partNo, partNo, `QF4 隔离 Product ${productId}`],
      );
      const partId = Number(partInsert.insertId);
      ids.partIds.push(partId);
      const bindingInsert = await seedDb.execute(
        `INSERT INTO prop_product_binding
          (product_id,part_id,slot_type,active_slot_key,active_part_key,started_by,started_time)
         VALUES (?,?,'body',?,?,'F4-QF',NOW())`,
        [productId, partId, `${productId}:body`, String(partId)],
      );
      ids.bindingIds.push(Number(bindingInsert.insertId));
    }

    const seedManifestPath = writeJson("seed/seed-manifest.json", {
      isolationId, runId, changeId, commit, database: envDb().database, seedVersion: "QF4-REAL-V1",
      createdVia: "admin UI order + exact SQL product fixture",
      entities: {
        order: { id: ids.orderId, customerOrderNo: ids.customerOrderNo, quantity: 2 },
        shipment: { id: null },
        products: ids.productIds.map((id: number, index: number) => ({ id, manufacturingNo: ids.productNos[index], intendedRole: index === 2 ? "capacity-overflow-negative" : "valid-shipment-product" })),
        partItems: ids.partIds,
        bindings: ids.bindingIds,
      },
      externalFiles: [],
      cleanupPlan: "cleanup/cleanup-plan.json",
      createdAt: new Date().toISOString(),
    });
    const productsSnapshot = await readDb.query<any>(`SELECT product_id,manufacturing_no,active_manufacturing_no,initial_production_inspection_passed,first_shipment_date,baseline_shipment_id,external_product_name,scrapped_time,deleted_time FROM prop_product WHERE product_id IN (${ids.productIds.map(() => "?").join(",")}) ORDER BY product_id`, ids.productIds);
    writeJson("seed/seed-verification.json", { products: productsSnapshot, count: productsSnapshot.length });
    check("SEED-ISOLATION", productsSnapshot.length === 3 && productsSnapshot.every((x) => x.initial_production_inspection_passed === 1 && !x.first_shipment_date && !x.baseline_shipment_id), `创建 3 个唯一 QF4 产品夹具：${ids.productNos.join(", ")}`, ["seed/seed-manifest.json", "seed/seed-verification.json"]);

    await adminPage.goto("/orders/index");
    await adminPage.locator(".ant-table").waitFor({ state: "visible", timeout: 20000 });
    await adminPage.waitForTimeout(800);
    const row = adminPage.locator("tr.ant-table-row", { hasText: ids.customerOrderNo }).first();
    const listVisible = await row.isVisible().catch(() => false);
    const listRowCount = await adminPage.locator("tr.ant-table-row").count();
    await screenshot(adminPage, "ui/admin/order-list.png");
    check("UI-ORDER-LIST", listVisible && listRowCount > 0, `admin 订单列表可见本轮订单，表格行数=${listRowCount}`, ["ui/admin/order-list.png"]);

    await adminPage.goto(`/orders/${ids.orderId}`);
    await adminPage.locator(".order-detail-page").waitFor({ state: "visible", timeout: 20000 });
    await adminPage.waitForTimeout(800);
    const detailText = (await adminPage.locator("body").innerText()).replace(/\s+/g, " ");
    await screenshot(adminPage, "ui/admin/order-detail.png");
    check("UI-ORDER-DETAIL", detailText.includes(ids.customerOrderNo), "admin 订单详情页显示本轮订单号", ["ui/admin/order-detail.png"]);

    await adminPage.goto(`/orders/${ids.orderId}`);
    await adminPage.locator(".order-detail-page").waitFor({ state: "visible", timeout: 20000 });
    await adminPage.waitForTimeout(800);
    const createShipmentResponsePromise = adminPage.waitForResponse((r) => new URL(r.url()).pathname === `/dev-api/prop/order/${ids.orderId}/shipments` && r.request().method() === "POST", { timeout: 30000 });
    await adminPage.locator("button", { hasText: /出\s*荷/ }).first().click();
    const createShipmentResponse = await createShipmentResponsePromise;
    const createShipmentText = await createShipmentResponse.text();
    const createShipmentBody = JSON.parse(createShipmentText || "{}");
    writeJson("api/shipment-create-ui-request.json", createShipmentResponse.request().postDataJSON());
    writeJson("api/shipment-create-ui-response.json", createShipmentBody);
    must(Number(createShipmentBody.code) === 200, `UI 创建寄送失败：${createShipmentBody.msg || createShipmentText}`);
    const drawer = adminPage.locator(".prop-shipment-drawer");
    await drawer.waitFor({ state: "visible", timeout: 15000 });
    await adminPage.waitForTimeout(900);
    ids.shipmentId = Number(createShipmentBody.data?.shipmentId ?? createShipmentBody.data?.shipment?.shipmentId ?? 0);
    if (!ids.shipmentId) {
      const found = await readDb.query<any>("SELECT shipment_id FROM prop_shipment WHERE order_id=? AND deleted_time IS NULL ORDER BY shipment_id DESC LIMIT 1", [ids.orderId]);
      ids.shipmentId = Number(found[0]?.shipment_id || 0);
    }
    must(ids.shipmentId > 0, "UI 创建寄送成功但未取得 shipmentId");
    writeJson("seed/seed-manifest.json", { ...JSON.parse(readFileSync(seedManifestPath, "utf8")), entities: { ...JSON.parse(readFileSync(seedManifestPath, "utf8")).entities, shipment: { id: ids.shipmentId } } });
    await screenshot(adminPage, "ui/admin/shipment-created.png");
    check("UI-SHIPMENT-CREATE", true, `admin 通过订单详情「出荷」创建寄送，shipmentId=${ids.shipmentId}`, ["ui/admin/shipment-created.png", "api/shipment-create-ui-request.json", "api/shipment-create-ui-response.json"]);

    const singleEntry = drawer.locator(".ant-radio-button-wrapper", { hasText: "1件ずつ登録" });
    await singleEntry.click();
    const scanInput = drawer.getByPlaceholder("製造番号を読み取るか入力して、Enterキーで追加");
    const addResponsePromise = adminPage.waitForResponse((r) => new URL(r.url()).pathname === `/dev-api/prop/shipment/${ids.shipmentId}/products` && r.request().method() === "POST", { timeout: 20000 });
    await scanInput.fill(ids.productNos[0]);
    await scanInput.press("Enter");
    const addResponse = await addResponsePromise;
    const addText = await addResponse.text();
    const addBody = JSON.parse(addText || "{}");
    writeJson("api/shipment-add-product-ui.json", { request: addResponse.request().postDataJSON(), response: addBody });
    must(Number(addBody.code) === 200 && (addBody.data?.added || []).includes(ids.productNos[0]), `UI 添加产品失败：${addText}`);
    await adminPage.waitForTimeout(700);

    const addSecond = await api(adminToken, "POST", `/prop/shipment/${ids.shipmentId}/products`, { revision: Number(addBody.data?.shipment?.revision ?? 1), manufacturingNo: ids.productNos[1] }, "API添加第二个有效产品");
    if (addSecond.code !== 200) {
      const shipmentNow = await api(adminToken, "GET", `/prop/shipment/${ids.shipmentId}`, undefined, "读取寄送当前 revision");
      const retry = await api(adminToken, "POST", `/prop/shipment/${ids.shipmentId}/products`, { revision: Number(shipmentNow.data?.revision), manufacturingNo: ids.productNos[1] }, "API重试添加第二个有效产品");
      must(retry.code === 200 && (retry.data?.added || []).includes(ids.productNos[1]), `添加第二个产品失败：${retry.msg}`);
    } else {
      must((addSecond.data?.added || []).includes(ids.productNos[1]), `第二个产品未加入：${addSecond.rawText}`);
    }
    const shipmentBeforeOverflow = await api(adminToken, "GET", `/prop/shipment/${ids.shipmentId}`, undefined, "读取超限前寄送 revision");
    const overflow = await api(adminToken, "POST", `/prop/shipment/${ids.shipmentId}/products`, { revision: Number(shipmentBeforeOverflow.data?.revision), manufacturingNo: ids.productNos[2] }, "API尝试加入第三个产品触发容量上限");
    writeJson("api/capacity-overflow.json", overflow);
    check("ORD-DATA-CAPACITY", overflow.code === 200 && (overflow.data?.added || []).length === 0 && (overflow.data?.failures || []).length === 1, `订单数量 2，已加入 2 个产品；第 3 个被拒绝且 added 为空，原因=${(overflow.data?.failures || [])[0]?.reason || overflow.msg}`, ["api/capacity-overflow.json"]);
    const beforeOverflowSnapshot = await fixtureSnapshot(readDb, ids);
    writeJson("db/capacity-after-overflow.json", beforeOverflowSnapshot);
    const p3InShipment = beforeOverflowSnapshot.shipmentProducts.filter((x: any) => Number(x.product_id) === ids.productIds[2]);
    const p3Reserved = beforeOverflowSnapshot.reservations.filter((x: any) => Number(x.product_id) === ids.productIds[2]);
    check("ORD-DATA-NO-PARTIAL-WRITE", p3InShipment.length === 0 && p3Reserved.length === 0, "超限产品未写入 shipment_product，也未产生 reservation", ["db/capacity-after-overflow.json"]);

    const preSave = await api(adminToken, "GET", `/prop/shipment/${ids.shipmentId}`, undefined, "读取寄送保存前 revision");
    const shipDate = new Date().toISOString().slice(0, 10);
    const savedFields = await api(adminToken, "PUT", `/prop/shipment/${ids.shipmentId}`, {
      revision: Number(preSave.data?.revision), fields: ["carrier", "shipDate", "boxCount"], carrier: "yamato", shipDate, boxCount: 1, saveMode: "auto",
    }, "保存承运商/寄送日期/箱数");
    must(savedFields.code === 200, `保存物流字段失败：${savedFields.msg}`);
    const persistedShipment = await readDb.query<any>("SELECT shipment_id,order_id,shipment_no,status,carrier,ship_date,box_count,revision,confirmed_by,confirmed_time FROM prop_shipment WHERE shipment_id=?", [ids.shipmentId]);
    writeJson("db/shipment-fields-saved.json", persistedShipment);
    check("API-SHIPMENT-SAVE", persistedShipment.length === 1 && persistedShipment[0].carrier === "yamato" && persistedShipment[0].status === "preparing", "API 保存物流字段后只读库可见 carrier=yamato、status=preparing", ["api/api-call-log.json", "db/shipment-fields-saved.json"]);

    const prepare = await api(adminToken, "GET", `/prop/shipment/${ids.shipmentId}/documents/prepare?type=waybill`, undefined, "面单准备");
    must(prepare.code === 200, `面单准备失败：${prepare.msg}`);
    const waybillRequest = { requestId: randomUUID(), type: "waybill", issueDate: shipDate, revision: Number(prepare.data?.revision), copies: 2, sourceToken: prepare.data?.sourceToken, overrides: prepare.data?.defaults };
    const waybillCreated = await api(adminToken, "POST", `/prop/shipment/${ids.shipmentId}/documents`, waybillRequest, "生成面单 XLSX");
    must(waybillCreated.code === 200, `生成面单失败：${waybillCreated.msg}`);
    const waybillFile = waybillCreated.data?.file || waybillCreated.data;
    const waybillFileId = Number(waybillFile?.fileId ?? waybillFile?.file_id ?? 0);
    must(waybillFileId > 0, `面单生成响应缺少 fileId：${waybillCreated.rawText}`);
    const waybillBinary = await fetch(`${apiBase}/prop/shipment/${ids.shipmentId}/files/${waybillFileId}/content`, { headers: { Authorization: `Bearer ${adminToken}` } });
    must(waybillBinary.ok, `下载面单失败：HTTP ${waybillBinary.status}`);
    const waybillBytes = Buffer.from(await waybillBinary.arrayBuffer());
    const waybillPath = writeText("file/waybill.xlsx", waybillBytes);
    const xlsxInspection = JSON.parse(execFileSync("py", ["-3.11", "-c", "import openpyxl,sys,json; w=openpyxl.load_workbook(sys.argv[1],data_only=True); print(json.dumps({'sheets':[s.title for s in w.worksheets],'maxRows':[s.max_row for s in w.worksheets],'maxCols':[s.max_column for s in w.worksheets]},ensure_ascii=False))", waybillPath], { encoding: "utf8" }));
    const xlsxMagic = waybillBytes[0] === 0x50 && waybillBytes[1] === 0x4b;
    const waybillMeta = await readDb.query<any>("SELECT file_id,shipment_id,file_type,version,request_id,HEX(payload_hash) payload_hash_hex,snapshot_json,rendered_content,template_version FROM prop_shipment_file WHERE shipment_id=? AND file_id=?", [ids.shipmentId, waybillFileId]);
    writeJson("file/waybill-inspection.json", { downloadedPath: evidenceRel(waybillPath), bytes: waybillBytes.length, sha256: createHash("sha256").update(waybillBytes).digest("hex"), xlsxMagic, xlsxInspection, databaseRow: waybillMeta });
    check("ORD-FILE-WAYBILL", waybillMeta.length === 1 && waybillMeta[0].file_type === "waybill" && xlsxMagic && xlsxInspection.sheets.length > 0 && waybillMeta[0].template_version && String(waybillMeta[0].payload_hash_hex).length === 64, `面单可打开为 XLSX，工作表=${xlsxInspection.sheets.join(",")}，version=${waybillMeta[0]?.version}`, ["api/api-call-log.json", "db/shipment-fields-saved.json", "file/waybill.xlsx", "file/waybill-inspection.json"]);

    admin1Ctx = await browser.newContext({ baseURL: baseUrl, locale: "zh-CN" });
    await admin1Ctx.tracing.start({ screenshots: true, snapshots: true });
    admin1Page = await loginUi(admin1Ctx, "admin1", "admin123");
    const admin1Menu = await menuText(admin1Page);
    await screenshot(admin1Page, "ui/admin1/admin1-home.png");
    check("UI-ADMIN1-MENU-DENY", !/订单管理|注文一覧|注文管理/.test(admin1Menu), `admin1 顶部菜单不含订单管理：${admin1Menu.slice(0, 180)}`, ["ui/admin1/admin1-home.png"]);
    await admin1Page.goto("/orders/index");
    await admin1Page.waitForTimeout(1800);
    await screenshot(admin1Page, "ui/admin1/admin1-direct-orders.png");
    check("UI-ADMIN1-DIRECT-DENY", admin1Page.url().includes("/404"), `admin1 直接访问 /orders/index 跳转到 ${admin1Page.url()}`, ["ui/admin1/admin1-direct-orders.png"]);

    const authBefore = await fixtureSnapshot(readDb, ids);
    const revision = preparedRevision(authBefore);
    const unauthorizedCalls = [
      await api(admin1Token, "GET", "/prop/order/list?pageNum=1&pageSize=10", undefined, "admin1订单列表拒绝"),
      await api(admin1Token, "GET", `/prop/order/${ids.orderId}`, undefined, "admin1订单详情拒绝"),
      await api(admin1Token, "POST", "/prop/order", { requestId: randomUUID(), customerOrderNo: `${isolationId}-DENIED`, orderDate: shipDate, orderType: "sale", customerType: "direct", orderingParty: { mode: "select", id: 1 }, recipient: { mode: "select", id: 1 }, billingParty: { mode: "select", id: 1 }, deliveryAddress: { mode: "select", id: 1 }, deliveryContact: { mode: "select", id: 1 }, lines: [{ productNameId: 1, productName: "一命多助", quantity: 1 }] }, "admin1创建订单拒绝"),
      await api(admin1Token, "GET", `/prop/shipment/${ids.shipmentId}`, undefined, "admin1寄送详情拒绝"),
      await api(admin1Token, "GET", `/prop/shipment/${ids.shipmentId}/documents/prepare?type=waybill`, undefined, "admin1面单准备拒绝"),
      await api(admin1Token, "PUT", `/prop/shipment/${ids.shipmentId}`, { revision, fields: ["boxCount"], boxCount: 9, saveMode: "auto" }, "admin1修改寄送拒绝"),
      await api(admin1Token, "POST", `/prop/shipment/${ids.shipmentId}/products`, { revision, manufacturingNo: ids.productNos[2] }, "admin1添加产品拒绝"),
      await api(admin1Token, "POST", `/prop/shipment/${ids.shipmentId}/confirm`, { revision, trackingNumbers: ["QF4-DENIED"] }, "admin1确认寄送拒绝"),
    ];
    const authAfter = await fixtureSnapshot(readDb, ids);
    writeJson("permission/admin1-api-denied.json", unauthorizedCalls);
    writeJson("permission/admin1-db-before.json", authBefore);
    writeJson("permission/admin1-db-after.json", authAfter);
    check("ORD-AUTH-API-DENY", unauthorizedCalls.every((r) => r.code === 403), `admin1 对订单/寄送读写接口全部返回业务 code=403，共 ${unauthorizedCalls.length} 个请求`, ["permission/admin1-api-denied.json"]);
    check("ORD-AUTH-NO-SIDE-EFFECT", stableFixture(authBefore, authAfter), "admin1 被拒绝请求前后夹具、关系、文件、占用和产品基准完全一致", ["permission/admin1-db-before.json", "permission/admin1-db-after.json", "permission/admin1-api-denied.json"]);
    const anon = await api("", "GET", `/prop/shipment/${ids.shipmentId}`, undefined, "匿名读取寄送拒绝");
    writeJson("permission/anonymous-denied.json", anon);
    check("ORD-AUTH-ANON-DENY", anon.code === 401 || anon.status === 401, `未登录读取寄送返回 HTTP=${anon.status} code=${anon.code}`, ["permission/anonymous-denied.json"]);

    const drawerForConfirm = await openShipmentDrawer(adminPage, ids.orderId);
    const confirmResponsePromise = adminPage.waitForResponse((r) => new URL(r.url()).pathname === `/dev-api/prop/shipment/${ids.shipmentId}/confirm` && r.request().method() === "POST", { timeout: 30000 });
    await drawerForConfirm.locator(".footer button", { hasText: /発送を確定/ }).click();
    await adminPage.waitForTimeout(600);
    const confirmModal = adminPage.locator(".ant-modal:visible").filter({ hasText: "送り状ナンバーを追加して発送を確定" }).last();
    await confirmModal.waitFor({ state: "visible", timeout: 12000 });
    await confirmModal.getByRole("button", { name: "送り状ナンバーを追加" }).click();
    await confirmModal.locator(".tracking-row input").first().fill(`QF4-TRK-${stamp}`);
    await confirmModal.getByRole("button", { name: /発送を確定してメールを生成/ }).click();
    const confirmResponse = await confirmResponsePromise;
    const confirmText = await confirmResponse.text();
    const confirmBody = JSON.parse(confirmText || "{}");
    writeJson("api/shipment-confirm-ui-request.json", confirmResponse.request().postDataJSON());
    writeJson("api/shipment-confirm-ui-response.json", confirmBody);
    must(Number(confirmBody.code) === 200, `UI 确认寄送失败：${confirmBody.msg || confirmText}`);
    await adminPage.waitForTimeout(1800);
    await screenshot(adminPage, "ui/admin/shipment-confirmed.png");

    const afterConfirm = await fixtureSnapshot(readDb, ids);
    writeJson("db/after-confirm.json", afterConfirm);
    const shipmentRow = afterConfirm.shipment[0];
    const relationProducts = afterConfirm.relations.filter((r: any) => Number(r.delivery_valid) === 1).map((r: any) => Number(r.product_id)).sort((a: number, b: number) => a - b);
    const expectedProducts = ids.productIds.slice(0, 2).map(Number).sort((a: number, b: number) => a - b);
    const productBaselinesOk = afterConfirm.products.slice(0, 2).every((p: any) => p.first_shipment_date === shipmentRow?.ship_date && Number(p.baseline_shipment_id) === ids.shipmentId && p.lifecycle_base_month);
    const mailFiles = afterConfirm.files.filter((f: any) => f.file_type === "mail");
    const waybillFiles = afterConfirm.files.filter((f: any) => f.file_type === "waybill");
    check("ORD-STATE-CONFIRM", shipmentRow?.status === "shipped" && shipmentRow?.confirmed_by === "admin" && shipmentRow?.confirmed_time, `确认后 shipment.status=shipped，confirmed_by=${shipmentRow?.confirmed_by}，confirmed_time=${shipmentRow?.confirmed_time}`, ["ui/admin/shipment-confirmed.png", "api/shipment-confirm-ui-response.json", "db/after-confirm.json"]);
    check("ORD-STATE-RELATION", JSON.stringify(relationProducts) === JSON.stringify(expectedProducts) && afterConfirm.shipmentProducts.length === 2 && afterConfirm.reservations.length === 0, `关系集合=[${relationProducts.join(",")}] 与寄送产品集合一致，reservation=0`, ["db/after-confirm.json"]);
    check("ORD-STATE-FIRST-SHIPMENT", productBaselinesOk, "两个产品均写入首次寄送日期、生命周期基准月与 baseline_shipment_id", ["db/after-confirm.json"]);
    check("ORD-STATE-ORDER-ACTIVE", afterConfirm.order[0]?.order_status === "active", `确认后订单状态=${afterConfirm.order[0]?.order_status}`, ["db/after-confirm.json"]);

    const mail = mailFiles[0];
    must(mail, "确认寄送后未生成 mail 文件");
    const mailHtmlPath = writeText("file/mail.html", String(mail.rendered_content || ""));
    let mailSnapshot: any = {};
    try { mailSnapshot = JSON.parse(mail.snapshot_json); } catch { mailSnapshot = {}; }
    const mailMetaOk = mailFiles.length === 1 && mail.request_id && String(mail.payload_hash_hex).length === 64 && mail.template_version && mail.snapshot_json && String(mail.rendered_content).length > 0;
    const waybillMetaOk = waybillFiles.length === 1 && waybillFiles[0].request_id && String(waybillFiles[0].payload_hash_hex).length === 64 && waybillFiles[0].template_version && waybillFiles[0].snapshot_json;
    writeJson("file/file-metadata.json", { mailFiles, waybillFiles, mailSnapshot, mailHtmlPath: evidenceRel(mailHtmlPath) });
    check("ORD-FILE-MAIL", Boolean(mailMetaOk && String(mail.snapshot_json).includes(String(shipmentRow.shipment_no))), `mail 文件 version=${mail.version}，template_version=${mail.template_version}，snapshot 绑定 shipment=${shipmentRow.shipment_no}`, ["api/shipment-confirm-ui-response.json", "db/after-confirm.json", "file/mail.html", "file/file-metadata.json"]);
    check("ORD-FILE-TRACEABLE", Boolean(waybillMetaOk), "waybill 与 mail 均具备 request_id、64 位 payload_hash、template_version 和 snapshot_json", ["db/after-confirm.json", "file/waybill-inspection.json", "file/file-metadata.json"]);

    const repeatBefore = await fixtureSnapshot(readDb, ids);
    const repeat = await api(adminToken, "POST", `/prop/shipment/${ids.shipmentId}/confirm`, { revision: Number(shipmentRow?.revision), trackingNumbers: [`QF4-TRK-${stamp}`] }, "重复确认寄送");
    const repeatAfter = await fixtureSnapshot(readDb, ids);
    writeJson("concurrency/reconfirm-before.json", repeatBefore);
    writeJson("concurrency/reconfirm-response.json", repeat);
    writeJson("concurrency/reconfirm-after.json", repeatAfter);
    const stable = stableFixture(repeatBefore, repeatAfter);
    check("ORD-IDEMPOTENCY-CONFIRM", repeat.code === 200 && stable, `重复确认 code=200，关系/文件/基准/占用数量不变=${stable}`, ["concurrency/reconfirm-before.json", "concurrency/reconfirm-response.json", "concurrency/reconfirm-after.json"]);

    await adminPage.goto(`/orders/${ids.orderId}`);
    await adminPage.locator(".order-detail-page").waitFor({ state: "visible", timeout: 20000 });
    await adminPage.waitForTimeout(1200);
    const finalUiText = (await adminPage.locator("body").innerText()).replace(/\s+/g, " ");
    await screenshot(adminPage, "ui/admin/final-order-detail.png");
    writeJson("ui/admin/final-order-detail-text.json", { url: adminPage.url(), text: finalUiText, shipmentNo: shipmentRow.shipment_no });
    const uiFinalProductsOk = ids.productNos.slice(0, 2).every((no: string) => finalUiText.includes(no));
    check("UI-SHIPMENT-FINAL", finalUiText.includes("発送確定済") && finalUiText.includes(`QF4-TRK-${stamp}`) && uiFinalProductsOk, "最终订单详情显示「発送確定済」、送り状ナンバー和两个关联制造番号", ["ui/admin/final-order-detail.png", "ui/admin/final-order-detail-text.json"]);

    const apiOrder = await api(adminToken, "GET", `/prop/order/${ids.orderId}`, undefined, "API复核订单详情");
    const apiShipment = await api(adminToken, "GET", `/prop/shipment/${ids.shipmentId}`, undefined, "API复核寄送详情");
    writeJson("api/final-order-detail.json", apiOrder);
    writeJson("api/final-shipment-detail.json", apiShipment);
    check("API-FINAL-CONSISTENCY", apiOrder.code === 200 && apiShipment.code === 200 && apiShipment.data?.status === "shipped" && apiShipment.data?.products?.length === 2, `API 复核订单 code=${apiOrder.code}，寄送 status=${apiShipment.data?.status}，产品数=${apiShipment.data?.products?.length}`, ["api/final-order-detail.json", "api/final-shipment-detail.json"]);

    unconfirmed("ORD-AUTH-READONLY-APP", "当前系统仅配置 admin 与 admin1 两类应用账号，没有订单只读应用角色；只读数据库账号已验证，但不能替代应用只读角色断言", ["permission/admin1-api-denied.json", "db/readonly-db-probe.json"]);
  } catch (error) {
    fatal = error instanceof Error ? `${error.message}\n${error.stack || ""}` : String(error);
    failed("F4-REAL-EXECUTION", `执行中断：${fatal.split("\n")[0]}`, []);
    writeJson("runtime/fatal-error.json", { error: fatal, at: new Date().toISOString(), ids });
  } finally {
    if (adminCtx) {
      const trace = path.join(evidenceRoot, "ui/admin/admin-f4-trace.zip");
      await adminCtx.tracing.stop({ path: trace }).catch(() => undefined);
      await adminCtx.close().catch(() => undefined);
    }
    if (admin1Ctx) {
      const trace = path.join(evidenceRoot, "ui/admin1/admin1-f4-trace.zip");
      await admin1Ctx.tracing.stop({ path: trace }).catch(() => undefined);
      await admin1Ctx.close().catch(() => undefined);
    }
    if (browser) await browser.close().catch(() => undefined);

    if (seedDb) {
      try {
        cleanupResult = await cleanupFixture(seedDb, ids);
        const afterCounts = readDb ? await globalCounts(readDb) : {};
        const keys = Object.keys(beforeCounts);
        const deltas = Object.fromEntries(keys.map((k) => [k, Number(afterCounts[k] || 0) - Number(beforeCounts[k] || 0)]));
        const residual = {
          order: ids.orderId ? await seedDb.query("SELECT order_id,customer_order_no FROM prop_order WHERE order_id=?", [ids.orderId]) : [],
          shipment: ids.shipmentId ? await seedDb.query("SELECT shipment_id FROM prop_shipment WHERE shipment_id=?", [ids.shipmentId]) : [],
          products: ids.productIds.length ? await seedDb.query(`SELECT product_id,manufacturing_no FROM prop_product WHERE product_id IN (${ids.productIds.map(() => "?").join(",")})`, ids.productIds) : [],
          parts: ids.partIds.length ? await seedDb.query(`SELECT part_id FROM prop_part_item WHERE part_id IN (${ids.partIds.map(() => "?").join(",")})`, ids.partIds) : [],
        };
        writeJson("cleanup/after-snapshot.json", { isolationId, capturedAt: new Date().toISOString(), counts: afterCounts, deltaFromBefore: deltas });
        writeJson("cleanup/residual-check.json", residual);
        const noResidual = residual.order.length === 0 && residual.shipment.length === 0 && residual.products.length === 0 && residual.parts.length === 0 && Object.values(deltas).every((v) => Number(v) === 0);
        check("CLEANUP-EXACT", noResidual, noResidual ? "按主键完成精确清理，关键表全局计数恢复到测试前" : `清理后仍有残留或全局计数变化：${JSON.stringify({ residual, deltas })}`, ["cleanup/cleanup-plan.json", "cleanup/dry-run.json", "cleanup/cleanup-result.json", "cleanup/after-snapshot.json", "cleanup/residual-check.json"]);
      } catch (cleanupError) {
        cleanupResult = { committed: false, error: cleanupError instanceof Error ? cleanupError.message : String(cleanupError) };
        failed("CLEANUP-EXACT", `清理失败：${cleanupResult.error}`, ["cleanup/cleanup-result.json"]);
      }
    }
    if (readDb) await readDb.close().catch(() => undefined);
    if (seedDb) await seedDb.close().catch(() => undefined);

    const failedChecks = checks.filter((c) => c.status === "failed" || c.status === "error");
    const unconfirmedChecks = checks.filter((c) => c.status === "unconfirmed");
    const status = failedChecks.length ? "failed" : unconfirmedChecks.length ? "unconfirmed" : "passed";
    const result = {
      version: "1.0", runId, changeId, commit, environmentFingerprint: envFingerprint,
      isolationId, startedAt, finishedAt: new Date().toISOString(), baseUrl,
      accounts: [{ username: "admin", role: "order-admin" }, { username: "admin1", role: "no-permission" }],
      readonlyDatabase: { user: readonlyDb().user, database: readonlyDb().database },
      status, checks, ids, cleanup: cleanupResult, fatal,
      artifacts: { seedManifest: "seed/seed-manifest.json", evidenceRoot: evidenceRel(evidenceRoot) },
    };
    writeJson("runtime/f4-real-result.json", result);
    console.log(JSON.stringify({ status, checks: checks.length, failed: failedChecks.length, unconfirmed: unconfirmedChecks.length, isolationId, evidenceRoot }, null, 2));
    if (status === "failed") process.exitCode = 1;
  }
}

main().catch((error) => {
  console.error("[F4-REAL] 未捕获异常：", error);
  process.exitCode = 1;
});








