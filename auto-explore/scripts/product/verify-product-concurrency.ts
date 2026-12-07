/**
 * 产品删除 L5 并发取证（PRD-L5-001）。
 *
 * 覆盖：
 * - 删除与部件绑定并发执行时的最终一致性：不允许出现「产品已删除且仍有有效部件绑定」的部分写入
 * - 删除与绑定只允许一方成功；另一方必须被产品锁或阻断规则拒绝
 * - 已删除产品重复删除返回失败且不改变数据（幂等）
 *
 * 夹具统一 QFCC_ 前缀，逐轮按主键清理；结论只由接口返回与数据库最终状态决定。
 */
import "dotenv/config";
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
const password = process.env.APP_LOGIN_PASSWORD || "admin123";
const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..+$/, "").slice(0, 15);
const tag = `QFCC_${stamp}_${randomBytes(2).toString("hex").toUpperCase()}`;
const startedAt = new Date().toISOString();
const ROUNDS = 5;

const checks: any[] = [];
for (const dir of ["l5", "seed", "cleanup"]) mkdirSync(path.join(evidenceRoot, dir), { recursive: true });

function writeJson(rel: string, value: unknown): string {
  const target = path.join(evidenceRoot, rel);
  mkdirSync(path.dirname(target), { recursive: true });
  writeFileSync(target, JSON.stringify(value, (_k, v) => (typeof v === "bigint" ? Number(v) : v), 2), "utf8");
  return target;
}

function record(id: string, status: string, message: string, evidence: string[] = []): void {
  checks.push({ id, status, message, evidence, at: new Date().toISOString() });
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
  return { status: r.status, code: Number(parsed.code ?? -1), msg: String(parsed.msg ?? ""), data: parsed.data ?? null };
}

type Round = {
  round: number;
  productId: number;
  jacketId: number;
  airbagId: number;
  deleteCode: number;
  bindCode: number;
  deleteMsg: string;
  bindMsg: string;
  deleted: boolean;
  activeSlots: string[];
  secondDeleteCode: number | null;
  secondDeleteUnchanged: boolean | null;
  invariant: boolean;
  note: string;
};

async function seedRound(db: Db, n: number) {
  const prefix = `QF${stamp.slice(-3)}C${n}${randomBytes(1).toString("hex").toUpperCase()}`;
  const no = `${prefix}P01`;
  const jacketNo = `${prefix}J01`;
  const airbagNo = `${prefix}G01`;
  const mkM = () => "M" + randomBytes(3).toString("hex").toUpperCase();
  const p: any = await db.execute(
    "INSERT INTO prop_product (manufacturing_no, active_manufacturing_no, m_no, initial_production_inspection_passed, create_by, create_time) VALUES (?,?,?,0,'admin',NOW())",
    [no, no, mkM()],
  );
  const productId = Number(p[0].insertId);
  const insPart = async (partNo: string, type: string) => {
    const r: any = await db.execute(
      "INSERT INTO prop_part_item (part_no, active_part_no, part_type, source_type, number_scope, current_profile_id, current_profile_version_id, create_by, create_time) VALUES (?,?,?,'assembly',?,?,?,'admin',NOW())",
      [partNo, partNo, type, type, type === "airbag" ? 3 : 1, type === "airbag" ? 3 : 1],
    );
    return Number(r[0].insertId);
  };
  const jacketId = await insPart(jacketNo, "jacket");
  const airbagId = await insPart(airbagNo, "airbag");
  await db.execute(
    "INSERT INTO prop_product_binding (product_id, part_id, slot_type, active_slot_key, active_part_key, started_by, started_time) VALUES (?,?,'body',?,?,'admin',NOW())",
    [productId, jacketId, `body:${productId}`, jacketId],
  );
  return { productId, jacketId, airbagId, no, airbagNo };
}

async function state(db: Db, productId: number) {
  const [p] = (await db.query("SELECT deleted_time FROM prop_product WHERE product_id=?", [productId])) as unknown as [any[], unknown];
  const [b] = (await db.query(
    "SELECT slot_type FROM prop_product_binding WHERE product_id=? AND ended_time IS NULL ORDER BY slot_type",
    [productId],
  )) as unknown as [any[], unknown];
  return { deleted: (p[0] || {}).deleted_time !== null && (p[0] || {}).deleted_time !== undefined, activeSlots: (b as any[]).map((x) => String(x.slot_type)) };
}

async function cleanup(db: Db, rows: { productId: number; jacketId: number; airbagId: number }[]) {
  if (!rows.length) return;
  const productIds = rows.map((r) => r.productId);
  const partIds = rows.flatMap((r) => [r.jacketId, r.airbagId]);
  const marks = productIds.map(() => "?").join(",");
  const pmarks = partIds.map(() => "?").join(",");
  const steps: any[] = [];
  for (const [label, sql, params] of [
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
            (SELECT COUNT(*) FROM prop_product_binding WHERE product_id IN (${marks})) b`,
    [...productIds, ...partIds, ...productIds],
  )) as unknown as [any[], unknown];
  const residual = left[0] || {};
  const clean = ["p", "i", "b"].every((k) => Number(residual[k]) === 0);
  writeJson("cleanup/l5-cleanup.json", { steps, residual, clean, at: new Date().toISOString() });
  record("L5-CLEANUP", clean ? "passed" : "failed", clean ? "并发夹具已按主键清理，无残留" : `清理后仍有残留：${JSON.stringify(residual)}`, ["cleanup/l5-cleanup.json"]);
}

async function main(): Promise<void> {
  const db = (await mysql.createConnection({
    host: process.env.DB_HOST,
    port: Number(process.env.DB_PORT || 3306),
    user: process.env.DB_USER,
    password: process.env.DB_PASSWORD,
    database: process.env.DB_NAME,
  })) as unknown as Db;

  const seeded: { productId: number; jacketId: number; airbagId: number }[] = [];
  const rounds: Round[] = [];
  try {
    const token = await login(process.env.APP_LOGIN_USER || "admin");

    for (let n = 1; n <= ROUNDS; n++) {
      const fx = await seedRound(db, n);
      seeded.push(fx);
      // 同一时刻发起删除与绑定；两者都要求产品行锁，谁先提交由数据库裁决。
      const [del, bind] = await Promise.all([
        api(token, "DELETE", `/prop/production/products/${fx.productId}`),
        api(token, "PUT", "/prop/production/assembly", { productId: fx.productId, slotType: "airbag", partNo: fx.airbagNo, profileId: 3 }),
      ]);
      const after = await state(db, fx.productId);
      let secondDeleteCode: number | null = null;
      let secondDeleteUnchanged: boolean | null = null;
      if (after.deleted) {
        const [beforeEvent] = (await db.query("SELECT COUNT(*) c FROM prop_production_event WHERE product_id=?", [fx.productId])) as unknown as [any[], unknown];
        const again = await api(token, "DELETE", `/prop/production/products/${fx.productId}`);
        const [afterEvent] = (await db.query("SELECT COUNT(*) c FROM prop_production_event WHERE product_id=?", [fx.productId])) as unknown as [any[], unknown];
        secondDeleteCode = again.code;
        secondDeleteUnchanged = again.code !== 200 && Number((beforeEvent[0] || {}).c) === Number((afterEvent[0] || {}).c);
      }
      const onlyOneSucceeded = (del.code === 200) !== (bind.code === 200);
      const noPartial = !(after.deleted && after.activeSlots.length > 0);
      const consistent = after.deleted
        ? after.activeSlots.length === 0 && bind.code !== 200
        : after.activeSlots.includes("airbag") && del.code !== 200;
      const invariant = onlyOneSucceeded && noPartial && consistent && (secondDeleteUnchanged === null || secondDeleteUnchanged === true);
      rounds.push({
        round: n,
        productId: fx.productId,
        jacketId: fx.jacketId,
        airbagId: fx.airbagId,
        deleteCode: del.code,
        bindCode: bind.code,
        deleteMsg: del.msg,
        bindMsg: bind.msg,
        deleted: after.deleted,
        activeSlots: after.activeSlots,
        secondDeleteCode,
        secondDeleteUnchanged,
        invariant,
        note: after.deleted ? "删除先提交：绑定被拒，无有效绑定残留" : "绑定先提交：删除被部件阻断，产品仍有效",
      });
      console.log(
        `[round ${n}] delete=${del.code} bind=${bind.code} deleted=${after.deleted} slots=${JSON.stringify(after.activeSlots)} second=${secondDeleteCode} invariant=${invariant}`,
      );
    }

    const bad = rounds.filter((r) => !r.invariant);
    writeJson("l5/l5-result.json", {
      version: "1.0",
      tag,
      startedAt,
      finishedAt: new Date().toISOString(),
      rounds,
      summary: { rounds: rounds.length, invariantHeld: rounds.length - bad.length, violated: bad.length },
      status: bad.length ? "failed" : "passed",
      note: "删除与绑定同刻发起；不允许双方同时成功，也不允许已删除产品保留有效绑定。",
    });
    writeJson("l5/l5-db-state.json", {
      version: "1.0",
      tag,
      captured_at: new Date().toISOString(),
      rounds: rounds.map((r) => ({
        round: r.round,
        product_id: r.productId,
        deleted: r.deleted,
        active_slot_types: r.activeSlots,
        second_delete_code: r.secondDeleteCode,
        second_delete_unchanged: r.secondDeleteUnchanged,
      })),
      note: "每轮并发结束后的数据库最终状态（产品软删标记与有效绑定槽位）。",
    });
    record(
      "L5-CONCURRENCY-INVARIANT",
      bad.length ? "failed" : "passed",
      bad.length
        ? `${bad.length}/${rounds.length} 轮出现双成功或部分写入：${bad.map((r) => `#${r.round}(delete=${r.deleteCode},bind=${r.bindCode},deleted=${r.deleted},slots=${r.activeSlots.join("+")})`).join("；")}`
        : `${rounds.length} 轮并发均满足「删除/绑定仅一方成功且无部分写入」；删除先提交时绑定被拒，绑定先提交时删除被阻断`,
      ["l5/l5-result.json"],
    );
    const idem = rounds.filter((r) => r.deleted && r.secondDeleteUnchanged === false);
    record(
      "L5-REPEAT-DELETE-IDEMPOTENT",
      idem.length ? "failed" : "passed",
      idem.length ? `重复删除改变了数据：${idem.map((r) => `#${r.round}`).join("、")}` : "对已删除产品重复删除均返回失败且未新增事件/数据",
      ["l5/l5-result.json"],
    );
  } catch (error) {
    const message = error instanceof Error ? `${error.message}\n${error.stack || ""}` : String(error);
    record("L5-EXECUTION", "failed", `执行中断：${message.split("\n")[0]}`);
    writeJson("l5/l5-fatal.json", { error: message, at: new Date().toISOString() });
    process.exitCode = 1;
  } finally {
    try {
      await cleanup(db, seeded);
    } catch (e) {
      record("L5-CLEANUP", "failed", `清理失败：${e instanceof Error ? e.message : String(e)}`);
    }
    await (db as any).end?.().catch(() => undefined);

    const bad = rounds.filter((r) => !r.invariant);
    writeJson("l5/l5-checks.json", {
      tag,
      startedAt,
      finishedAt: new Date().toISOString(),
      checks,
      status: checks.some((c) => c.status === "failed") ? "failed" : "passed",
      summary: { rounds: rounds.length, violated: bad.length },
    });
    console.log(JSON.stringify({ rounds: rounds.length, violated: bad.length, evidenceRoot }, null, 2));
  }
}

main().catch((e) => {
  console.error("[product-concurrency] 未捕获异常：", e);
  process.exitCode = 1;
});
