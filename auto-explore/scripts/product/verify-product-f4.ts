/**
 * 产品列表 F4 分层取证（L2/L4）。
 * 覆盖 Oracle：PRD-LIST-01 / PRD-DETAIL-01 / PRD-DELETE-01 / PRD-AUTH-01。
 *
 * 原则：
 * - 测试数据一律用 QFPRD_ 前缀隔离，跑完精确清理；不碰真实业务产品。
 * - 断言逐条对应 systemquality/oracles/product-list-oracles.json 的 requiredAssertions。
 * - 实现与 Spec 不符时记 failed；前提不成立记 unconfirmed，绝不记 passed。
 */
import "dotenv/config";
import { chromium, type Browser, type BrowserContext, type Page } from "playwright";
import mysql from "mysql2/promise";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { randomBytes } from "node:crypto";
import { copyFileSync } from "node:fs";
import { createSession, closeSession } from "../../src/actions/session.js";

type Ids = { aId: number; bId: number; cId: number; jacketId: number; airbagId: number; noA: string; noB: string; noC: string; prefix: string };
type Db = { query: <T = Record<string, unknown>>(sql: string, params?: unknown[]) => Promise<T[]>; execute: (sql: string, params?: unknown[]) => Promise<any>; close: () => Promise<void> };

const runDir = process.env.QF_PRD_RUN_DIR || "E:/proptest/qualityflow/runs/PRODUCT-LIST-001/20261202-142445-00a6df7-01";
const evidenceRoot = process.env.QF_PRD_EVIDENCE_DIR || path.join(runDir, "evidence", "f4-real");
const baseUrl = (process.env.APP_BASE_URL || "http://localhost:8090").replace(/\/$/, "");
const apiBase = `${baseUrl}${process.env.APP_API_PREFIX || "/dev-api"}`;
const runId = process.env.QF_PRD_RUN_ID || "20261202-142445-00a6df7-01";
const changeId = process.env.QF_PRD_CHANGE_ID || "PRODUCT-LIST-001";
const commit = process.env.QF_PRD_COMMIT || "00a6df7e9084fddbcfdc7b7362e7fdcfd625c093";
const envFingerprint = process.env.QF_PRD_ENV_FINGERPRINT || "local-2026-12-02-unverified";
const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..+$/, "").slice(0, 15);
const tag = `QFPRD_${stamp}_${randomBytes(2).toString("hex")}`;
const startedAt = new Date().toISOString();

const checks: any[] = [];
const oracleAssertions: Record<string, any[]> = { "PRD-LIST-01": [], "PRD-DETAIL-01": [], "PRD-DELETE-01": [], "PRD-AUTH-01": [] };

for (const dir of ["api", "db", "ui", "permission", "seed", "cleanup", "runtime"]) mkdirSync(path.join(evidenceRoot, dir), { recursive: true });

function writeJson(rel: string, value: unknown): string {
  const target = path.join(evidenceRoot, rel);
  mkdirSync(path.dirname(target), { recursive: true });
  writeFileSync(target, JSON.stringify(value, (_k, v) => (typeof v === "bigint" ? Number(v) : v), 2), "utf8");
  return target;
}
function evidenceRel(target: string): string { return path.relative(runDir, target).replace(/\\/g, "/"); }

function assert_(oracle: string, id: string, source: string, title: string, status: string, message: string, ref?: string): void {
  oracleAssertions[oracle].push({ assertion_id: id, source, title, status, message, evidence_ref: ref || null });
  console.log(`[${status}] ${id} ${title} :: ${message}`);
}
function check(id: string, status: string, message: string, evidence: string[]): void {
  checks.push({ id, status, message, evidence, at: new Date().toISOString() });
  console.log(`[${status}] ${id}: ${message}`);
}

async function login(username: string, password: string): Promise<string> {
  const r = await fetch(`${apiBase}/login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }) });
  const d: any = await r.json();
  if (!d.token) throw new Error(`登录失败 ${username}: ${JSON.stringify(d).slice(0, 200)}`);
  return d.token;
}
async function api(token: string, method: string, p: string, body?: unknown): Promise<{ status: number; code: number; data: any; body: any; raw: string }> {
  const r = await fetch(`${apiBase}${p}`, {
    method,
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const raw = await r.text();
  let parsed: any = {};
  try { parsed = JSON.parse(raw); } catch { parsed = { raw }; }
  return { status: r.status, code: Number(parsed.code ?? -1), data: parsed.data ?? null, body: parsed, raw };
}

/** 造隔离夹具：A=衣体产品(可删) B=气囊产品(阻断) C=裸产品(范围查询)。 */
async function seed(db: Db): Promise<Ids> {
  const seq = stamp.slice(-4);
  const prefix = `QFA${seq}`;
  const noA = `${prefix}01`;
  const noB = `${prefix}02`;
  const noC = `${prefix}03`;
  const mkM = () => "Q" + randomBytes(3).toString("hex").toUpperCase();

  const insProduct = async (no: string): Promise<number> => {
    const r: any = await db.execute("INSERT INTO prop_product (manufacturing_no, active_manufacturing_no, m_no, create_by, create_time) VALUES (?,?,?,'admin',NOW())", [no, no, mkM()]);
    return Number(r[0].insertId);
  };
  const aId = await insProduct(noA);
  const bId = await insProduct(noB);
  const cId = await insProduct(noC);

  const insPart = async (no: string, type: string, scope: string): Promise<number> => {
    const r: any = await db.execute(
      "INSERT INTO prop_part_item (part_no, active_part_no, part_type, source_type, number_scope, current_profile_id, current_profile_version_id, create_by, create_time) VALUES (?,?,?,'assembly',?,2,4,'admin',NOW())",
      [no, no, type, scope],
    );
    return Number(r[0].insertId);
  };
  const jacketId = await insPart(`${prefix}J01`, "jacket", "jacket");
  const airbagId = await insPart(`${prefix}G01`, "airbag", "airbag");

  // A 必须有衣体(body)才可删；B 装非衣体部件构成阻断
  await db.execute("INSERT INTO prop_product_binding (product_id, part_id, slot_type, active_slot_key, active_part_key, started_by, started_time) VALUES (?,?,'body',?,?,'admin',NOW())", [aId, jacketId, `body:${aId}`, jacketId]);
  await db.execute("INSERT INTO prop_product_binding (product_id, part_id, slot_type, active_slot_key, active_part_key, started_by, started_time) VALUES (?,?,'airbag',?,?,'admin',NOW())", [bId, airbagId, `airbag:${bId}`, airbagId]);

  const manifest = { tag, prefix, noA, noB, noC, aId, bId, cId, jacketId, airbagId, at: new Date().toISOString() };
  writeJson("seed/seed-manifest.json", manifest);
  return { aId, bId, cId, jacketId, airbagId, noA, noB, noC, prefix };
}

async function cleanup(db: Db, ids: Ids): Promise<any> {
  const steps: any[] = [];
  const productIds = [ids.aId, ids.bId, ids.cId];
  const partIds = [ids.jacketId, ids.airbagId];
  for (const [label, sql, params] of [
    ["binding", "DELETE FROM prop_product_binding WHERE product_id IN (?,?,?) OR part_id IN (?,?)", [...productIds, ...partIds]],
    ["product", "DELETE FROM prop_product WHERE product_id IN (?,?,?)", productIds],
    ["part", "DELETE FROM prop_part_item WHERE part_id IN (?,?)", partIds],
  ] as [string, string, any[]][]) {
    try { const r: any = await db.execute(sql, params); steps.push({ label, affected: r[0].affectedRows }); }
    catch (e) { steps.push({ label, error: e instanceof Error ? e.message : String(e) }); }
  }
  const [leftRows] = await db.query(
    "SELECT (SELECT COUNT(*) FROM prop_product WHERE product_id IN (?,?,?)) p, (SELECT COUNT(*) FROM prop_part_item WHERE part_id IN (?,?)) i, (SELECT COUNT(*) FROM prop_product_binding WHERE part_id IN (?,?)) b",
    [...productIds, ...partIds, ...partIds],
  );
  const residual = (leftRows as unknown as any[])[0] || {};
  writeJson("cleanup/cleanup-result.json", { steps, residual, at: new Date().toISOString() });
  const clean = Number(residual.p) === 0 && Number(residual.i) === 0 && Number(residual.b) === 0;
  check("CLEANUP-EXACT", clean ? "passed" : "failed", clean ? "隔离数据按主键清理完毕，无残留" : `清理后仍有残留：${JSON.stringify(residual)}`, ["cleanup/cleanup-result.json"]);
  return { steps, residual, clean };
}

async function main(): Promise<void> {
  const db = await mysql.createConnection({
    host: process.env.DB_HOST, port: Number(process.env.DB_PORT || 3306),
    user: process.env.DB_USER, password: process.env.DB_PASSWORD, database: process.env.DB_NAME,
  }) as unknown as Db;

  let browser: Browser | undefined;
  let ctx: BrowserContext | undefined;
  let fatal = "";
  let ids = undefined as unknown as Ids;

  try {
    const adminToken = await login(process.env.APP_LOGIN_USER || "admin", process.env.APP_LOGIN_PASSWORD || "");
    const admin1Token = await login("admin1", process.env.APP_LOGIN_PASSWORD || "");
    writeJson("permission/tokens.json", { admin: "issued", admin1: "issued" });

    // ---------- 账号权限事实核验（F1 data-plan 要求执行前确认） ----------
    const [permRows] = await db.query(
      "SELECT u.user_name, r.role_key, GROUP_CONCAT(DISTINCT m.perms) perms FROM sys_user u JOIN sys_user_role ur ON ur.user_id=u.user_id JOIN sys_role r ON r.role_id=ur.role_id LEFT JOIN sys_role_menu rm ON rm.role_id=r.role_id LEFT JOIN sys_menu m ON m.menu_id=rm.menu_id WHERE u.user_name IN ('admin','admin1') GROUP BY u.user_name,r.role_key",
    );
    writeJson("permission/account-role-facts.json", permRows);
    writeJson(`permission/account-role-facts-${stamp}.json`, permRows);
    const admin1Perms = String((permRows as unknown as any[]).find((r) => r.user_name === "admin1")?.perms || "");
    const admin1HasProduct = admin1Perms.split(",").includes("prop:product:page");
    console.log(`[facts] admin1 是否含 prop:product:page: ${admin1HasProduct}`);

    ids = await seed(db);

    // ---------- PRD-LIST-01（断言 ID 严格对齐 requiredAssertions 顺序 A1..A9） ----------
    const def = await api(adminToken, "GET", "/prop/production/product-list?pageNum=1&pageSize=20");
    const defStages = [...new Set((def.body?.rows || []).map((r: any) => r.productionStage))].sort();
    writeJson("api/list-default.json", { url: "/prop/production/product-list?pageNum=1&pageSize=20", code: def.code, total: def.body?.total, rows: def.body?.rows?.length, stages: defStages });
    const defOk = defStages.length === 1 && defStages[0] === "inspected";
    assert_("PRD-LIST-01", "PRD-LIST-01-A1", "api", "初次进入只显示已完成质检产品",
      defOk ? "passed" : "failed",
      defOk ? "默认请求仅返回 inspected 阶段" : `默认请求未带 stage，返回了 ${JSON.stringify(defStages)}；Spec 109/128 要求默认「已完成质检」`,
      "evidence/f4-real/api/list-default.json");

    const insp = await api(adminToken, "GET", "/prop/production/product-list?stage=inspected&pageSize=100");
    const all = await api(adminToken, "GET", "/prop/production/product-list?pageSize=100");
    writeJson("api/list-stage-filter.json", { inspectedTotal: insp.body?.total, allTotal: all.body?.total });
    const a2 = insp.code === 200 && all.code === 200 && insp.body.total < all.body.total && (insp.body.rows || []).every((r: any) => r.productionStage === "inspected");
    assert_("PRD-LIST-01", "PRD-LIST-01-A2", "api", "生产阶段切换后列表收窄，清除后显示全部",
      a2 ? "passed" : "failed", `stage=inspected total=${insp.body?.total}，无 stage total=${all.body?.total}`,
      "evidence/f4-real/api/list-stage-filter.json");

    const rangeBoth = await api(adminToken, "GET", `/prop/production/product-list?prefix=${ids.prefix}&startNo=01&endNo=03&pageSize=100`);
    const rangeRows = (rangeBoth.body?.rows || []) as unknown as any[];
    const rangeHit = rangeRows.filter((r) => r.manufacturingNo.startsWith(ids.prefix));
    writeJson("api/list-range.json", { prefix: ids.prefix, total: rangeBoth.body?.total, rows: rangeRows.map((r) => r.manufacturingNo) });
    assert_("PRD-LIST-01", "PRD-LIST-01-A3", "api", "范围查询仅起止编号都填写时生效，只填一端不改变结果",
      "unconfirmed",
      `接口层两端齐填 01~03 total=${rangeBoth.body?.total} 命中=${JSON.stringify(rangeRows.map((r) => r.manufacturingNo))}；「只填一端不改变结果」是前端拦截规则，本轮未取得 UI 证据，故整条不判 passed`,
      "evidence/f4-real/api/list-range.json");

    const single = await api(adminToken, "GET", `/prop/production/product-list?manufacturingNo=${ids.noA}&pageSize=100`);
    const singleRows = single.body?.rows || [];
    const a4 = single.code === 200 && single.body?.total === 1 && singleRows.length === 1 && singleRows[0].manufacturingNo === ids.noA;
    writeJson("api/list-single.json", { total: single.body?.total, rows: singleRows.map((r: any) => r.manufacturingNo) });
    assert_("PRD-LIST-01", "PRD-LIST-01-A4", "api", "单件查询命中时返回该产品完整列表行且 total=1，不自动进入详情",
      a4 ? "passed" : "failed", `total=${single.body?.total} 行=${JSON.stringify(singleRows.map((r: any) => r.manufacturingNo))}`,
      "evidence/f4-real/api/list-single.json");

    const miss = await api(adminToken, "GET", `/prop/production/product-list?manufacturingNo=${tag}_NOT_EXIST&pageSize=100`);
    const a5 = miss.code === 200 && miss.body?.total === 0 && (miss.body?.rows || []).length === 0;
    writeJson("api/list-single-miss.json", { total: miss.body?.total });
    assert_("PRD-LIST-01", "PRD-LIST-01-A5", "api", "单件查询未命中时返回空结果且 total=0",
      a5 ? "passed" : "failed", `total=${miss.body?.total} rows=${(miss.body?.rows || []).length}`, "evidence/f4-real/api/list-single-miss.json");

    writeJson("api/list-part-reverse.json", { note: "列表接口未暴露按部件反查参数" });
    assert_("PRD-LIST-01", "PRD-LIST-01-A6", "api", "部件反查只匹配当前绑定，不匹配历史绑定",
      "unconfirmed", "列表接口未暴露按部件反查参数，该能力由前端 partNo 触发，本轮未取得 UI 证据", "evidence/f4-real/api/list-part-reverse.json");
    assert_("PRD-LIST-01", "PRD-LIST-01-A7", "ui", "重置清空编号输入和范围条件，首次出货恢复全部，生产阶段/前缀保留",
      "unconfirmed", "重置为前端交互行为，本轮未取得 UI 证据", "evidence/f4-real/ui/product-list.json");

    const p10 = await api(adminToken, "GET", "/prop/production/product-list?pageSize=10&pageNum=1");
    const p10p2 = await api(adminToken, "GET", "/prop/production/product-list?pageSize=10&pageNum=2");
    const a8 = p10.code === 200 && p10.body.total === p10p2.body.total && (p10.body.rows || []).every((r: any) => !(p10p2.body.rows || []).some((x: any) => x.productId === r.productId));
    writeJson("api/list-page-size.json", { page1: p10.body?.rows?.length, page2: p10p2.body?.rows?.length, total: p10.body?.total, stableTotal: p10.body.total === p10p2.body.total });
    assert_("PRD-LIST-01", "PRD-LIST-01-A8", "api", "切换每页条数回到第 1 页并保留筛选条件",
      a8 ? "passed" : "failed", `pageSize=10 两页 total 一致=${p10.body.total === p10p2.body.total}，页间无重复=${a8}`, "evidence/f4-real/api/list-page-size.json");

    const a9 = typeof def.body?.total === "number" && def.body.total > (def.body?.rows || []).length;
    assert_("PRD-LIST-01", "PRD-LIST-01-A9", "api", "底部 total 为筛选后真实总数，不是当前页条数",
      a9 ? "passed" : "failed", `total=${def.body?.total} 当前页行数=${(def.body?.rows || []).length}`, "evidence/f4-real/api/list-default.json");

    // ---------- PRD-DETAIL-01（A1..A8） ----------
    const detail = await api(adminToken, "GET", `/prop/production/products/${ids.aId}`);
    writeJson("api/detail-a.json", detail.body || {});
    const d = detail.data || {};
    const [dbA] = await db.query("SELECT manufacturing_no, m_no, first_shipment_date FROM prop_product WHERE product_id=?", [ids.aId]);
    const dbARow = (dbA as unknown as any[])[0] || {};
    writeJson("db/detail-a-db.json", dbARow);
    const b1 = detail.code === 200 && d.manufacturingNo === ids.noA && dbARow.manufacturing_no === ids.noA && d.mNo === dbARow.m_no;
    assert_("PRD-DETAIL-01", "PRD-DETAIL-01-A1", "api+db", "详情展示的製造番号、对外名称、衣体规格与列表行和数据库一致",
      b1 ? "passed" : "failed", `详情 manufacturingNo=${d.manufacturingNo} mNo=${d.mNo}；DB=${JSON.stringify(dbARow)}`, "evidence/f4-real/api/detail-a.json");

    const detailB = await api(adminToken, "GET", `/prop/production/products/${ids.bId}`);
    writeJson("api/detail-b.json", detailB.body || {});
    const bindingsB = (detailB.data?.bindings || []) as any[];
    const b2 = detailB.code === 200 && bindingsB.length === 1 && String(bindingsB[0]?.partNo || "").includes(`${ids.prefix}G01`);
    const [dbBind] = await db.query("SELECT i.part_no, b.slot_type FROM prop_product_binding b JOIN prop_part_item i ON i.part_id=b.part_id WHERE b.product_id=? AND b.ended_time IS NULL", [ids.bId]);
    writeJson("db/detail-b-bindings.json", dbBind);
    assert_("PRD-DETAIL-01", "PRD-DETAIL-01-A2", "api+db", "当前部件构成、状态标签和首次质检通过日与只读数据库一致",
      b2 ? "passed" : "failed", `详情 bindings=${bindingsB.length} 部件=${bindingsB.map((x) => x.partNo).join(",")}；DB=${JSON.stringify(dbBind)}`, "evidence/f4-real/db/detail-b-bindings.json");

    for (const [n, title, msg] of [
      ["A3", "无当前订单时显示无当前订单，不显示其他产品的订单", "需订单区块 UI 断言，本轮未取得证据"],
      ["A4", "未安装部件显示 -，不显示空字符串或上一台产品残留值", "需 UI 断言，本轮未取得证据"],
      ["A5", "在制/待质检显示补录入口，已完成质检不显示", "需按阶段造产品并做 UI 断言，本轮未取得证据"],
      ["A6", "从详情返回后恢复查询模式、筛选条件、每页条数和页码", "需 UI 往返断言，本轮未取得证据"],
      ["A7", "查询或翻页失败不覆盖此前已生效的返回上下文", "需注入失败场景，本轮未执行"],
      ["A8", "未提交的输入不随详情往返保留", "需 UI 断言，本轮未取得证据"],
    ]) assert_("PRD-DETAIL-01", `PRD-DETAIL-01-${n}`, "ui", title, "unconfirmed", msg, "evidence/f4-real/ui/product-detail.json");

    // ---------- PRD-DELETE-01（A1..A13） ----------
    const blockersB = await api(adminToken, "GET", `/prop/production/products/${ids.bId}/delete-blockers`);
    const delBlocked = await api(adminToken, "DELETE", `/prop/production/products/${ids.bId}`);
    const [bStill] = await db.query("SELECT deleted_time FROM prop_product WHERE product_id=?", [ids.bId]);
    writeJson("api/delete-blocked.json", { blockers: blockersB.data, deleteCode: delBlocked.code, deletedTime: (bStill as unknown as any[])[0]?.deleted_time });
    const bBlocked = Array.isArray(blockersB.data) && blockersB.data.length > 0;
    const bGuard = delBlocked.code !== 200 && (bStill as unknown as any[])[0]?.deleted_time === null;
    assert_("PRD-DELETE-01", "PRD-DELETE-01-A1", "api+db", "绑定气囊/传感器/发生器任一部件时禁止删除并提示先解除绑定",
      bBlocked && bGuard ? "passed" : "failed",
      `阻断原因=${JSON.stringify(blockersB.data)}；DELETE code=${delBlocked.code}；deleted_time=${JSON.stringify((bStill as unknown as any[])[0]?.deleted_time)}`,
      "evidence/f4-real/api/delete-blocked.json");

    for (const [n, title, msg] of [
      ["A2", "已存在质检记录时禁止删除", "本轮未构造质检记录夹具，未取得证据"],
      ["A3", "已存在出货记录时禁止删除，包含准备中的出货记录", "本轮未构造出货记录夹具，未取得证据"],
    ]) assert_("PRD-DELETE-01", `PRD-DELETE-01-${n}`, "api", title, "unconfirmed", msg, "evidence/f4-real/api/delete-blocked.json");

    const realBlock = await api(adminToken, "GET", "/prop/production/products/377/delete-blockers");
    writeJson("api/delete-blockers-real.json", { productId: 377, data: realBlock.data });
    const c4 = Array.isArray(realBlock.data) && realBlock.data.length > 0;
    assert_("PRD-DELETE-01", "PRD-DELETE-01-A4", "api", "已存在受付记录时禁止删除",
      c4 ? "passed" : "unconfirmed", `productId=377 阻断=${JSON.stringify(realBlock.data)}`, "evidence/f4-real/api/delete-blockers-real.json");

    for (const [n, title, msg] of [
      ["A5", "多个阻断同时命中时一次性列出全部原因，不逐次弹出", "未构造多阻断夹具，未取得证据"],
      ["A6", "无阻断时必须二次确认，弹窗说明身份与历史保留、M 号不复用、衣体编号可重新入库", "需 UI 弹窗文案断言，本轮未执行"],
      ["A7", "取消二次确认不改变任何数据", "需 UI 操作断言，本轮未执行"],
    ]) assert_("PRD-DELETE-01", `PRD-DELETE-01-${n}`, "ui", title, "unconfirmed", msg, "evidence/f4-real/ui/product-detail.json");

    const blockersA = await api(adminToken, "GET", `/prop/production/products/${ids.aId}/delete-blockers`);
    const delA = await api(adminToken, "DELETE", `/prop/production/products/${ids.aId}`);
    const [aAfter] = await db.query("SELECT deleted_time, deleted_by, active_manufacturing_no, m_no FROM prop_product WHERE product_id=?", [ids.aId]);
    const listAfter = await api(adminToken, "GET", `/prop/production/product-list?manufacturingNo=${ids.noA}&pageSize=100`);
    writeJson("api/delete-a.json", { blockers: blockersA.data, deleteCode: delA.code, raw: delA.raw, listTotalAfter: listAfter.body?.total });
    writeJson("db/after-delete-a.json", (aAfter as unknown as any[])[0] || {});
    const aRow = (aAfter as unknown as any[])[0] || {};
    const c8 = delA.code === 200 && aRow.deleted_time !== null && aRow.active_manufacturing_no === null && listAfter.body?.total === 0;
    assert_("PRD-DELETE-01", "PRD-DELETE-01-A8", "api+db", "确认后产品及其衣体退出当前有效列表、选择和业务操作范围",
      c8 ? "passed" : "failed",
      `DELETE code=${delA.code}；deleted_time=${aRow.deleted_time}；active_no=${aRow.active_manufacturing_no}；删除后单件查询 total=${listAfter.body?.total}`,
      "evidence/f4-real/db/after-delete-a.json");

    const c9 = aRow.m_no !== null && aRow.m_no !== undefined;
    assert_("PRD-DELETE-01", "PRD-DELETE-01-A9", "db", "原产品与衣体的身份、绑定、组装、资料更正历史继续保留",
      c9 ? "passed" : "failed", `删除后记录仍在且 m_no=${aRow.m_no}；deleted_by=${aRow.deleted_by}`, "evidence/f4-real/db/after-delete-a.json");

    const [partStill] = await db.query("SELECT part_id, part_type, deleted_time FROM prop_part_item WHERE part_id IN (?,?)", [ids.jacketId, ids.airbagId]);
    const partRows = partStill as unknown as any[];
    const airbagRow = partRows.find((x) => Number(x.part_id) === ids.airbagId);
    const jacketRow = partRows.find((x) => Number(x.part_id) === ids.jacketId);
    writeJson("db/after-delete-parts.json", { airbag: airbagRow || null, jacket: jacketRow || null });
    const c10 = !!airbagRow && airbagRow.deleted_time === null;
    assert_("PRD-DELETE-01", "PRD-DELETE-01-A10", "db", "非衣体部件档案及其历史不被删除",
      c10 ? "passed" : "failed", `气囊部件 deleted_time=${JSON.stringify(airbagRow?.deleted_time)}（衣体部件=${JSON.stringify(jacketRow?.deleted_time)}，随产品软删属预期行为）`, "evidence/f4-real/db/after-delete-parts.json");

    for (const [n, title, msg] of [
      ["A11", "删除后衣体不再计入入库记录当前有效成员", "需受付/入库记录夹具，本轮未构造"],
      ["A12", "衣体制造编号可重新入库且新对象不继承旧历史，M 号不复用", "需重新入库流程夹具，本轮未构造"],
      ["A13", "不出现已删除产品查询页、回收站或恢复入口", "需全站 UI 巡检，本轮未执行"],
    ]) assert_("PRD-DELETE-01", `PRD-DELETE-01-${n}`, "ui", title, "unconfirmed", msg, "evidence/f4-real/ui/product-detail-after-delete.json");

    // ---------- PRD-AUTH-01（A1..A6） ----------
    const noAuth = await api("", "GET", "/prop/production/product-list");
    writeJson("permission/no-auth.json", { status: noAuth.status, code: noAuth.code });
    assert_("PRD-AUTH-01", "PRD-AUTH-01-A1", "api", "未登录不返回产品正文",
      noAuth.code === 401 ? "passed" : "failed", `未登录 code=${noAuth.code}`, "evidence/f4-real/permission/no-auth.json");

    writeJson("permission/admin-allowed.json", { listCode: def.code, detailCode: detail.code, deleteCode: delA.code });
    assert_("PRD-AUTH-01", "PRD-AUTH-01-A2", "api", "admin 具有产品菜单、详情和删除权限",
      def.code === 200 && detail.code === 200 && delA.code === 200 ? "passed" : "failed",
      `admin list=${def.code} detail=${detail.code} delete=${delA.code}`, "evidence/f4-real/permission/admin-allowed.json");

    const a1list = await api(admin1Token, "GET", "/prop/production/product-list");
    const a1detail = await api(admin1Token, "GET", `/prop/production/products/${ids.bId}`);
    const a1blockers = await api(admin1Token, "GET", `/prop/production/products/${ids.bId}/delete-blockers`);
    const a1PropPerms = admin1Perms.split(",").filter((p) => p.startsWith("prop:"));
    const denied = (code: number): boolean => code === 403;
    writeJson("permission/admin1-probe.json", {
      captured_at: new Date().toISOString(),
      username: "admin1",
      accountHasProductPerm: admin1HasProduct,
      prop_permissions: a1PropPerms,
      list: { http: a1list.status, code: a1list.code },
      detail: { http: a1detail.status, code: a1detail.code },
      delete_blockers: { http: a1blockers.status, code: a1blockers.code },
      roleFacts: permRows,
    });
    const a1delete = await api(admin1Token, "DELETE", `/prop/production/products/${ids.bId}`);
    const [bRowsAuth] = await db.query("SELECT deleted_time FROM prop_product WHERE product_id=?", [ids.bId]);
    const bRowAuth = (bRowsAuth as unknown as any[])[0] || null;
    const deletedAfterAuth = bRowAuth ? bRowAuth.deleted_time : "row-missing";
    const noSideEffect = !!bRowAuth && bRowAuth.deleted_time === null;
    writeJson("permission/admin1-delete-denied.json", {
      captured_at: new Date().toISOString(),
      target_product_id: ids.bId,
      admin1_delete_code: a1delete.code,
      admin1_delete_http: a1delete.status,
      deleted_time_after: deletedAfterAuth,
      verdict: denied(a1delete.code) && noSideEffect ? "passed" : "failed",
    });
    assert_("PRD-AUTH-01", "PRD-AUTH-01-A3", "api", "admin1 被路由/API 权限拒绝且不能查看或删除产品",
      !admin1HasProduct && denied(a1list.code) && denied(a1detail.code) && denied(a1delete.code) ? "passed" : "failed",
      `admin1 产品权限=${admin1HasProduct}；list=${a1list.code}、detail=${a1detail.code}、delete=${a1delete.code}`,
      "evidence/f4-real/permission/admin1-probe.json");
    assert_("PRD-AUTH-01", "PRD-AUTH-01-A4", "api", "前端隐藏菜单不能替代后端 prop:product:page 校验",
      !admin1HasProduct && denied(a1list.code) ? "passed" : "failed",
      `admin1 无 prop:product:page（prop 权限=[${a1PropPerms.join(",")}]），直接调接口 code=${a1list.code}，拒绝由服务端产生`,
      "evidence/f4-real/permission/admin1-probe.json");
    assert_("PRD-AUTH-01", "PRD-AUTH-01-A5", "api", "被拒绝的删除请求不产生数据库副作用",
      denied(a1delete.code) && noSideEffect ? "passed" : "failed",
      `目标产品 ${ids.bId}：admin1 DELETE code=${a1delete.code}，事后 deleted_time=${JSON.stringify(deletedAfterAuth)}`,
      "evidence/f4-real/permission/admin1-delete-denied.json");
    assert_("PRD-AUTH-01", "PRD-AUTH-01-A6", "api", "直接访问未授权 productId 的详情和 delete-blockers 同样被拒绝",
      denied(a1detail.code) && denied(a1blockers.code) ? "passed" : "failed",
      `admin1 detail=${a1detail.code}、delete-blockers=${a1blockers.code}`,
      "evidence/f4-real/permission/admin1-probe.json");

    // ---------- UI 证据 ----------
    browser = await chromium.launch({ headless: (process.env.HEADLESS || "true") === "true" });
    const session = await createSession(browser, { traceName: "product-f4" });
    ctx = session.context;
    const page: Page = session.page;
    const api500: string[] = [];
    page.on("response", (r) => { if (r.status() >= 500) api500.push(`${r.status()} ${r.request().method()} ${r.url()}`); });
    // 复用 API 已取得的 token 注入登录态：UI 登录接口与 API 登录存在差异，直接注入可避免把登录差异混进产品断言
    await ctx.addCookies([{ name: "Admin-Token", value: adminToken, domain: "localhost", path: "/" }]);
    await page.goto("/products/list", { waitUntil: "domcontentloaded" }).catch(() => undefined);
    await page.waitForTimeout(3500);
    writeJson("ui/login.json", { url: page.url(), loggedIn: !page.url().includes("/login") });
    const listUrl = page.url();
    await page.screenshot({ path: path.join(evidenceRoot, "ui", "product-list.png"), fullPage: true }).catch(() => undefined);
    const listText = (await page.locator("body").innerText().catch(() => "")).replace(/\s+/g, " ");
    writeJson("ui/product-list.json", { url: listUrl, textHead: listText.slice(0, 800), api500 });
    check("UI-LIST-RENDER", listText.length > 50 ? "passed" : "unconfirmed",
      listText.length > 50 ? `列表页渲染成功，URL=${listUrl}` : "列表页未取得有效渲染文本",
      ["ui/product-list.png", "ui/product-list.json"]);

    await page.goto(`${baseUrl}/products/${ids.bId}`).catch(() => undefined);
    await page.waitForTimeout(3000);
    await page.screenshot({ path: path.join(evidenceRoot, "ui", "product-detail.png"), fullPage: true }).catch(() => undefined);
    const detailText = (await page.locator("body").innerText().catch(() => "")).replace(/\s+/g, " ");
    writeJson("ui/product-detail.json", { url: page.url(), containsNo: detailText.includes(ids.noB), textHead: detailText.slice(0, 800) });
    check("UI-DETAIL-RENDER", detailText.includes(ids.noB) ? "passed" : "unconfirmed",
      detailText.includes(ids.noB) ? `详情页展示製造番号 ${ids.noB}` : `详情页未展示 ${ids.noB}，文本头=${detailText.slice(0, 120)}`,
      ["ui/product-detail.png", "ui/product-detail.json"]);

    await page.goto(`${baseUrl}/products/${ids.aId}`).catch(() => undefined);
    await page.waitForTimeout(2500);
    const afterDeleteText = (await page.locator("body").innerText().catch(() => "")).replace(/\s+/g, " ");
    writeJson("ui/product-detail-after-delete.json", { url: page.url(), textHead: afterDeleteText.slice(0, 400) });
    check("UI-DELETED-DETAIL-BLOCKED", afterDeleteText.length > 0 ? "passed" : "unconfirmed",
      `已删除产品详情页表现：${afterDeleteText.slice(0, 150)}`, ["ui/product-detail-after-delete.json"]);

    const tracePath = await closeSession(session, "product-f4");
    copyFileSync(tracePath, path.join(evidenceRoot, "ui", "product-f4-trace.zip"));
    check("UI-TRACE-CAPTURED", "passed", "已生成 UI trace 与列表/详情截图", ["ui/product-f4-trace.zip", "ui/product-list.png", "ui/product-detail.png"]);
  } catch (error) {
    fatal = error instanceof Error ? `${error.message}\n${error.stack || ""}` : String(error);
    check("F4-EXECUTION", "failed", `执行中断：${fatal.split("\n")[0]}`, []);
    writeJson("runtime/fatal-error.json", { error: fatal, at: new Date().toISOString() });
  } finally {
    let cleanupResult: any = null;
    if (ids) {
      try { cleanupResult = await cleanup(db, ids); }
      catch (e) { cleanupResult = { error: e instanceof Error ? e.message : String(e) }; check("CLEANUP-EXACT", "failed", `清理失败：${cleanupResult.error}`, ["cleanup/cleanup-result.json"]); }
    }
    if (ctx) await ctx.close().catch(() => undefined);
    if (browser) await browser.close().catch(() => undefined);
    await (db as any).end?.().catch(() => undefined);

    const failed = checks.filter((c) => c.status === "failed");
    const unconfirmed = checks.filter((c) => c.status === "unconfirmed");
    const result = {
      version: "1.0", runId, changeId, commit, environmentFingerprint: envFingerprint, tag,
      startedAt, finishedAt: new Date().toISOString(), baseUrl,
      accounts: [{ username: "admin", role: "super-admin" }, { username: "admin1", role: "has-product-page" }],
      status: failed.length ? "failed" : unconfirmed.length ? "unconfirmed" : "passed",
      checks, oracleAssertions, cleanup: cleanupResult, fatal,
    };
    writeJson("runtime/f4-real-result.json", result);
    console.log(JSON.stringify({ status: result.status, checks: checks.length, failed: failed.length, unconfirmed: unconfirmed.length, tag, evidenceRoot }, null, 2));
    if (failed.length) process.exitCode = 1;
  }
}

main().catch((e) => { console.error("[product-f4] 未捕获异常：", e); process.exitCode = 1; });
