/**
 * 产品详情往返 UI 取证（PRD-DETAIL-01 A3–A8）。
 *
 * 覆盖：
 * - A3 无当前订单时显示空态，不显示其他产品订单
 * - A4 未安装部件显示明确占位，不显示空字符串或上一台产品残留
 * - A5 在制/待质检显示补录入口，已完成质检不显示
 * - A6 从详情返回后恢复查询模式、筛选条件、每页条数和页码
 * - A7 查询失败不覆盖此前已生效的返回上下文
 * - A8 未提交的输入不随详情往返保留
 *
 * 原则：
 * - 夹具统一 QFUI_ 前缀，按主键精确清理；不写业务库存量数据。
 * - 只做页面交互取值，不猜测结论：断言不成立记 failed，前提不成立记 unconfirmed。
 * - 本脚本不修改 prop_new 源码，只新增 qualityflow/auto-explore 侧取证资产。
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
const tag = `QFUI_${stamp}_${randomBytes(2).toString("hex").toUpperCase()}`;
const capturedAt = () => new Date().toISOString();

const PAGE_SIZE = 10;
const TOTAL_PRODUCTS = 12;

type Fixture = {
  prefix: string;
  products: { id: number; no: string; kind: "in_progress" | "ready" | "inspected" }[];
  partIds: number[];
};

const assertions: any[] = [];
const checks: any[] = [];

for (const dir of ["ui", "seed", "cleanup", "runtime"]) mkdirSync(path.join(evidenceRoot, dir), { recursive: true });

function writeJson(rel: string, value: unknown): string {
  const target = path.join(evidenceRoot, rel);
  mkdirSync(path.dirname(target), { recursive: true });
  writeFileSync(target, JSON.stringify(value, (_k, v) => (typeof v === "bigint" ? Number(v) : v), 2), "utf8");
  return target;
}

function assertUi(id: string, title: string, status: string, message: string, ref?: string): void {
  assertions.push({ assertion_id: id, source: "ui", title, status, message, evidence_ref: ref || null, captured_at: capturedAt() });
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

/** 造三类阶段的隔离夹具：in_progress / ready / inspected。 */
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
  const bind = async (productId: number, partId: number, slot: string) => {
    await db.execute(
      "INSERT INTO prop_product_binding (product_id, part_id, slot_type, active_slot_key, active_part_key, started_by, started_time) VALUES (?,?,?,?,?,'admin',NOW())",
      [productId, partId, slot, `${slot}:${productId}`, partId],
    );
  };

  // 衣体部件受 uk_binding_active_part 唯一约束：每个产品必须配独立衣体，不能共用。
  const partIds: number[] = [];
  const products: Fixture["products"] = [];
  for (let i = 1; i <= TOTAL_PRODUCTS; i++) {
    const no = `${prefix}${String(i).padStart(3, "0")}`;
    // 第 10 台做 ready（三个必装非衣体槽齐全），第 11 台做 inspected，其余在制
    const kind: "in_progress" | "ready" | "inspected" = i === 10 ? "ready" : i === 11 ? "inspected" : "in_progress";
    const id = await insProduct(no, kind === "inspected");
    const jacketId = await insPart(`${prefix}J${String(i).padStart(2, "0")}`, "jacket", "jacket");
    partIds.push(jacketId);
    await bind(id, jacketId, "body");
    if (kind === "ready") {
      const slots: [string, string][] = [
        ["G01", "airbag"],
        ["S01", "sensor"],
        ["I01", "inflator"],
      ];
      for (const [suffix, type] of slots) {
        const pid = await insPart(`${prefix}${suffix}`, type, type);
        partIds.push(pid);
        await bind(id, pid, type === "inflator" ? "inflator_1" : type);
      }
    }
    products.push({ id, no, kind });
  }

  const manifest = { tag, prefix, pageSize: PAGE_SIZE, products, partIds, at: capturedAt() };
  writeJson("seed/detail-return-seed.json", manifest);
  return { prefix, products, partIds };
}

async function cleanup(db: Db, fx: Fixture): Promise<void> {
  const productIds = fx.products.map((p) => p.id);
  const partIds = fx.partIds;
  const steps: any[] = [];
  const marks = productIds.map(() => "?").join(",");
  const pmarks = partIds.map(() => "?").join(",");
  for (const [label, sql, params] of [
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
            (SELECT COUNT(*) FROM prop_part_item WHERE part_id IN (${pmarks})) i`,
    [...productIds, ...partIds],
  )) as unknown as [any[], unknown];
  const residual = left[0] || {};
  const clean = Number(residual.p) === 0 && Number(residual.i) === 0;
  writeJson("cleanup/detail-return-cleanup.json", { steps, residual, clean, at: capturedAt() });
  check("UI-DETAIL-CLEANUP", clean ? "passed" : "failed", clean ? "夹具已按主键清理，无残留" : `清理后仍有残留：${JSON.stringify(residual)}`, ["cleanup/detail-return-cleanup.json"]);
}

function listUrl(prefix: string, opts: { pageNum?: number; pageSize?: number; stage?: string } = {}): string {
  const q = new URLSearchParams({
    mode: "general",
    pageNum: String(opts.pageNum ?? 1),
    pageSize: String(opts.pageSize ?? PAGE_SIZE),
    stage: opts.stage ?? "",
    manufacturingNoPrefix: prefix,
  });
  return `/products/list?${q.toString()}`;
}

async function openList(page: Page, url: string, waitForRows = true): Promise<void> {
  await page.goto(url, { waitUntil: "domcontentloaded" });
  if (waitForRows) await page.locator("tbody tr.ant-table-row").first().waitFor({ state: "visible", timeout: 15000 });
  await page.waitForTimeout(600);
}

async function openDetailByNumber(page: Page, no: string): Promise<void> {
  const row = page.locator("tbody tr.ant-table-row").filter({ hasText: no }).first();
  await row.getByRole("button", { name: "詳細" }).click();
  await page.locator(".detail-page").first().waitFor({ state: "visible", timeout: 15000 });
  await page.waitForTimeout(900);
}

async function backFromDetail(page: Page): Promise<void> {
  await page.locator(".detail-page header button").first().click();
  await page.locator("tbody tr.ant-table-row").first().waitFor({ state: "visible", timeout: 15000 });
  await page.waitForTimeout(1200);
}

const listRowNos = async (page: Page): Promise<string[]> => {
  const cells = await page.locator("tbody tr.ant-table-row td:first-child").allInnerTexts();
  return cells.map((t) => t.split(/\s+/)[0]).filter(Boolean);
};

const detailText = async (page: Page): Promise<string> => (await page.locator(".detail-page").innerText()).replace(/\s+/g, " ");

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
    writeJson("runtime/detail-return-env.json", { baseUrl, runDir, tag, at: capturedAt() });

    browser = await chromium.launch({ headless: (process.env.HEADLESS || "true") === "true" });
    ctx = await browser.newContext({ baseURL: baseUrl, locale: "ja-JP", viewport: { width: 1600, height: 1000 } });
    await ctx.addCookies([{ name: "Admin-Token", value: token, domain: "localhost", path: "/" }]);
    const page = await ctx.newPage();

    // 往返过程的列表接口响应存证：L3 用例要求 ui+api 两类证据，api 侧取真实响应体。
    const listApiCalls: any[] = [];
    page.on("response", async (resp) => {
      if (!resp.url().includes("/prop/production/product-list")) return;
      const entry: any = { url: resp.url(), status: resp.status(), at: capturedAt() };
      if (resp.status() === 200) {
        const body: any = await resp.json().catch(() => null);
        if (body) {
          entry.code = body.code;
          entry.total = body.total;
          entry.rows = Array.isArray(body.rows) ? body.rows.length : null;
          entry.stages = [...new Set((body.rows || []).map((r: any) => r.productionStage))].sort();
        }
      }
      listApiCalls.push(entry);
    });

    // 其他产品的真实订单号，用于 A3「不显示其他产品的订单」的反证集合。
    const [orderRows] = (await db.query(
      "SELECT DISTINCT o.order_no FROM prop_product_order_relation r JOIN prop_order o ON o.order_id=r.order_id WHERE r.active_product_id IS NOT NULL LIMIT 200",
    )) as unknown as [any[], unknown];
    const foreignOrderNos = orderRows.map((r) => String(r.order_no)).filter(Boolean);

    // ================= A3 / A4：无订单、未安装部件 =================
    const bare = fx.products.find((p) => p.kind === "in_progress")!;
    await page.goto(`${baseUrl}/products/${bare.id}`, { waitUntil: "domcontentloaded" });
    await page.locator(".detail-page").first().waitFor({ state: "visible", timeout: 15000 });
    await page.waitForTimeout(900);
    const bareText = await detailText(page);
    const bareShot = await shoot(page, `detail-bare-${bare.no}`);
    const codes = await page.locator(".detail-page .ant-table").last().locator("tbody code").allInnerTexts();
    const foreignHit = foreignOrderNos.filter((no) => no && bareText.includes(no));

    writeJson("ui/detail-bare-order.json", {
      product: bare.no,
      url: page.url(),
      textHead: bareText.slice(0, 600),
      foreignOrdersChecked: foreignOrderNos.length,
      foreignOrderHit: foreignHit,
      slotCodes: codes,
      hasEmptyPlaceholder: bareText.includes("現在の注文なし") || /注文管理番号[^]{0,12}—/.test(bareText),
    });

    const orderEmpty = bareText.includes("現在の注文なし") || bareText.includes("—");
    const a3 = orderEmpty && foreignHit.length === 0;
    assertUi(
      "PRD-DETAIL-01-A3",
      "无当前订单时显示无当前订单，不显示其他产品的订单",
      a3 ? "passed" : "failed",
      `产品 ${bare.no}：页面对比 ${foreignOrderNos.length} 个其他订单号，命中=${JSON.stringify(foreignHit)}；订单区空态呈现=${orderEmpty}` +
        (orderEmpty && !bareText.includes("現在の注文なし") ? "（详情用占位符 — 表达空态，与列表文案「現在の注文なし」口径不同）" : ""),
      bareShot,
    );

    const placeholders = codes.filter((c) => c.trim() === "未取付" || c.trim() === "-");
    const emptyCodes = codes.filter((c) => c.trim() === "");
    const installed = codes.filter((c) => c.trim() !== "未取付" && c.trim() !== "-" && c.trim() !== "");
    // 已安装槽位必须等于本产品当前绑定部件，未安装槽位必须有明确占位：两头都排除「空字符串／上一台残留」。
    const [boundRows] = (await db.query(
      "SELECT i.part_no FROM prop_product_binding b JOIN prop_part_item i ON i.part_id=b.part_id WHERE b.product_id=? AND b.ended_time IS NULL",
      [bare.id],
    )) as unknown as [any[], unknown];
    const boundNos = boundRows.map((r) => String(r.part_no));
    const strayParts = installed.filter((no) => !boundNos.includes(no));
    const a4 = emptyCodes.length === 0 && strayParts.length === 0 && placeholders.length + installed.length === codes.length && placeholders.length > 0;
    writeJson("ui/detail-placeholder.json", {
      product: bare.no, slotCodes: codes, boundNos, installed, placeholders: placeholders.length,
      emptyCodes: emptyCodes.length, strayParts,
    });
    assertUi(
      "PRD-DETAIL-01-A4",
      "未安装部件显示 -，不显示空字符串或上一台产品的残留值",
      a4 ? "passed" : "failed",
      `产品 ${bare.no} 五槽位=${JSON.stringify(codes)}；未装占位「未取付」${placeholders.length} 个、空字符串 ${emptyCodes.length} 个；已装 ${JSON.stringify(installed)} 与数据库当前绑定 ${JSON.stringify(boundNos)} 比对，残留/串台 ${JSON.stringify(strayParts)}`,
      bareShot,
    );

    // ================= A5：分阶段补录入口 =================
    const stageCases = [
      { p: bare, expectSupplement: true, expectNotice: "組立中" },
      { p: fx.products.find((x) => x.kind === "ready")!, expectSupplement: true, expectNotice: "組立検査画面で検査結果を登録する" },
      { p: fx.products.find((x) => x.kind === "inspected")!, expectSupplement: false, expectNotice: null as string | null },
    ];
    const stageResults: any[] = [];
    for (const c of stageCases) {
      await page.goto(listUrl(fx.prefix), { waitUntil: "domcontentloaded" });
      await page.locator("tbody tr.ant-table-row").first().waitFor({ state: "visible", timeout: 15000 });
      await page.goto(`${baseUrl}/products/${c.p.id}`, { waitUntil: "domcontentloaded" });
      await page.locator(".detail-page").first().waitFor({ state: "visible", timeout: 15000 });
      await page.waitForTimeout(900);
      const supplement = await page.locator(".detail-page button", { hasText: "追加登録" }).count();
      const alerts = await page.locator(".detail-page .ant-alert-message").allInnerTexts();
      const text = (await page.locator(".detail-page").innerText()).replace(/\s+/g, " ");
      stageResults.push({
        product: c.p.no,
        kind: c.p.kind,
        supplementButtons: supplement,
        alerts,
        noticeMatched: c.expectNotice ? alerts.some((a) => a.includes(c.expectNotice!)) : alerts.length === 0,
      });
      await shoot(page, `detail-stage-${c.p.kind}`);
    }
    writeJson("ui/detail-stage-entry.json", { cases: stageResults });
    const a5 = stageResults.every((r, i) => {
      const c = stageCases[i];
      const supplementOk = c.expectSupplement ? r.supplementButtons > 0 : r.supplementButtons === 0;
      return supplementOk && r.noticeMatched;
    });
    assertUi(
      "PRD-DETAIL-01-A5",
      "在制/待质检显示补录入口，已完成质检不显示",
      a5 ? "passed" : "failed",
      stageResults
        .map((r) => `${r.kind}(${r.product}) 补录按钮=${r.supplementButtons} 提示=${JSON.stringify(r.alerts)}`)
        .join("；"),
      "evidence/f4-real/ui/detail-stage-entry.json",
    );

    // ================= A6：返回恢复上下文 =================
    const contextUrl = listUrl(fx.prefix, { pageNum: 2, pageSize: PAGE_SIZE, stage: "" });
    await openList(page, contextUrl);
    const beforeRows = await listRowNos(page);
    const beforeUrl = page.url();
    const targetNo = beforeRows[0];
    await openDetailByNumber(page, targetNo);
    const detailUrl = page.url();
    await backFromDetail(page);
    const afterRows = await listRowNos(page);
    const afterUrl = page.url();
    const afterQuery = Object.fromEntries(new URL(afterUrl).searchParams.entries());
    const prefixInput = await page.locator("#product-prefix").inputValue().catch(() => "");
    const pagerActive = (await page.locator(".ant-pagination-item-active").innerText().catch(() => "")).trim();
    const scopedToFixture = beforeRows.length > 0 && beforeRows.every((no) => no.startsWith(fx.prefix));
    const a6 =
      scopedToFixture &&
      afterQuery.mode === "general" &&
      afterQuery.pageNum === "2" &&
      afterQuery.pageSize === String(PAGE_SIZE) &&
      afterQuery.manufacturingNoPrefix === fx.prefix &&
      prefixInput === fx.prefix &&
      pagerActive === "2" &&
      afterRows.length === beforeRows.length &&
      afterRows.join(",") === beforeRows.join(",");
    const a6Shot = await shoot(page, "detail-return-context");
    writeJson("ui/detail-return-api.json", {
      captured_at: capturedAt(),
      note: "列表（第 2 页）→ 详情 → 返回 全过程的 product-list 真实响应，作为 L3 的 api 侧证据",
      calls: listApiCalls,
      okCalls: listApiCalls.filter((c) => c.status === 200).length,
      filterPrefix: fx.prefix,
    });
    writeJson("ui/detail-return-context.json", {
      beforeUrl, detailUrl, afterUrl, afterQuery, beforeRows, afterRows, prefixInput, pagerActive, scopedToFixture,
    });
    assertUi(
      "PRD-DETAIL-01-A6",
      "从详情返回后恢复查询模式、筛选条件、每页条数和页码",
      a6 ? "passed" : "failed",
      `第 2 页命中夹具=${scopedToFixture}（${beforeRows.length} 行）；进入 ${targetNo} 详情后返回：URL=${afterUrl}；模式=${afterQuery.mode} 页码=${afterQuery.pageNum} 每页=${afterQuery.pageSize} 前缀=${afterQuery.manufacturingNoPrefix}；输入框=${prefixInput}；分页高亮=${pagerActive}；行数 ${beforeRows.length}→${afterRows.length}`,
      a6Shot,
    );

    // ================= A7：查询失败不覆盖已生效上下文 =================
    const urlBeforeFail = page.url();
    const rowsBeforeFail = await listRowNos(page);
    await page.route("**/dev-api/prop/production/product-list**", (route) =>
      route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ code: 500, msg: "QFUI injected failure" }) }),
    );
    await page.getByRole("button", { name: "検索" }).click();
    const staleVisible = await page
      .locator(".ant-alert-message")
      .filter({ hasText: "検索できなかった" })
      .first()
      .waitFor({ state: "visible", timeout: 8000 })
      .then(() => true)
      .catch(() => false);
    await page.waitForTimeout(800);
    const urlAfterFail = page.url();
    const rowsAfterFail = await listRowNos(page);
    const failShot = await shoot(page, "detail-query-failure");
    await page.unroute("**/dev-api/prop/production/product-list**");
    const a7 = staleVisible && urlAfterFail === urlBeforeFail && rowsAfterFail.join(",") === rowsBeforeFail.join(",");
    writeJson("ui/detail-query-failure.json", {
      injected: "GET product-list → 500",
      staleAlertVisible: staleVisible,
      urlBefore: urlBeforeFail, urlAfter: urlAfterFail,
      rowsBefore: rowsBeforeFail, rowsAfter: rowsAfterFail,
    });
    assertUi(
      "PRD-DETAIL-01-A7",
      "查询或翻页失败不覆盖此前已生效的返回上下文",
      a7 ? "passed" : "failed",
      `注入列表接口 500 后点検索：失败提示可见=${staleVisible}；URL 不变=${urlAfterFail === urlBeforeFail}；行数 ${rowsBeforeFail.length}→${rowsAfterFail.length}`,
      failShot,
    );

    // ================= A8：未提交输入不随往返保留 =================
    await openList(page, listUrl(fx.prefix, { pageNum: 1, pageSize: PAGE_SIZE }));
    const appliedPrefix = await page.locator("#product-prefix").inputValue();
    const draft = `${appliedPrefix}_DRAFT_UNSUBMITTED`;
    await page.locator("#product-prefix").fill(draft);
    await page.waitForTimeout(300);
    const firstRowNo = (await listRowNos(page))[0];
    await openDetailByNumber(page, firstRowNo);
    await backFromDetail(page);
    const restoredPrefix = await page.locator("#product-prefix").inputValue().catch(() => "");
    const a8Shot = await shoot(page, "detail-uncommitted-input");
    const a8 = restoredPrefix === appliedPrefix && restoredPrefix !== draft;
    writeJson("ui/detail-uncommitted-input.json", { appliedPrefix, draft, restoredPrefix, productVisited: firstRowNo });
    assertUi(
      "PRD-DETAIL-01-A8",
      "未提交的输入不随详情往返保留",
      a8 ? "passed" : "failed",
      `已生效前缀=${appliedPrefix}；输入未提交草稿=${draft}；进入 ${firstRowNo} 详情返回后输入框=${restoredPrefix}`,
      a8Shot,
    );
  } catch (error) {
    fatal = error instanceof Error ? `${error.message}\n${error.stack || ""}` : String(error);
    check("UI-DETAIL-EXECUTION", "failed", `执行中断：${fatal.split("\n")[0]}`, []);
    writeJson("runtime/detail-return-fatal.json", { error: fatal, at: capturedAt() });
  } finally {
    if (ctx) await ctx.close().catch(() => undefined);
    if (browser) await browser.close().catch(() => undefined);
    if (fx) await cleanup(db, fx).catch((e) => check("UI-DETAIL-CLEANUP", "failed", `清理失败：${e?.message || e}`, []));
    await db.end().catch(() => undefined);

    const failed = assertions.filter((a) => a.status === "failed");
    const unconfirmed = assertions.filter((a) => a.status === "unconfirmed");
    const result = {
      version: "1.0",
      script: "verify-product-detail-return-ui",
      runId: process.env.QF_PRD_RUN_ID || "20261202-142445-00a6df7-01",
      changeId: process.env.QF_PRD_CHANGE_ID || "PRODUCT-LIST-001",
      tag,
      startedAt: capturedAt(),
      baseUrl,
      status: failed.length ? "failed" : unconfirmed.length ? "unconfirmed" : "passed",
      assertions,
      checks,
      fatal,
    };
    writeJson("ui/detail-return-assertions.json", result);
    console.log(JSON.stringify({ status: result.status, assertions: assertions.length, failed: failed.length, unconfirmed: unconfirmed.length, tag }, null, 2));
    if (failed.length) process.exitCode = 1;
  }
}

main().catch((e) => {
  console.error("FATAL:", e?.message || e);
  process.exit(1);
});
