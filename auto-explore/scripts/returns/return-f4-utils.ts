import "dotenv/config";
import mysql from "mysql2/promise";
import { randomBytes, randomUUID } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

export type ApiResult = {
  status: number;
  code: number;
  msg: string;
  data: any;
  raw: string;
};

export type Fixture = {
  label: string;
  manufacturingNo: string;
  productId: number;
  batchId: number;
  batchNo: string;
  receptionId: number;
  receptionNo: string;
  returnId: number;
  returnNo: string;
};

export function must(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

export const requestId = () => randomUUID();

export class ReturnF4Context {
  readonly caseId = process.env.QF_CASE_ID || "RET-MANUAL";
  readonly outDir = process.env.QF_EVIDENCE_DIR || path.resolve("reports", this.caseId);
  readonly runDir = process.env.QF_RUN_DIR || "";
  readonly baseUrl = (process.env.APP_BASE_URL || "http://localhost:8090").replace(/\/$/, "");
  readonly apiBase = `${this.baseUrl}${process.env.APP_API_PREFIX || "/dev-api"}`;
  readonly adminUser = process.env.APP_LOGIN_USER || "admin";
  readonly adminPassword = process.env.APP_LOGIN_PASSWORD || "";
  readonly restrictedUser = process.env.QF_USER_NO_PERMISSION || "admin1";
  readonly restrictedPassword = process.env.QF_PASSWORD_NO_PERMISSION || this.adminPassword;
  readonly calls: any[] = [];
  readonly fixtures: Fixture[] = [];
  readonly assertions: any[] = [];
  adminToken = "";
  restrictedToken = "";
  roDb: any = null;
  writeDb: any = null;

  async init() {
    must(this.adminPassword, "缺少 APP_LOGIN_PASSWORD");
    await mkdir(this.outDir, { recursive: true });
    this.roDb = await mysql.createConnection({
      host: process.env.QF_ORDER_DB_READONLY_HOST || process.env.DB_HOST,
      port: Number(process.env.QF_ORDER_DB_READONLY_PORT || process.env.DB_PORT || 3306),
      user: process.env.QF_ORDER_DB_READONLY_USER,
      password: process.env.QF_ORDER_DB_READONLY_PASSWORD,
      database: process.env.QF_ORDER_DB_READONLY_NAME || process.env.DB_NAME,
      charset: "utf8mb4",
    });
    this.writeDb = await mysql.createConnection({
      host: process.env.DB_HOST,
      port: Number(process.env.DB_PORT || 3306),
      user: process.env.DB_USER,
      password: process.env.DB_PASSWORD,
      database: process.env.DB_NAME,
      charset: "utf8mb4",
    });
    const [identity]: any = await this.roDb.query("SELECT CURRENT_USER() user, DATABASE() db");
    must(identity?.[0]?.db === (process.env.QF_ORDER_DB_READONLY_NAME || process.env.DB_NAME), "只读数据库连接目标不符");
    this.adminToken = await this.login(this.adminUser, this.adminPassword);
  }

  async login(username: string, password: string) {
    const response = await fetch(`${this.apiBase}/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    const body: any = await response.json();
    must(body.code === 200 && body.token, `${username} 登录失败：HTTP ${response.status} code=${body.code}`);
    return String(body.token);
  }

  async api(method: string, endpoint: string, payload?: unknown, token?: string): Promise<ApiResult> {
    const auth = token ?? this.adminToken;
    const response = await fetch(`${this.apiBase}${endpoint}`, {
      method,
      headers: {
        "Content-Type": "application/json",
        ...(auth ? { Authorization: `Bearer ${auth}` } : {}),
      },
      body: payload === undefined ? undefined : JSON.stringify(payload),
    });
    const raw = await response.text();
    let body: any = {};
    try {
      body = raw ? JSON.parse(raw) : {};
    } catch {
      body = { raw: raw.slice(0, 500) };
    }
    const result = {
      status: response.status,
      code: Number(body.code ?? -1),
      msg: String(body.msg ?? ""),
      data: body.data ?? (Array.isArray(body.rows) && typeof body.total === "number" ? body : null),
      raw,
    };
    this.calls.push({
      method,
      endpoint,
      requestId: (payload as any)?.requestId ?? null,
      httpStatus: response.status,
      code: result.code,
      outcome: result.data?.outcome ?? null,
      msg: result.msg,
      at: new Date().toISOString(),
    });
    return result;
  }

  value(result: ApiResult, label: string) {
    must(result.code === 200, `${label} 失败：HTTP ${result.status} code=${result.code} ${result.msg}`);
    return result.data;
  }

  async ro<T = any>(sql: string, params: unknown[] = []): Promise<T[]> {
    must(this.roDb, "只读数据库尚未连接");
    const [rows] = await this.roDb.query(sql, params);
    return rows as T[];
  }

  async seedProduct(label: string) {
    const token = randomBytes(3).toString("hex").toUpperCase();
    const manufacturingNo = `AUTO-F4-${token}-${label}`;
    const partNo = `AUTO-F4-P-${token}-${label}`;
    const mNo = `M${randomBytes(3).toString("hex").toUpperCase()}`;
    const [product]: any = await this.writeDb.execute(
      "INSERT INTO prop_product (manufacturing_no,active_manufacturing_no,m_no,initial_production_inspection_passed,create_by,create_time) VALUES (?,?,?,0,'admin',NOW())",
      [manufacturingNo, manufacturingNo, mNo],
    );
    const productId = Number(product.insertId);
    const [part]: any = await this.writeDb.execute(
      "INSERT INTO prop_part_item (part_no,active_part_no,part_type,source_type,number_scope,current_profile_id,current_profile_version_id,create_by,create_time) VALUES (?,?,'jacket','assembly','jacket',1,1,'admin',NOW())",
      [partNo, partNo],
    );
    const partId = Number(part.insertId);
    await this.writeDb.execute(
      "INSERT INTO prop_product_binding (product_id,part_id,slot_type,active_slot_key,active_part_key,started_by,started_time) VALUES (?,?,'body',?,?,'admin',NOW())",
      [productId, partId, `body:${productId}`, partId],
    );
    return { productId, manufacturingNo };
  }

  async createFixture(label: string, options: { createReturn?: boolean; carrier?: string; shipDate?: string } = {}) {
    const product = await this.seedProduct(label);
    const madeBatch = this.value(
      await this.api("POST", "/prop/reception/batches", { requestId: requestId() }),
      `创建受付批次-${label}`,
    );
    const batchId = Number(madeBatch.id);
    const packages = await this.ro(
      "SELECT package_id FROM prop_reception_package WHERE batch_id=? AND package_no=1",
      [batchId],
    );
    must(packages.length === 1, `批次 ${batchId} 首个包装不存在`);
    const first = this.value(
      await this.api("POST", `/prop/reception/batches/${batchId}/first-reception`, {
        requestId: requestId(),
        packageId: packages[0].package_id,
        manufacturingNo: product.manufacturingNo,
        companyName: `AUTO-RET 公司-${label}`,
        recipientName: `AUTO-RET 支店-${label}`,
        postalText: "1000001",
        address: `AUTO-RET 地址-${label}`,
      }),
      `创建首台受付-${label}`,
    );
    const receptionId = Number(first.id);
    this.value(
      await this.api("PUT", `/prop/reception/receptions/${receptionId}/fields/plan`, { value: "return" }),
      `设置返送计划-${label}`,
    );
    const batchRows = await this.ro("SELECT batch_no FROM prop_reception_batch WHERE batch_id=?", [batchId]);
    const receptionRows = await this.ro(
      "SELECT CONCAT(b.batch_no, '-', LPAD(r.small_seq, 4, '0')) reception_no FROM prop_reception r JOIN prop_reception_batch b ON b.batch_id=r.batch_id WHERE r.reception_id=?",
      [receptionId],
    );
    const fixture: Fixture = {
      label,
      manufacturingNo: product.manufacturingNo,
      productId: product.productId,
      batchId,
      batchNo: String(batchRows[0]?.batch_no || ""),
      receptionId,
      receptionNo: String(receptionRows[0]?.reception_no || ""),
      returnId: 0,
      returnNo: "",
    };
    if (options.createReturn !== false) {
      const created = this.value(
        await this.api("POST", `/prop/return/batches/${batchId}/preparations`, {
          requestId: requestId(),
          receptionIds: [receptionId],
          carrier: options.carrier || "yamato",
          shipDate: options.shipDate || new Date().toISOString().slice(0, 10),
          boxCount: 1,
          trackingNumbers: [],
        }),
        `创建返送-${label}`,
      );
      fixture.returnId = Number(created.returnId);
      const returns = await this.ro("SELECT return_no FROM prop_return WHERE return_id=?", [fixture.returnId]);
      fixture.returnNo = String(returns[0]?.return_no || "");
    }
    this.fixtures.push(fixture);
    return fixture;
  }

  add(assertion: Record<string, any>) {
    this.assertions.push(assertion);
  }

  async write(name: string, value: unknown) {
    const target = path.join(this.outDir, name);
    await mkdir(path.dirname(target), { recursive: true });
    await writeFile(target, JSON.stringify(value, null, 2), "utf8");
    return `evidence/f4/${this.caseId}/${name.replace(/\\/g, "/")}`;
  }

  async finish(status: "passed" | "failed" | "partial" | "blocked_or_failed", extra: Record<string, any> = {}) {
    const payload = {
      version: "1.0",
      caseId: this.caseId,
      runAt: new Date().toISOString(),
      status,
      commit: process.env.QF_COMMIT || "",
      runDir: this.runDir,
      account: this.adminUser,
      fixtures: this.fixtures,
      checks: extra,
      assertions: this.assertions,
      calls: this.calls,
    };
    await this.write("runtime-result.json", payload);
    await this.write("assertions.json", { assertions: this.assertions });
    await this.write("api-call-log.json", this.calls);
    if (this.roDb) await this.roDb.end();
    if (this.writeDb) await this.writeDb.end();
    console.log(JSON.stringify({ status, caseId: this.caseId, assertions: this.assertions.length, evidence: this.outDir }, null, 2));
    process.exitCode = status === "passed" ? 0 : 1;
  }
}