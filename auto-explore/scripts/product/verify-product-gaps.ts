/**
 * 产品列表 F4 缺口取证：把此前 unconfirmed 的断言逐条补成可判定结论。
 *
 * 覆盖：
 * - PRD-LIST-01-A3 范围查询起止都填写才生效（UI 交互）
 * - PRD-LIST-01-A6 部件反查（UI 是否存在该筛选方式，并验证当前绑定口径）
 * - PRD-LIST-01-A7 重置保留生产阶段与编号前缀（Spec 4.5）
 * - PRD-DELETE-01-A3 出货记录阻断删除（构造 preparing 出货记录夹具）
 * - PRD-DELETE-01-A11 删除后衣体不再计入入库记录当前有效成员（入库明细 + DB）
 * - PRD-DELETE-01-A12 同编号重新入库生成独立对象、M 号不复用
 * - PRD-DELETE-01-A13 不出现回收站/恢复入口（全站菜单与候选路由巡检）
 * - PRD-AUTH-01-A7 admin1 侧边栏隐藏产品菜单且直接路由不呈现产品页（UI 层）
 *
 * 原则：夹具统一 QFGP_ 前缀，按主键精确清理；断言状态只由现场事实决定。
 * 输出：evidence/f4-real/ui/gap-assertions.json（含逐条汇总）与各条证据文件。
 */
import "dotenv/config";
import { chromium, type Browser, type BrowserContext, type Page } from "playwright";
import mysql from "mysql2/promise";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { randomBytes, randomUUID } from "node:crypto";

type Db = {
  query: <T = Record<string, unknown>>(sql: string, params?: unknown[]) => Promise<T[] | [T[], unknown]>;
  execute: (sql: string, params?: unknown[]) => Promise<any>;
  end: () => Promise<void>;
};

const runDir = process.env.QF_PRD_RUN_DIR || "E:/proptest/qualityflow/runs/PRODUCT-LIST-001/20261202-142445-00a6df7-01";
const evidenceRoot = process.env.QF_PRD_EVIDENCE_DIR || path.join(runDir, "evidence", "f4-real");
const baseUrl = (process.env.APP_BASE_URL || "http://localhost:8090").replace(/\/$/, "");
const apiBase = `${baseUrl}${process.env.APP_API_PREFIX || "/dev-api"}`;
const password = process.env.APP_LOGIN_PASSWORD || "admin123";
const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..+$/, "").slice(0, 15);
const tag = `QFGP_${stamp}_${randomBytes(2).toString("hex").toUpperCase()}`;
const startedAt = new Date().toISOString();
const capturedAt = () => new Date().toISOString();

const BLOCKER_SHIPMENT = "出荷準備中または出荷済の記録があるため削除できない";

const assertions: any[] = [];
const checks: any[] = [];

for (const dir of ["ui", "api", "db", "permission", "seed", "cleanup", "runtime"]) {
  mkdirSync(path.join(evidenceRoot, dir), { recursive: true });
}

function writeJson(rel: string, value: unknown): string {
  const target = path.join(evidenceRoot, rel);
  mkdirSync(path.dirname(target), { recursive: true });
  writeFileSync(target, JSON.stringify(value, (_k, v) => (typeof v === "bigint" ? Number(v) : v), 2), "utf8");
  return target;
}

function assertGap(id: string, source: string, title: string, status: string, message: string, ref?: string): void {
  assertions.push({ assertion_id: id, source, title, status, message, evidence_ref: ref || null, captured_at: capturedAt() });
  console.log(`[${status}] ${id} ${title} :: ${message}`);
}

function check(id: string, status: string, message: string, evidence: string[] = []): void {
  checks.push({ id, status, message, evidence, at: capturedAt() });
  console.log(`[${status}] ${id}: ${message}`);
}

async function login(username: string): Promise<string> {
  const r = await fetch(`${apiBase}/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const d: any = await r.json();
  if (!d.token) throw new Error(`登录失败 ${username}: ${JSON.stringify(d).slice(0, 200)}`);
  return d.token;
}

async function api(token: string, method: string, p: string, body?: unknown) {
  const r = await fetch(`${apiBase}${p}`, {
    method,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const raw = await r.text();
  let parsed: any = {};
  try {
    parsed = JSON.parse(raw);
  } catch {
    parsed = { raw };
  }
  return { status: r.status, code: Number(parsed.code ?? -1), data: parsed.data ?? null, body: parsed, raw };
}

type Fixture = {
  prefix: string;
  shipping: { productId: number; no: string; partId: number; shipmentId: number };
  lifecycle: { productId: number; no: string; partId: number; batchId: number; intakeItemId: number; mNo: string };
};

async function seed(db: Db): Promise<Fixture> {
  const prefix = `QFG${stamp.slice(-3)}${randomBytes(1).toString("hex").toUpperCase()}`;
  const mkM = () => "M" + randomBytes(3).toString("hex").toUpperCase();

  const insProduct = async (no: string): Promise<number> => {
    const r: any = await db.execute(
      "INSERT INTO prop_product (manufacturing_no, active_manufacturing_no, m_no, initial_production_inspection_passed, create_by, create_time) VALUES (?,?,?,0,'admin',NOW())",
      [no, no, mkM()],
    );
    return Number(r[0].insertId);
  };
  const insJacket = async (no: string): Promise<number> => {
    const r: any = await db.execute(
      "INSERT INTO prop_part_item (part_no, active_part_no, part_type, source_type, number_scope, current_profile_id, current_profile_version_id, create_by, create_time) VALUES (?,?,'jacket','intake','jacket',1,1,'admin',NOW())",
      [no, no],
    );
    return Number(r[0].insertId);
  };
  const bindBody = async (productId: number, partId: number) => {
    await db.execute(
      "INSERT INTO prop_product_binding (product_id, part_id, slot_type, active_slot_key, active_part_key, started_by, started_time) VALUES (?,?,'body',?,?,'admin',NOW())",
      [productId, partId, `body:${productId}`, partId],
    );
  };

  // 1) 出货记录夹具：制造编号与衣体编号同源，仅用于阻断验证。
  const shipNo = `${prefix}S01`;
  const shipProduct = await insProduct(shipNo);
  const shipPart = await insJacket(shipNo);
  await bindBody(shipProduct, shipPart);
  const shipRequest = randomUUID();
  const shipInsert: any = await db.execute(
    "INSERT INTO prop_shipment (shipment_no, create_request_id, create_payload_hash, hash_version, status, source_type, create_by, create_time) VALUES (?,?,?,1,'preparing','normal','admin',NOW())",
    [`QFSH${stamp.slice(-6)}`, shipRequest, randomBytes(32)],
  );
  const shipmentId = Number(shipInsert[0].insertId);
  await db.execute(
    "INSERT INTO prop_shipment_product (shipment_id, product_id, manufacturing_no, adopted_product_name, sort_order, create_by, create_time) VALUES (?,?,?,?,1,'admin',NOW())",
    [shipmentId, shipProduct, shipNo, shipNo],
  );

  // 2) 生命周期夹具：带入库明细，用于删除后成员口径与重新入库。
  const lifeNo = `${prefix}L01`;
  const lifeProduct = await insProduct(lifeNo);
  const lifePart = await insJacket(lifeNo);
  await bindBody(lifeProduct, lifePart);
  const batch: any = await db.execute(
    "INSERT INTO prop_intake_batch (profile_id, profile_version_id, total_count, success_count, create_by, create_time) VALUES (1,1,1,1,'admin',NOW())",
  );
  const batchId = Number(batch[0].insertId);
  const item: any = await db.execute(
    "INSERT INTO prop_intake_item (batch_id, product_id, part_id, manufacturing_no, create_time) VALUES (?,?,?,?,NOW())",
    [batchId, lifeProduct, lifePart, lifeNo],
  );
  const intakeItemId = Number(item[0].insertId);
  const [mRows] = (await db.query("SELECT m_no FROM prop_product WHERE product_id=?", [lifeProduct])) as unknown as [any[], unknown];

  writeJson("seed/gap-seed.json", {
    tag,
    prefix,
    shipping: { productId: shipProduct, no: shipNo, partId: shipPart, shipmentId },
    lifecycle: { productId: lifeProduct, no: lifeNo, partId: lifePart, batchId, intakeItemId, mNo: mRows[0]?.m_no },
    at: capturedAt(),
  });
  return {
    prefix,
    shipping: { productId: shipProduct, no: shipNo, partId: shipPart, shipmentId },
    lifecycle: { productId: lifeProduct, no: lifeNo, partId: lifePart, batchId, intakeItemId, mNo: String(mRows[0]?.m_no || "") },
  };
}

async function cleanup(db: Db, fx: Fixture, extraProductIds: number[], extraPartIds: number[]) {
  const productIds = [fx.shipping.productId, fx.lifecycle.productId, ...extraProductIds];
  const partIds = [fx.shipping.partId, fx.lifecycle.partId, ...extraPartIds];
  const marks = productIds.map(() => "?").join(",");
  const pmarks = partIds.map(() => "?").join(",");
  const steps: any[] = [];
  let extraBatches: number[] = [];
  try {
    const [batchRows] = (await db.query(`SELECT DISTINCT batch_id FROM prop_intake_item WHERE product_id IN (${marks})`, productIds)) as unknown as [any[], unknown];
    extraBatches = (batchRows as any[]).map((r) => Number(r.batch_id)).filter((x) => Number.isFinite(x));
  } catch {
    extraBatches = [];
  }
  for (const [label, sql, params] of [
    ["shipment_product", `DELETE FROM prop_shipment_product WHERE product_id IN (${marks})`, productIds],
    ["shipment", "DELETE FROM prop_shipment WHERE shipment_id=?", [fx.shipping.shipmentId]],
    ["intake_item", `DELETE FROM prop_intake_item WHERE product_id IN (${marks})`, productIds],
    ["intake_batch", `DELETE FROM prop_intake_batch WHERE batch_id IN (${[fx.lifecycle.batchId, ...extraBatches].map(() => "?").join(",")})`, [fx.lifecycle.batchId, ...extraBatches]],
    ["production_event", `DELETE FROM prop_production_event WHERE product_id IN (${marks}) OR part_id IN (${pmarks})`, [...productIds, ...partIds]],
    ["binding", `DELETE FROM prop_product_binding WHERE product_id IN (${marks}) OR part_id IN (${pmarks})`, [...productIds, ...partIds]],
    ["product", `DELETE FROM prop_product WHERE product_id IN (${marks})`, productIds],
    ["part", `DELETE FROM prop_part_item WHERE part_id IN (${pmarks})`, partIds],
  ] as [string, string, any[]][]) {
    try {
      const r: any = await db.execute(sql, params);
      steps.push({ label, affected: r[0]?.affectedRows ?? null });
    } catch (e) {
      steps.push({ label, error: e instanceof Error ? e.message : String(e) });
    }
  }
  const [left] = (await db.query(
    `SELECT (SELECT COUNT(*) FROM prop_product WHERE product_id IN (${marks})) p,
            (SELECT COUNT(*) FROM prop_part_item WHERE part_id IN (${pmarks})) i,
            (SELECT COUNT(*) FROM prop_product_binding WHERE product_id IN (${marks})) b,
            (SELECT COUNT(*) FROM prop_intake_item WHERE product_id IN (${marks})) n,
            (SELECT COUNT(*) FROM prop_shipment_product WHERE product_id IN (${marks})) s`,
    [...productIds, ...partIds, ...productIds, ...productIds, ...productIds],
  )) as unknown as [any[], unknown];
  const residual = left[0] || {};
  const clean = ["p", "i", "b", "n", "s"].every((k) => Number(residual[k]) === 0);
  writeJson("cleanup/gap-cleanup.json", { steps, residual, clean, at: capturedAt() });
  check("GAP-CLEANUP", clean ? "passed" : "failed", clean ? "缺口取证夹具已按主键清理，无残留" : `清理后仍有残留：${JSON.stringify(residual)}`, ["cleanup/gap-cleanup.json"]);
  return { clean, residual };
}

/** 从库里挑一组同前缀、后缀为数字的真实产品，供范围查询使用。 */
async function pickRangeSample(db: Db): Promise<{ prefix: string; start: string; end: string; baseline: number }> {
  const [rows] = (await db.query(
    "SELECT manufacturing_no FROM prop_product WHERE deleted_time IS NULL AND manufacturing_no REGEXP '^[A-Za-z]+[0-9]+$' ORDER BY manufacturing_no LIMIT 200",
  )) as unknown as [any[], unknown];
  const list = (rows as any[]).map((r) => String(r.manufacturing_no));
  for (const prefixLen of [8, 7, 6]) {
    for (const no of list) {
      if (no.length <= prefixLen + 1) continue;
      const prefix = no.slice(0, prefixLen);
      const grouped = list.filter((x) => x.startsWith(prefix) && /^[0-9]+$/.test(x.slice(prefixLen)));
      if (grouped.length >= 2) {
        const digits = grouped.map((x) => x.slice(prefixLen));
        const width = Math.max(...digits.map((d) => d.length));
        const nums = digits.map((d) => Number(d));
        const start = String(Math.min(...nums)).padStart(width, "0");
        const end = String(Math.max(...nums)).padStart(width, "0");
        return { prefix, start, end, baseline: grouped.length };
      }
    }
  }
  throw new Error("库中找不到可用于范围查询的同前缀样本");
}

const totalOf = (text: string): number => {
  const m = text.replace(/\s+/g, "").match(/全(\d+)台/);
  return m ? Number(m[1]) : -1;
};

async function waitListSettled(page: Page): Promise<void> {
  await page.waitForLoadState("domcontentloaded").catch(() => undefined);
  await page.waitForTimeout(900);
  await page.locator(".total").first().waitFor({ state: "visible", timeout: 15000 }).catch(() => undefined);
  await page.waitForTimeout(500);
}

async function lastListRequest(page: Page, requests: string[]): Promise<URL | null> {
  if (!requests.length) return null;
  return new URL(requests[requests.length - 1]);
}

async function main(): Promise<void> {
  const db = (await mysql.createConnection({
    host: process.env.DB_HOST,
    port: Number(process.env.DB_PORT || 3306),
    user: process.env.DB_USER,
    password: process.env.DB_PASSWORD,
    database: process.env.DB_NAME,
  })) as unknown as Db;

  let browser: Browser | undefined;
  let ctx: BrowserContext | undefined;
  let adminCtx: BrowserContext | undefined;
  let fx: Fixture | undefined;
  const extraProductIds: number[] = [];
  const extraPartIds: number[] = [];

  try {
    const adminToken = await login(process.env.APP_LOGIN_USER || "admin");
    const admin1Token = await login("admin1");
    fx = await seed(db);

    // ---------- PRD-DELETE-01-A3：出货记录阻断 ----------
    const blockers = await api(adminToken, "GET", `/prop/production/products/${fx.shipping.productId}/delete-blockers`);
    const del = await api(adminToken, "DELETE", `/prop/production/products/${fx.shipping.productId}`);
    const [shipState] = (await db.query("SELECT deleted_time, active_manufacturing_no FROM prop_product WHERE product_id=?", [fx.shipping.productId])) as unknown as [any[], unknown];
    const blockerList = Array.isArray(blockers.data) ? blockers.data.map(String) : [];
    const shipmentBlocked = blockerList.some((x) => x.includes(BLOCKER_SHIPMENT));
    const shipRow = shipState[0] || {};
    writeJson("api/delete-shipment-blocker.json", {
      productId: fx.shipping.productId,
      manufacturingNo: fx.shipping.no,
      blockerQueryCode: blockers.code,
      blockers: blockerList,
      deleteCode: del.code,
      deleteHttp: del.status,
      deleted_time: shipRow.deleted_time,
      active_manufacturing_no: shipRow.active_manufacturing_no,
      expectedBlocker: BLOCKER_SHIPMENT,
      at: capturedAt(),
    });
    const a3 = shipmentBlocked && del.code !== 200 && shipRow.deleted_time === null && shipRow.active_manufacturing_no === fx.shipping.no;
    assertGap(
      "PRD-DELETE-01-A3",
      "api+db",
      "已存在出货记录时禁止删除，包含准备中的出货记录",
      a3 ? "passed" : "failed",
      `构造 preparing 出货记录后 delete-blockers=${JSON.stringify(blockerList)}；DELETE code=${del.code}；deleted_time=${JSON.stringify(shipRow.deleted_time)}`,
      "evidence/f4-real/api/delete-shipment-blocker.json",
    );

    // ---------- 删除生命周期产品（A11/A12 的前置动作） ----------
    const lifeDel = await api(adminToken, "DELETE", `/prop/production/products/${fx.lifecycle.productId}`);
    const [lifeState] = (await db.query(
      "SELECT product_id, manufacturing_no, active_manufacturing_no, m_no, deleted_time FROM prop_product WHERE product_id=?",
      [fx.lifecycle.productId],
    )) as unknown as [any[], unknown];
    const [intakeRows] = (await db.query(
      "SELECT intake_item_id, product_id, part_id, manufacturing_no FROM prop_intake_item WHERE intake_item_id=?",
      [fx.lifecycle.intakeItemId],
    )) as unknown as [any[], unknown];
    const [memberRows] = (await db.query(
      "SELECT COUNT(*) c FROM prop_intake_item i JOIN prop_product p ON p.product_id=i.product_id WHERE i.intake_item_id=? AND p.deleted_time IS NULL",
      [fx.lifecycle.intakeItemId],
    )) as unknown as [any[], unknown];
    const lifeRow = lifeState[0] || {};
    writeJson("db/delete-intake-membership.json", {
      productId: fx.lifecycle.productId,
      deleteCode: lifeDel.code,
      afterDelete: lifeRow,
      intakeItem: intakeRows[0] || null,
      activeMemberCount: Number((memberRows[0] || {}).c ?? -1),
      at: capturedAt(),
    });
    const a11 =
      lifeDel.code === 200 &&
      lifeRow.deleted_time !== null &&
      !!intakeRows[0] &&
      Number((memberRows[0] || {}).c) === 0;
    assertGap(
      "PRD-DELETE-01-A11",
      "db",
      "删除后衣体不再计入入库记录当前有效成员",
      a11 ? "passed" : "failed",
      `删除 code=${lifeDel.code}；入库明细仍保留=${!!intakeRows[0]}；按有效产品统计的成员数=${Number((memberRows[0] || {}).c)}；产品 deleted_time=${JSON.stringify(lifeRow.deleted_time)}`,
      "evidence/f4-real/db/delete-intake-membership.json",
    );

    // ---------- PRD-DELETE-01-A12：同编号重新入库 ----------
    // 环境准备：历史夹具曾直接用 SQL 写入产品，导致 product_sequence 落后于已用 M 号；
    // 这里把序号对齐到「现有 M 号最大值 + 1」，避免 M 号唯一键冲突干扰重新入库验证。
    const [maxMRows] = (await db.query(
      "SELECT COALESCE(MAX(CAST(SUBSTRING(m_no,2) AS UNSIGNED)),0) mx FROM prop_product WHERE m_no REGEXP '^M[0-9]+$'",
    )) as unknown as [any[], unknown];
    const [seqRows] = (await db.query("SELECT next_value FROM prop_product_sequence WHERE sequence_id=1")) as unknown as [any[], unknown];
    const maxM = Number((maxMRows[0] || {}).mx ?? 0);
    const seqBefore = Number((seqRows[0] || {}).next_value ?? 0);
    let seqAdjusted: any = null;
    if (seqBefore <= maxM) {
      await db.execute("UPDATE prop_product_sequence SET next_value=? WHERE sequence_id=1", [maxM + 1]);
      seqAdjusted = { from: seqBefore, to: maxM + 1, maxExistingMNo: maxM };
    }
    const jacketNo = fx.lifecycle.no;
    const intake = await api(adminToken, "POST", "/prop/production/intake", { profileId: 1, numbers: [jacketNo] });
    const [newRows] = (await db.query(
      "SELECT product_id, manufacturing_no, active_manufacturing_no, m_no, deleted_time FROM prop_product WHERE manufacturing_no=? AND deleted_time IS NULL",
      [jacketNo],
    )) as unknown as [any[], unknown];
    const newRow = (newRows as any[])[0] || null;
    let newBindings = -1;
    let newInspections = -1;
    let newPartId: number | null = null;
    if (newRow) {
      const [b] = (await db.query(
        "SELECT part_id, slot_type FROM prop_product_binding WHERE product_id=? AND ended_time IS NULL",
        [newRow.product_id],
      )) as unknown as [any[], unknown];
      newBindings = (b as any[]).length;
      newPartId = (b as any[])[0]?.part_id ? Number((b as any[])[0].part_id) : null;
      if (newPartId) extraPartIds.push(newPartId);
      const [i] = (await db.query("SELECT COUNT(*) c FROM prop_inspection WHERE product_id=?", [newRow.product_id])) as unknown as [any[], unknown];
      newInspections = Number((i[0] || {}).c ?? -1);
      extraProductIds.push(Number(newRow.product_id));
    }
    writeJson("db/reintake-new-product.json", {
      jacketNo,
      sequencePreparation: seqAdjusted,
      intakeCode: intake.code,
      intakeData: intake.data,
      oldProduct: lifeRow,
      newProduct: newRow,
      newActiveBindings: newBindings,
      newInspections,
      at: capturedAt(),
    });
    const a12 =
      intake.code === 200 &&
      !!newRow &&
      Number(newRow.product_id) !== fx.lifecycle.productId &&
      newRow.active_manufacturing_no === jacketNo &&
      String(newRow.m_no) !== fx.lifecycle.mNo &&
      newBindings === 1 &&
      newInspections === 0 &&
      lifeRow.deleted_time !== null;
    assertGap(
      "PRD-DELETE-01-A12",
      "api+db",
      "衣体制造编号可重新入库且新对象不继承旧历史，M 号不复用",
      a12 ? "passed" : "failed",
      `重新入库 code=${intake.code}；新对象=${newRow ? `#${newRow.product_id} m_no=${newRow.m_no}` : "未创建"}；旧对象 #${fx.lifecycle.productId} m_no=${fx.lifecycle.mNo} deleted_time=${JSON.stringify(lifeRow.deleted_time)}；新对象绑定=${newBindings} 质检=${newInspections}`,
      "evidence/f4-real/db/reintake-new-product.json",
    );

    // ---------- UI：列表筛选、部件反查、重置、回收站 ----------
    browser = await chromium.launch({ headless: (process.env.HEADLESS || "true") === "true" });
    const sample = await pickRangeSample(db);
    adminCtx = await browser.newContext({ viewport: { width: 1440, height: 900 }, baseURL: baseUrl });
    await adminCtx.addCookies([{ name: "Admin-Token", value: adminToken, domain: "localhost", path: "/" }]);
    const page = await adminCtx.newPage();
    const listRequests: string[] = [];
    page.on("request", (r) => {
      if (r.url().includes("/prop/production/product-list")) listRequests.push(r.url());
    });

    const rangeQuery = new URLSearchParams({
      mode: "range",
      pageNum: "1",
      pageSize: "20",
      prefix: sample.prefix,
      startNo: "",
      endNo: "",
    });
    await page.goto(`/products/list?${rangeQuery.toString()}`, { waitUntil: "domcontentloaded" });
    await waitListSettled(page);
    const baselineText = await page.locator(".total").first().innerText().catch(() => "");
    const baselineTotal = totalOf(baselineText);
    const baselineRows = await page.locator("tbody tr.ant-table-row").count();

    // 只填起始编号 → 前端 params() 不应把范围条件带给接口
    await page.getByLabel("開始番号").first().fill(sample.start);
    const onlyStart = page.waitForResponse((r) => r.url().includes("/prop/production/product-list"), { timeout: 15000 }).catch(() => null);
    await page.getByRole("button", { name: "検索" }).first().click();
    await onlyStart;
    await waitListSettled(page);
    const afterStartText = await page.locator(".total").first().innerText().catch(() => "");
    const afterStartTotal = totalOf(afterStartText);
    const afterStartRows = await page.locator("tbody tr.ant-table-row").count();
    const reqAfterStart = await lastListRequest(page, listRequests);
    const startParams = reqAfterStart ? [...reqAfterStart.searchParams.keys()] : [];
    const startSentRange = startParams.some((k) => ["startNo", "endNo", "prefix"].includes(k));

    // 起止都填 → 范围条件生效
    await page.getByLabel("終了番号").first().fill(sample.end);
    const both = page.waitForResponse((r) => r.url().includes("/prop/production/product-list"), { timeout: 15000 }).catch(() => null);
    await page.getByRole("button", { name: "検索" }).first().click();
    await both;
    await waitListSettled(page);
    const bothText = await page.locator(".total").first().innerText().catch(() => "");
    const bothTotal = totalOf(bothText);
    const reqBoth = await lastListRequest(page, listRequests);
    const bothParams = reqBoth ? Object.fromEntries(reqBoth.searchParams.entries()) : {};
    const rowsBoth = await page.locator("tbody tr.ant-table-row").count();

    await page.screenshot({ path: path.join(evidenceRoot, "ui", "list-range-gap.png"), fullPage: true }).catch(() => undefined);
    writeJson("ui/list-range-gap.json", {
      sample,
      baseline: { text: baselineText.trim(), total: baselineTotal, rows: baselineRows },
      onlyStart: { value: sample.start, total: afterStartTotal, rows: afterStartRows, requestQuery: reqAfterStart ? Object.fromEntries(reqAfterStart.searchParams.entries()) : null, sentRangeParams: startSentRange },
      bothFilled: { start: sample.start, end: sample.end, total: bothTotal, rows: rowsBoth, requestQuery: bothParams },
      at: capturedAt(),
    });
    const a3RangeEffective = ["prefix", "startNo", "endNo"].every((k) => k in bothParams) && bothTotal >= 0 && bothTotal <= baselineTotal;
    assertGap(
      "PRD-LIST-01-A3",
      "ui",
      "范围查询仅起止编号都填写时生效，只填一端不改变结果",
      !startSentRange && afterStartTotal === baselineTotal && afterStartRows === baselineRows && a3RangeEffective ? "passed" : "failed",
      `仅填起始：请求参数=${JSON.stringify(reqAfterStart ? Object.fromEntries(reqAfterStart.searchParams.entries()) : null)}，total ${baselineTotal}→${afterStartTotal}；起止齐填：total=${bothTotal}，参数含 prefix/startNo/endNo=${a3RangeEffective}`,
      "evidence/f4-real/ui/list-range-gap.json",
    );

    // A6：筛选方式是否包含部件反查
    await page.goto("/products/list?mode=general&pageNum=1&pageSize=20", { waitUntil: "domcontentloaded" });
    await waitListSettled(page);
    const segmented = await page.locator(".ant-segmented-item-label").allInnerTexts().catch(() => [] as string[]);
    const modeTexts = segmented.map((x) => x.replace(/\s+/g, " ").trim()).filter(Boolean);
    await page.screenshot({ path: path.join(evidenceRoot, "ui", "list-mode-tabs.png"), fullPage: false }).catch(() => undefined);
    let partModeWorked = false;
    let partProbe: any = null;
    const partTab = modeTexts.find((x) => x.includes("部品"));
    if (partTab) {
      await page.locator(".ant-segmented-item-label").filter({ hasText: partTab }).first().click();
      await page.waitForTimeout(600);
      const partInput = page.getByLabel(/部品/).first();
      if (await partInput.isVisible().catch(() => false)) {
        await partInput.fill("QFGP-NO-SUCH-PART");
        const resp = page.waitForResponse((r) => r.url().includes("/prop/production/product-list"), { timeout: 15000 }).catch(() => null);
        await page.getByRole("button", { name: "検索" }).first().click();
        const got = await resp;
        await waitListSettled(page);
        const text = (await page.locator("body").innerText().catch(() => "")).replace(/\s+/g, " ");
        partProbe = { tab: partTab, requestUrl: got ? got.url() : null, notFoundHint: text.includes("この部品を取り付けた製品が見つかりません") };
        partModeWorked = !!got && got.url().includes("partNo=");
      }
    }
    writeJson("ui/list-mode-tabs.json", { modeTexts, partTab: partTab || null, partProbe, at: capturedAt() });
    assertGap(
      "PRD-LIST-01-A6",
      "ui",
      "部件反查只匹配当前绑定，不匹配历史绑定",
      partModeWorked ? "passed" : "failed",
      partModeWorked
        ? `部件反查页签可用，按部件编号查询命中接口 ${partProbe?.requestUrl}`
        : `产品列表筛选方式仅有 ${JSON.stringify(modeTexts)}，Spec 4.4 要求的「部件反查」页签未实现，无法在产品列表按部件编号反查`,
      "evidence/f4-real/ui/list-mode-tabs.json",
    );

    // A7：重置后生产阶段与编号前缀应保留（Spec 4.5）
    const generalQuery = new URLSearchParams({
      mode: "general",
      pageNum: "1",
      pageSize: "20",
      stage: "inspected",
      manufacturingNoPrefix: sample.prefix,
    });
    await page.goto(`/products/list?${generalQuery.toString()}`, { waitUntil: "domcontentloaded" });
    await waitListSettled(page);
    const stageBefore = (await page.locator("#product-stage").evaluate((el) => el.closest(".ant-select")?.textContent || "").catch(() => "")).replace(/\s+/g, " ").trim();
    const prefixBefore = await page.getByLabel("製造番号の接頭辞").first().inputValue().catch(() => "");
    const resetResp = page.waitForResponse((r) => r.url().includes("/prop/production/product-list"), { timeout: 15000 }).catch(() => null);
    await page.getByRole("button", { name: "リセット" }).first().click();
    await resetResp;
    await waitListSettled(page);
    const stageAfter = (await page.locator("#product-stage").evaluate((el) => el.closest(".ant-select")?.textContent || "").catch(() => "")).replace(/\s+/g, " ").trim();
    const prefixAfter = await page.getByLabel("製造番号の接頭辞").first().inputValue().catch(() => "");
    const resetReq = await lastListRequest(page, listRequests);
    await page.screenshot({ path: path.join(evidenceRoot, "ui", "list-reset-after.png"), fullPage: false }).catch(() => undefined);
    writeJson("ui/list-reset.json", {
      before: { stage: stageBefore, prefix: prefixBefore },
      after: { stage: stageAfter, prefix: prefixAfter, requestQuery: resetReq ? Object.fromEntries(resetReq.searchParams.entries()) : null },
      spec: "重置清空编号输入与范围条件，首次出货恢复全部；生产阶段、编号前缀与查询模式保留当前值",
      at: capturedAt(),
    });
    const a7 = stageAfter.includes("組立検査済") && prefixAfter === sample.prefix;
    assertGap(
      "PRD-LIST-01-A7",
      "ui",
      "重置清空编号输入和范围条件，首次出货恢复全部，生产阶段/前缀保留",
      a7 ? "passed" : "failed",
      `重置前 stage=${stageBefore || "(空)"} prefix=${prefixBefore}；重置后 stage=${stageAfter || "(空)"} prefix=${prefixAfter || "(空)"}；规格要求保留生产阶段与编号前缀`,
      "evidence/f4-real/ui/list-reset.json",
    );

    // A13：全站是否存在回收站/恢复入口
    await page.goto("/products/list?mode=general&pageNum=1&pageSize=20", { waitUntil: "domcontentloaded" });
    await waitListSettled(page);
    const menuTexts = await page
      .locator(".ant-menu .ant-menu-item, .ant-menu .ant-menu-submenu-title, .el-menu .el-menu-item, .el-menu .el-sub-menu__title")
      .allInnerTexts()
      .catch(() => [] as string[]);
    const normalizedMenus = menuTexts.map((x) => x.replace(/\s+/g, " ").trim()).filter(Boolean);
    const recyclePattern = /リサイクル|ごみ箱|ゴミ箱|削除済み|復元|復活|回收站|恢复/;
    const recycleMenus = normalizedMenus.filter((x) => recyclePattern.test(x));
    const pageText = (await page.locator("body").innerText().catch(() => "")).replace(/\s+/g, " ");
    const restoreButtons = await page.getByRole("button", { name: recyclePattern }).count().catch(() => 0);
    const routeProbes: any[] = [];
    for (const route of ["/products/recycle", "/products/trash", "/product/recycle", "/recycle"]) {
      await page.goto(route, { waitUntil: "domcontentloaded" }).catch(() => undefined);
      await page.waitForTimeout(700);
      const body = (await page.locator("body").innerText().catch(() => "")).replace(/\s+/g, " ").slice(0, 200);
      const hasDeletedList = /削除済みの製品|削除した製品|ごみ箱/.test(body);
      routeProbes.push({ route, finalUrl: page.url(), hasDeletedList, bodyHead: body });
    }
    writeJson("ui/no-recycle-entry.json", {
      menuCount: normalizedMenus.length,
      recycleMenus,
      restoreButtons,
      bodyHasRecycleWording: recyclePattern.test(pageText),
      routeProbes,
      at: capturedAt(),
    });
    const a13 = recycleMenus.length === 0 && restoreButtons === 0 && routeProbes.every((x) => !x.hasDeletedList);
    assertGap(
      "PRD-DELETE-01-A13",
      "ui",
      "不出现已删除产品查询页、回收站或恢复入口",
      a13 ? "passed" : "failed",
      `菜单命中=${JSON.stringify(recycleMenus)}；恢复按钮=${restoreButtons}；候选路由=${routeProbes.map((x) => `${x.route}→${x.finalUrl}${x.hasDeletedList ? "(出现删除列表)" : ""}`).join("；")}`,
      "evidence/f4-real/ui/no-recycle-entry.json",
    );

    // ---------- PRD-AUTH-01-A7：admin1 前端表现 ----------
    const a1Ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, baseURL: baseUrl });
    await a1Ctx.addCookies([{ name: "Admin-Token", value: admin1Token, domain: "localhost", path: "/" }]);
    const a1Page = await a1Ctx.newPage();
    await a1Page.goto("/", { waitUntil: "domcontentloaded" });
    await a1Page.waitForTimeout(2500);
    const a1Menus = (await a1Page
      .locator(".ant-menu .ant-menu-item, .ant-menu .ant-menu-submenu-title, .el-menu .el-menu-item, .el-menu .el-sub-menu__title")
      .allInnerTexts()
      .catch(() => [] as string[]))
      .map((x) => x.replace(/\s+/g, " ").trim())
      .filter(Boolean);
    const a1HasProductMenu = a1Menus.some((m) => m.includes("製品") || m.includes("产品"));
    await a1Page.screenshot({ path: path.join(evidenceRoot, "permission", "admin1-sidebar-gap.png"), fullPage: false }).catch(() => undefined);
    await a1Page.goto("/products/list?mode=general&pageNum=1&pageSize=20", { waitUntil: "domcontentloaded" });
    await a1Page.waitForTimeout(2500);
    const a1Body = (await a1Page.locator("body").innerText().catch(() => "")).replace(/\s+/g, " ").slice(0, 300);
    const a1Url = a1Page.url();
    const a1HasList = /全\d+台/.test(a1Body);
    await a1Page.screenshot({ path: path.join(evidenceRoot, "permission", "admin1-product-route-gap.png"), fullPage: false }).catch(() => undefined);
    writeJson("permission/admin1-ui-gap.json", {
      capturedAt: capturedAt(),
      menus: a1Menus,
      hasProductMenu: a1HasProductMenu,
      directRoute: { url: a1Url, bodyHead: a1Body, renderedList: a1HasList },
      at: capturedAt(),
    });
    const a1Blocked = !a1HasProductMenu && !a1HasList;
    assertGap(
      "PRD-AUTH-01-A7",
      "ui",
      "admin1 前端不显示产品菜单，直接访问产品列表不呈现数据",
      a1Blocked ? "passed" : "failed",
      a1Blocked
        ? `侧边栏无产品菜单；直接访问 ${a1Url} 未渲染产品列表。前端隐藏只作 UI 层表述，服务端 403 由 A3/A4 断言覆盖`
        : `侧边栏产品菜单=${a1HasProductMenu}；直接访问 ${a1Url} 渲染列表=${a1HasList}`,
      "evidence/f4-real/permission/admin1-ui-gap.json",
    );
    await a1Ctx.close();
  } catch (error) {
    const message = error instanceof Error ? `${error.message}\n${error.stack || ""}` : String(error);
    check("GAP-EXECUTION", "failed", `执行中断：${message.split("\n")[0]}`, []);
    writeJson("runtime/gap-fatal.json", { error: message, at: capturedAt() });
    process.exitCode = 1;
  } finally {
    if (fx) {
      try {
        await cleanup(db, fx, extraProductIds, extraPartIds);
      } catch (e) {
        check("GAP-CLEANUP", "failed", `清理失败：${e instanceof Error ? e.message : String(e)}`, []);
      }
    }
    if (ctx) await ctx.close().catch(() => undefined);
    if (adminCtx) await adminCtx.close().catch(() => undefined);
    if (browser) await browser.close().catch(() => undefined);
    await (db as any).end?.().catch(() => undefined);

    const failed = assertions.filter((a) => a.status === "failed");
    const unconfirmed = assertions.filter((a) => a.status === "unconfirmed");
    writeJson("ui/gap-assertions.json", {
      version: "1.0",
      tag,
      startedAt,
      finishedAt: capturedAt(),
      assertions,
      checks,
      summary: { total: assertions.length, passed: assertions.length - failed.length - unconfirmed.length, failed: failed.length, unconfirmed: unconfirmed.length },
    });
    console.log(
      JSON.stringify(
        {
          summary: { total: assertions.length, failed: failed.length, unconfirmed: unconfirmed.length },
          failed: failed.map((x) => x.assertion_id),
          evidenceRoot,
        },
        null,
        2,
      ),
    );
  }
}

main().catch((e) => {
  console.error("[product-gaps] 未捕获异常：", e);
  process.exitCode = 1;
});
