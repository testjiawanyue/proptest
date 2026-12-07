/**
 * 产品删除弹窗 UI 取证（PRD-DELETE-01 A5–A7）。
 *
 * 覆盖：
 * - A5 多个阻断同时命中时一次性列出全部原因，不逐次弹出
 * - A6 无阻断时必须二次确认，弹窗说明身份与历史保留、M 号不复用、衣体编号可重新入库
 * - A7 取消二次确认不改变任何数据
 *
 * 原则：
 * - 夹具统一 QFDL_ 前缀，按主键精确清理（含 prop_inspection 记录）。
 * - 只按弹窗真实文本与数据库真实状态判定；文案缺一项即 failed。
 */
import "dotenv/config";
import { chromium, type Browser, type BrowserContext, type Page } from "playwright";
import mysql from "mysql2/promise";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { randomBytes } from "node:crypto";

type Db = {
  query: <T = Record<string, unknown>>(sql: string, params?: unknown[]) => Promise<T[] | [T[], unknown]>;
  execute: (sql: string, params?: unknown[]) => Promise<any>;
  end: () => Promise<void>;
};

const runDir = process.env.QF_PRD_RUN_DIR || "E:/proptest/qualityflow/runs/PRODUCT-LIST-001/20261202-142445-00a6df7-01";
const evidenceRoot = process.env.QF_PRD_EVIDENCE_DIR || path.join(runDir, "evidence", "f4-real");
const baseUrl = (process.env.APP_BASE_URL || "http://localhost:8090").replace(/\/$/, "");
const apiBase = `${baseUrl}${process.env.APP_API_PREFIX || "/dev-api"}`;
const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..+$/, "").slice(0, 15);
const tag = `QFDL_${stamp}_${randomBytes(2).toString("hex").toUpperCase()}`;
const capturedAt = () => new Date().toISOString();

const assertions: any[] = [];
const checks: any[] = [];

for (const dir of ["ui", "seed", "cleanup", "runtime"]) mkdirSync(path.join(evidenceRoot, dir), { recursive: true });

function writeJson(rel: string, value: unknown): string {
  const target = path.join(evidenceRoot, rel);
  mkdirSync(path.dirname(target), { recursive: true });
  writeFileSync(target, JSON.stringify(value, (_k, v) => (typeof v === "bigint" ? Number(v) : v), 2), "utf8");
  return target;
}

function assertUi(id: string, title: string, status: string, message: string, ref?: string, source = "ui"): void {
  assertions.push({ assertion_id: id, source, title, status, message, evidence_ref: ref || null, captured_at: capturedAt() });
  console.log(`[${status}] ${id} ${title} :: ${message}`);
}

function check(id: string, status: string, message: string, evidence: string[] = []): void {
  checks.push({ id, status, message, evidence, at: capturedAt() });
  console.log(`[${status}] ${id}: ${message}`);
}

async function login(username: string, password: string): Promise<string> {
  const r = await fetch(`${apiBase}/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const d: any = await r.json();
  if (!d.token) throw new Error(`登录失败 ${username}: ${JSON.stringify(d).slice(0, 200)}`);
  return d.token;
}

/** 阻断文案必须与后端 i18n 一致，判定以页面文本包含为准。 */
const BLOCKER_PARTS = "ジャケット以外の部品が取り付けられている";
const BLOCKER_INSPECTION = "検査記録があるため削除できない";

/** 二次确认弹窗必须说明的三要素（身份与历史保留 / M 号不复用 / 衣体编号可重新入库）。 */
const CONFIRM_REQUIRED = [
  { key: "身份与历史保留", pattern: /履歴は残り|履歴.*残る/ },
  { key: "M 号不复用", pattern: /M番号は再利用しない/ },
  { key: "衣体编号可重新入库", pattern: /再入庫/ },
];

type Fixture = {
  prefix: string;
  multi: { id: number; no: string };
  clean: { id: number; no: string };
  partIds: number[];
};

async function seed(db: Db): Promise<Fixture> {
  const prefix = `Q${stamp.slice(-4)}${randomBytes(1).toString("hex").toUpperCase()}`;
  const mkM = () => "Q" + randomBytes(3).toString("hex").toUpperCase();

  const insProduct = async (no: string, inspected: boolean): Promise<number> => {
    const r: any = await db.execute(
      "INSERT INTO prop_product (manufacturing_no, active_manufacturing_no, m_no, initial_production_inspection_passed, create_by, create_time) VALUES (?,?,?,?,'admin',NOW())",
      [no, no, mkM(), inspected ? 1 : 0],
    );
    return Number(r[0].insertId);
  };
  const insPart = async (no: string, type: string, scope: string): Promise<number> => {
    const r: any = await db.execute(
      "INSERT INTO prop_part_item (part_no, active_part_no, part_type, source_type, number_scope, current_profile_id, current_profile_version_id, create_by, create_time) VALUES (?,?,?,'assembly',?,2,4,'admin',NOW())",
      [no, no, type, scope],
    );
    return Number(r[0].insertId);
  };

  // multi：非衣体部件（阻断一）+ 质检记录（阻断二），initial_passed=1 与质检记录自洽。
  const multiNo = `${prefix}M01`;
  const multiId = await insProduct(multiNo, true);
  const multiJacket = await insPart(`${prefix}MJ01`, "jacket", "jacket");
  const multiAirbag = await insPart(`${prefix}MG01`, "airbag", "airbag");
  for (const [pid, slot] of [[multiJacket, "body"], [multiAirbag, "airbag"]] as [number, string][]) {
    await db.execute(
      "INSERT INTO prop_product_binding (product_id, part_id, slot_type, active_slot_key, active_part_key, started_by, started_time) VALUES (?,?,?,?,?,'admin',NOW())",
      [multiId, pid, slot, `${slot}:${multiId}`, pid],
    );
  }
  await db.execute(
    "INSERT INTO prop_inspection (product_id, confirmed_by, confirmed_time, source_type) VALUES (?,?,NOW(),'normal')",
    [multiId, "admin"],
  );

  // clean：仅衣体，无质检／出货／受付记录，属可删。
  const cleanNo = `${prefix}C01`;
  const cleanId = await insProduct(cleanNo, false);
  const cleanJacket = await insPart(`${prefix}CJ01`, "jacket", "jacket");
  await db.execute(
    "INSERT INTO prop_product_binding (product_id, part_id, slot_type, active_slot_key, active_part_key, started_by, started_time) VALUES (?,?,'body',?,?,'admin',NOW())",
    [cleanId, cleanJacket, `body:${cleanId}`, cleanJacket],
  );

  const partIds = [multiJacket, multiAirbag, cleanJacket];
  writeJson("seed/delete-modal-seed.json", {
    tag, prefix,
    multi: { id: multiId, no: multiNo, blockersExpected: ["parts", "inspection"] },
    clean: { id: cleanId, no: cleanNo },
    partIds, at: capturedAt(),
  });
  return { prefix, multi: { id: multiId, no: multiNo }, clean: { id: cleanId, no: cleanNo }, partIds };
}

async function cleanup(db: Db, fx: Fixture): Promise<void> {
  const productIds = [fx.multi.id, fx.clean.id];
  const partIds = fx.partIds;
  const marks = productIds.map(() => "?").join(",");
  const pmarks = partIds.map(() => "?").join(",");
  const steps: any[] = [];
  for (const [label, sql, params] of [
    ["inspection", `DELETE FROM prop_inspection WHERE product_id IN (${marks})`, productIds],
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
            (SELECT COUNT(*) FROM prop_inspection WHERE product_id IN (${marks})) n`,
    [...productIds, ...partIds, ...productIds],
  )) as unknown as [any[], unknown];
  const residual = left[0] || {};
  const clean = Number(residual.p) === 0 && Number(residual.i) === 0 && Number(residual.n) === 0;
  writeJson("cleanup/delete-modal-cleanup.json", { steps, residual, clean, at: capturedAt() });
  check("UI-DELETE-CLEANUP", clean ? "passed" : "failed", clean ? "夹具已按主键清理，含质检记录，无残留" : `清理后仍有残留：${JSON.stringify(residual)}`, ["cleanup/delete-modal-cleanup.json"]);
}

async function openListAt(page: Page, prefix: string, no: string): Promise<void> {
  const q = new URLSearchParams({ mode: "general", pageNum: "1", pageSize: "20", stage: "", manufacturingNoPrefix: prefix });
  await page.goto(`/products/list?${q.toString()}`, { waitUntil: "domcontentloaded" });
  await page.locator("tbody tr.ant-table-row").filter({ hasText: no }).first().waitFor({ state: "visible", timeout: 15000 });
  await page.waitForTimeout(500);
}

async function openDeleteMenu(page: Page, no: string): Promise<void> {
  const row = page.locator("tbody tr.ant-table-row").filter({ hasText: no }).first();
  await row.locator("button").last().click();
  await page.locator(".ant-dropdown-menu-item").filter({ hasText: "製品を削除" }).first().click();
  await page.waitForTimeout(900);
}

const modalTexts = async (page: Page) => {
  const titles = await page.locator(".ant-modal-confirm .ant-modal-confirm-title").allInnerTexts();
  const contents = await page.locator(".ant-modal-confirm .ant-modal-confirm-content").allInnerTexts();
  const bodyText = (await page.locator(".ant-modal-confirm").first().innerText().catch(() => "")).replace(/\s+/g, " ");
  return { count: await page.locator(".ant-modal-confirm").count(), titles, contents, bodyText };
};

async function shoot(page: Page, name: string): Promise<string> {
  const rel = `ui/${name}.png`;
  await page.screenshot({ path: path.join(evidenceRoot, rel), fullPage: true }).catch(() => undefined);
  return `evidence/f4-real/${rel}`;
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
  let fx: Fixture | undefined;
  let fatal = "";

  try {
    const token = await login(process.env.APP_LOGIN_USER || "admin", process.env.APP_LOGIN_PASSWORD || "");
    fx = await seed(db);

    // 先用接口确认夹具的阻断构成，避免 UI 断言建立在错误前提上。
    const blockersResp = await fetch(`${apiBase}/prop/production/products/${fx.multi.id}/delete-blockers`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    const blockersBody: any = await blockersResp.json();
    const blockers: string[] = Array.isArray(blockersBody.data) ? blockersBody.data.map(String) : [];
    writeJson("ui/delete-blockers-fixture.json", { product: fx.multi.no, blockers, at: capturedAt() });
    const hasParts = blockers.some((b) => b.includes(BLOCKER_PARTS));
    const hasInspection = blockers.some((b) => b.includes(BLOCKER_INSPECTION));
    if (!(hasParts && hasInspection)) {
      check("UI-DELETE-PRECONDITION", "failed", `夹具阻断不成立：${JSON.stringify(blockers)}，A5 前提不满足`, ["ui/delete-blockers-fixture.json"]);
    }

    browser = await chromium.launch({ headless: (process.env.HEADLESS || "true") === "true" });
    ctx = await browser.newContext({ baseURL: baseUrl, locale: "ja-JP", viewport: { width: 1600, height: 1000 } });
    await ctx.addCookies([{ name: "Admin-Token", value: token, domain: "localhost", path: "/" }]);
    const page = await ctx.newPage();

    // ================= A5：多阻断一次性列全 =================
    await openListAt(page, fx.prefix, fx.multi.no);
    await openDeleteMenu(page, fx.multi.no);
    const errModal = await modalTexts(page);
    // 停留后再取一次，确认没有「关一个再弹一个」的逐次弹出。
    await page.waitForTimeout(1200);
    const errModalLater = await modalTexts(page);
    const a5Shot = await shoot(page, "delete-blockers-modal");
    const a5 =
      hasParts && hasInspection &&
      errModal.count === 1 &&
      errModalLater.count === 1 &&
      [BLOCKER_PARTS, BLOCKER_INSPECTION].every((needle) => errModal.bodyText.includes(needle)) &&
      errModal.titles.some((t) => t.includes(fx!.multi.no));
    writeJson("ui/delete-blockers-modal.json", {
      product: fx.multi.no,
      apiBlockers: blockers,
      modalCount: errModal.count,
      modalCountAfterWait: errModalLater.count,
      titles: errModal.titles,
      bodyText: errModal.bodyText,
      singleShot: errModal.count === 1 && errModalLater.count === 1,
    });
    assertUi(
      "PRD-DELETE-01-A5",
      "多个阻断同时命中时一次性列出全部原因，不逐次弹出",
      a5 ? "passed" : "failed",
      `产品 ${fx.multi.no} 接口阻断=${JSON.stringify(blockers)}；弹窗数=${errModal.count}（等待 1.2s 后仍为 ${errModalLater.count}），标题=${JSON.stringify(errModal.titles)}，正文含部件阻断=${errModal.bodyText.includes(BLOCKER_PARTS)}、含质检阻断=${errModal.bodyText.includes(BLOCKER_INSPECTION)}`,
      a5Shot,
    );
    // 关闭阻断弹窗（阻断弹窗只有一个确认按钮）
    await page.locator(".ant-modal-confirm .ant-btn-primary").first().click().catch(() => undefined);
    await page.waitForTimeout(700);

    // ================= A2：已有质检记录时禁止删除（api + db 复核） =================
    const delResp = await fetch(`${apiBase}/prop/production/products/${fx.multi.id}`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${token}` },
    });
    const delBody: any = await delResp.json().catch(() => ({}));
    const [multiAfter] = (await db.query(
      "SELECT deleted_time, active_manufacturing_no FROM prop_product WHERE product_id=?",
      [fx.multi.id],
    )) as unknown as [any[], unknown];
    const multiRow = multiAfter[0] || {};
    const a2 = hasInspection && Number(delBody.code) !== 200 && multiRow.deleted_time === null;
    writeJson("ui/delete-inspection-block.json", {
      product: fx.multi.no,
      apiBlockers: blockers,
      deleteCode: delBody.code,
      deleteMsg: delBody.msg,
      dbAfter: { deleted_time: multiRow.deleted_time, active_manufacturing_no: multiRow.active_manufacturing_no },
    });
    assertUi(
      "PRD-DELETE-01-A2",
      "已存在质检记录时禁止删除",
      a2 ? "passed" : "failed",
      `产品 ${fx.multi.no} 存在质检记录（prop_inspection 1 条）：delete-blockers 含「${BLOCKER_INSPECTION}」=${hasInspection}；DELETE 返回 code=${delBody.code}；事后 deleted_time=${JSON.stringify(multiRow.deleted_time)}`,
      "evidence/f4-real/ui/delete-inspection-block.json",
      "api",
    );

    // ================= A6：无阻断二次确认 + 文案三要素 =================
    const deleteCalls: string[] = [];
    page.on("request", (r) => {
      if (r.method() === "DELETE" && r.url().includes("/prop/production/products/")) deleteCalls.push(r.url());
    });
    await openListAt(page, fx.prefix, fx.clean.no);
    await openDeleteMenu(page, fx.clean.no);
    const confirmModal = await modalTexts(page);
    const a6Shot = await shoot(page, "delete-confirm-modal");
    const matched = CONFIRM_REQUIRED.filter((c) => c.pattern.test(confirmModal.bodyText)).map((c) => c.key);
    const missing = CONFIRM_REQUIRED.filter((c) => !c.pattern.test(confirmModal.bodyText)).map((c) => c.key);
    const a6 = confirmModal.count === 1 && confirmModal.titles.some((t) => t.includes(fx!.clean.no)) && missing.length === 0;
    writeJson("ui/delete-confirm-modal.json", {
      product: fx.clean.no,
      titles: confirmModal.titles,
      bodyText: confirmModal.bodyText,
      matched, missing,
    });
    assertUi(
      "PRD-DELETE-01-A6",
      "无阻断时必须二次确认，弹窗说明身份与历史保留、M 号不复用、衣体编号可重新入库",
      a6 ? "passed" : "failed",
      `产品 ${fx.clean.no} 弹窗标题=${JSON.stringify(confirmModal.titles)}；三要素命中=${JSON.stringify(matched)}，缺失=${JSON.stringify(missing)}`,
      a6Shot,
    );

    // ================= A7：取消不改变任何数据 =================
    const cancelBtn = page.locator(".ant-modal-confirm .ant-btn").filter({ hasText: "キャンセル" }).first();
    await cancelBtn.click();
    await page.waitForTimeout(1200);
    const modalGone = (await page.locator(".ant-modal-confirm").count()) === 0;
    const [afterRows] = (await db.query(
      "SELECT deleted_time, deleted_by, active_manufacturing_no FROM prop_product WHERE product_id=?",
      [fx.clean.id],
    )) as unknown as [any[], unknown];
    const row = afterRows[0] || {};
    const listStillHas = await page
      .locator("tbody tr.ant-table-row")
      .filter({ hasText: fx.clean.no })
      .count()
      .catch(() => 0);
    const a7Shot = await shoot(page, "delete-cancel-result");
    const a7 = modalGone && row.deleted_time === null && row.active_manufacturing_no === fx.clean.no && deleteCalls.length === 0;
    writeJson("ui/delete-cancel.json", {
      product: fx.clean.no,
      modalClosed: modalGone,
      dbAfter: { deleted_time: row.deleted_time, deleted_by: row.deleted_by, active_manufacturing_no: row.active_manufacturing_no },
      listStillHas,
      deleteRequests: deleteCalls,
    });
    assertUi(
      "PRD-DELETE-01-A7",
      "取消二次确认不改变任何数据",
      a7 ? "passed" : "failed",
      `点「キャンセル」后弹窗关闭=${modalGone}；DB deleted_time=${JSON.stringify(row.deleted_time)}、active_manufacturing_no=${JSON.stringify(row.active_manufacturing_no)}；列表中仍可见=${listStillHas > 0}；期间 DELETE 请求数=${deleteCalls.length}`,
      a7Shot,
    );
  } catch (error) {
    fatal = error instanceof Error ? `${error.message}\n${error.stack || ""}` : String(error);
    check("UI-DELETE-EXECUTION", "failed", `执行中断：${fatal.split("\n")[0]}`, []);
    writeJson("runtime/delete-modal-fatal.json", { error: fatal, at: capturedAt() });
  } finally {
    if (ctx) await ctx.close().catch(() => undefined);
    if (browser) await browser.close().catch(() => undefined);
    if (fx) await cleanup(db, fx).catch((e) => check("UI-DELETE-CLEANUP", "failed", `清理失败：${e?.message || e}`, []));
    await db.end().catch(() => undefined);

    const failed = assertions.filter((a) => a.status === "failed");
    const unconfirmed = assertions.filter((a) => a.status === "unconfirmed");
    writeJson("ui/delete-modal-assertions.json", {
      version: "1.0",
      script: "verify-product-delete-modal-ui",
      runId: process.env.QF_PRD_RUN_ID || "20261202-142445-00a6df7-01",
      changeId: process.env.QF_PRD_CHANGE_ID || "PRODUCT-LIST-001",
      tag,
      startedAt: capturedAt(),
      baseUrl,
      status: failed.length ? "failed" : unconfirmed.length ? "unconfirmed" : "passed",
      assertions,
      checks,
      fatal,
    });
    console.log(JSON.stringify({ status: failed.length ? "failed" : "passed", assertions: assertions.length, failed: failed.length }, null, 2));
    if (failed.length) process.exitCode = 1;
  }
}

main().catch((e) => {
  console.error("FATAL:", e?.message || e);
  process.exit(1);
});
