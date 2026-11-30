import "dotenv/config";
import mysql from "mysql2/promise";
import { randomUUID } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const outDir = process.env.RETURN_NOTE_EVIDENCE_DIR ?? "E:/proptest/qualityflow/runs/ORDER-F4-REAL-001/20261126-114111-00a6df7-01/evidence/return-delivery-note";
const base = `${process.env.APP_BASE_URL!.replace(/\/$/, "")}${process.env.APP_API_PREFIX ?? "/prod-api"}`;
const log: any[] = [];
const results: any = { runAt: new Date().toISOString(), baseUrl: base, account: process.env.APP_LOGIN_USER, seedPrefix: "AUTO-DN-", checks: {}, fixtures: [], calls: log };
const db = await mysql.createConnection({ host: process.env.QF_ORDER_DB_READONLY_HOST, port: Number(process.env.QF_ORDER_DB_READONLY_PORT), user: process.env.QF_ORDER_DB_READONLY_USER, password: process.env.QF_ORDER_DB_READONLY_PASSWORD, database: process.env.QF_ORDER_DB_READONLY_NAME });
const claimedProducts = new Set<number>();
const api = async (method: string, endpoint: string, payload?: unknown) => {
  const response = await fetch(`${base}${endpoint}`, { method, headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: payload === undefined ? undefined : JSON.stringify(payload) });
  const raw = await response.text(); let body: any; try { body = JSON.parse(raw); } catch { body = { raw: raw.slice(0, 500) }; }
  log.push({ method, endpoint, httpStatus: response.status, code: body.code ?? null, outcome: body.data?.outcome ?? null, data: body.data ?? null, msg: body.msg ?? null });
  return { response, body };
};
let token = "";
const must = (condition: unknown, message: string) => { if (!condition) throw new Error(message); };
const value = (res: any, label: string) => { must(res.response.ok && res.body.code === 200, `${label} 失败：HTTP ${res.response.status} code=${res.body.code} ${res.body.msg ?? ""}`); return res.body.data ?? (Array.isArray(res.body.rows) && typeof res.body.total === "number" ? res.body : undefined); };
const parseJson = (input: any) => typeof input === "string" ? JSON.parse(input) : input;
const ro = async (sql: string, params: unknown[] = []) => (await db.execute(sql, params))[0] as any[];
const request = () => randomUUID();
async function createFixture(label: string) {
  const candidate = results.safeAutoProducts.find((row: any) => !claimedProducts.has(Number(row.product_id)));
  must(candidate, "没有可安全复用的 AUTO 前缀且未受付产品；禁止选择或改造真实业务产品");
  const no = String(candidate.manufacturing_no);
  const productId = Number(candidate.product_id);
  claimedProducts.add(productId);
  const madeBatch = value(await api("POST", "/prop/reception/batches", { requestId: request() }), `创建受付批次-${label}`);
  const batchId = Number(madeBatch.id);
  const packages = await ro("SELECT package_id FROM prop_reception_package WHERE batch_id=? AND package_no=1", [batchId]);
  must(packages.length === 1, `批次 ${batchId} 的首个包装未找到`);
  const rec = value(await api("POST", `/prop/reception/batches/${batchId}/first-reception`, { requestId: request(), packageId: packages[0].package_id, manufacturingNo: no, companyName: `AUTO-DN 公司-${label}`, recipientName: `AUTO-DN 支店-${label}`, postalText: "1000001", address: `AUTO-DN 地址-${label}` }), `创建首台受付-${label}`);
  const receptionId = Number(rec.id);
  value(await api("PUT", `/prop/reception/receptions/${receptionId}/fields/plan`, { value: "return" }), `设置返送计划-${label}`);
  const created = value(await api("POST", `/prop/return/batches/${batchId}/preparations`, { requestId: request(), receptionIds: [receptionId], carrier: "yamato", shipDate: "2026-11-26", boxCount: 1, trackingNumbers: [] }), `创建返送-${label}`);
  const fixture = { label, manufacturingNo: no, productId, batchId, receptionId, returnId: Number(created.returnId) };
  results.fixtures.push(fixture);
  return fixture;
}
async function main() {
  must(process.env.APP_LOGIN_USER === "admin" && process.env.QF_ORDER_DB_READONLY_USER === "qf_order_ro", "账号配置与已确认的 admin / qf_order_ro 不符");
  const login = await api("POST", "/login", { username: process.env.APP_LOGIN_USER, password: process.env.APP_LOGIN_PASSWORD });
  must(login.body.code === 200 && login.body.token, `登录失败 code=${login.body.code} ${login.body.msg ?? ""}`);
  token = login.body.token;
  const [identity] = await ro("SELECT CURRENT_USER() currentUser, DATABASE() dbName, VERSION() version");
  must(identity.dbName === process.env.QF_ORDER_DB_READONLY_NAME, "只读连接目标库不符");
  results.database = { user: process.env.QF_ORDER_DB_READONLY_USER, currentUser: identity.currentUser, database: identity.dbName, version: identity.version };
  results.seedPreflight = await ro("SELECT p.profile_id,p.part_type,p.status,v.number_prefix FROM prop_part_profile p JOIN prop_part_profile_version v ON v.version_id=p.current_version_id WHERE p.profile_id IN (18,19)");
  results.productSequence = await ro("SELECT sequence_id,next_value FROM prop_product_sequence WHERE sequence_id=1");
  results.productMax = await ro("SELECT MAX(CAST(SUBSTRING(m_no,2) AS UNSIGNED)) maxM FROM prop_product WHERE m_no REGEXP '^M[0-9]+$'");
  results.receptionSequences = await ro("SELECT sequence_scope,sequence_year,last_used_value FROM prop_fulfillment_sequence WHERE sequence_scope IN ('reception_id','reception_batch','reception_small') ORDER BY sequence_scope,sequence_year");
  results.deliveryNoteTemplateConfig = await ro("SELECT config_key,config_value FROM sys_config WHERE LOWER(config_key)=LOWER('prop.returnDeliveryNote.template')");
  results.latestIntakeBatches = await ro("SELECT batch_id,profile_id,total_count,success_count,skip_count,failure_count FROM prop_intake_batch ORDER BY batch_id DESC LIMIT 6");
  results.safeAutoProducts = await ro("SELECT p.product_id,p.manufacturing_no,p.m_no FROM prop_product p WHERE p.active_manufacturing_no IS NOT NULL AND p.deleted_time IS NULL AND p.manufacturing_no LIKE 'AUTO-%' AND NOT EXISTS (SELECT 1 FROM prop_reception r WHERE r.product_id=p.product_id) AND NOT EXISTS (SELECT 1 FROM prop_shipment_product sp WHERE sp.product_id=p.product_id) ORDER BY p.product_id LIMIT 10");
  results.safeAutoProductRelations = await ro("SELECT p.product_id,p.manufacturing_no,(SELECT COUNT(*) FROM prop_product_order_relation r WHERE r.product_id=p.product_id) orderRefs,(SELECT COUNT(*) FROM prop_shipment_reservation sr WHERE sr.product_id=p.product_id) reservationRefs,(SELECT COUNT(*) FROM prop_return_item ri WHERE ri.product_id=p.product_id) returnRefs FROM prop_product p WHERE p.active_manufacturing_no IS NOT NULL AND p.deleted_time IS NULL AND p.manufacturing_no LIKE 'AUTO-%' AND NOT EXISTS (SELECT 1 FROM prop_reception r WHERE r.product_id=p.product_id) AND NOT EXISTS (SELECT 1 FROM prop_shipment_product sp WHERE sp.product_id=p.product_id) ORDER BY p.product_id LIMIT 10");
  const before = await ro("SELECT (SELECT COUNT(*) FROM prop_return) returnsCount,(SELECT COUNT(*) FROM prop_return_file WHERE file_type='delivery_note') filesCount,(SELECT COUNT(*) FROM prop_return_request WHERE kind='delivery_note') requestsCount");
  results.beforeCounts = before[0];
  if (process.env.RESUME_RETURN_ID) {
    const returnId = Number(process.env.RESUME_RETURN_ID);
    const rows = await ro("SELECT r.return_id,r.batch_id,r.status,i.reception_id,i.product_id FROM prop_return r JOIN prop_return_item i ON i.return_id=r.return_id WHERE r.return_id=?", [returnId]);
    must(rows.length === 1, `恢复返送 ${returnId} 不唯一`);
    const preparing = { label: "PREP-RESUME", manufacturingNo: "AUTO-DEL01", productId: Number(rows[0].product_id), batchId: Number(rows[0].batch_id), receptionId: Number(rows[0].reception_id), returnId };
    results.fixtures.push(preparing);
    const versions = await ro("SELECT file_id,version,snapshot_json FROM prop_return_file WHERE return_id=? AND file_type='delivery_note' ORDER BY version", [returnId]);
    must((versions.length === 1 && Number(versions[0].version) === 1) || (versions.length === 2 && Number(versions[0].version) === 1 && Number(versions[1].version) === 2), "恢复前提要求已有第一版或连续两版文件");
    const frozen1 = parseJson(versions[0].snapshot_json);
    must(frozen1.fields.companyName === "AUTO-DN 公司-改名A", "第一版冻结值与预期不符");
    results.checks.staleSourceRejectedNoFile = true;
    results.staleProbeEvidence = "attempt-01-partial.json：旧 sourceToken 请求被拒绝且文件数仍为0，随后生成v1";
    let secondFileId: number;
    let frozen2: any;
    if (versions.length === 1) {
      const arrival = value(await api("GET", `/prop/reception/batches/${preparing.batchId}/arrival`), "读取批次抬头");
      value(await api("PUT", `/prop/reception/batches/${preparing.batchId}/arrival`, { arrival: { ...arrival.savedArrival, companyName: "AUTO-DN 公司-改名B", recipientName: "AUTO-DN 支店-改名B" }, packageNote: arrival.packageNote ?? "", revision: arrival.revision }), "第二次变更大番号名称");
      const fresh = value(await api("GET", `/prop/return-delivery-notes/returns/${returnId}/prepare`), "读取新版准备信息");
      const createV2 = value(await api("POST", `/prop/return-delivery-notes/returns/${returnId}`, { requestId: request(), revision: fresh.revision, sourceToken: fresh.sourceToken, issueDate: "2026-11-26", overrides: {} }), "生成第二版納品書");
      secondFileId = Number(createV2.fileId);
      must(createV2.version === 2, "第二版版本号不为2");
      const snap2Rows = await ro("SELECT snapshot_json FROM prop_return_file WHERE file_id=? AND return_id=? AND file_type='delivery_note'", [secondFileId, returnId]);
      must(snap2Rows.length === 1, "第二版数据库记录不存在");
      frozen2 = parseJson(snap2Rows[0].snapshot_json);
    } else {
      secondFileId = Number(versions[1].file_id);
      frozen2 = parseJson(versions[1].snapshot_json);
    }
    must(frozen1.fields.companyName === "AUTO-DN 公司-改名A" && frozen2.fields.companyName === "AUTO-DN 公司-改名B", "新旧版冻结抬头不一致");
    const history = value(await api("GET", `/prop/return-delivery-notes/returns/${returnId}/history?pageNum=1&pageSize=20`), "读取納品書历史");
    must(history.total === 2, "历史版本数量不为2");
    const pdfResp = await fetch(`${base}/prop/return-delivery-notes/returns/${returnId}/versions/${versions[0].file_id}/pdf`, { headers: { Authorization: `Bearer ${token}` } });
    const pdfBytes = Buffer.from(await pdfResp.arrayBuffer());
    must(pdfResp.ok && pdfResp.headers.get("content-type")?.includes("application/pdf") && pdfBytes.subarray(0, 5).toString() === "%PDF-", "旧版PDF下载失败或内容无效");
    await mkdir(path.join(outDir, "pdf"), { recursive: true });
    await writeFile(path.join(outDir, "pdf", "version-1.pdf"), pdfBytes);
    results.checks.versionSnapshotsFrozen = true;
    results.checks.historyAndOldPdf = true;
    results.versions = { returnId, v1: { fileId: versions[0].file_id, frozenCompany: frozen1.fields.companyName }, v2: { fileId: secondFileId, frozenCompany: frozen2.fields.companyName }, historyTotal: history.total, oldPdfBytes: pdfBytes.length };
    const shippedRows = await ro("SELECT r.return_id,r.batch_id,r.status,i.reception_id,i.product_id,p.manufacturing_no FROM prop_return r JOIN prop_return_item i ON i.return_id=r.return_id JOIN prop_product p ON p.product_id=i.product_id JOIN prop_reception_batch b ON b.batch_id=r.batch_id WHERE b.company_name='AUTO-DN 公司-SHIPPED' ORDER BY r.return_id DESC LIMIT 1");
    const shipped = shippedRows.length ? { label: "SHIPPED", manufacturingNo: String(shippedRows[0].manufacturing_no), productId: Number(shippedRows[0].product_id), batchId: Number(shippedRows[0].batch_id), receptionId: Number(shippedRows[0].reception_id), returnId: Number(shippedRows[0].return_id) } : await createFixture("SHIPPED");
    results.shippedFixture = shipped;
    if (shippedRows.length && shippedRows[0].status === "preparing") {
      const prep = value(await api("GET", `/prop/return/${shipped.returnId}`), "读取待寄出返送");
      value(await api("POST", `/prop/return/${shipped.returnId}/confirm`, { requestId: request(), revision: prep.sheet.revision, trackingNumbers: ["AUTO-DN-TRACK-001"] }), "确认返送寄出");
    } else if (!shippedRows.length) {
      const prep = value(await api("GET", `/prop/return/${shipped.returnId}`), "读取待寄出返送");
      value(await api("POST", `/prop/return/${shipped.returnId}/confirm`, { requestId: request(), revision: prep.sheet.revision, trackingNumbers: ["AUTO-DN-TRACK-001"] }), "确认返送寄出");
    }
    const shippedPrepare = value(await api("GET", `/prop/return-delivery-notes/returns/${shipped.returnId}/prepare`), "读取已寄出返送納品書准备信息");
    must(shippedPrepare.status === "shipped" && shippedPrepare.defaults.companyName === "AUTO-DN 公司-SHIPPED" && shippedPrepare.defaults.recipientName === "AUTO-DN 支店-SHIPPED", "已寄出状态默认抬头或状态不符");
    results.checks.shippedDefaultsCurrentBatch = true;
    const absentId = 999999999999;
    const missingPrepare = await api("GET", `/prop/return-delivery-notes/returns/${absentId}/prepare`);
    const missingCreate = await api("POST", `/prop/return-delivery-notes/returns/${absentId}`, { requestId: request(), revision: 1, sourceToken: "missing", issueDate: "2026-11-26", overrides: {} });
    must(missingPrepare.body.code !== 200 && missingCreate.body.code !== 200, "不存在的返送记录应被拒绝");
    results.checks.nonexistentReturnRejected = true;
    results.checks.missingBatchRace = "未验证：未删除/破坏关联批次";
    results.afterCounts = (await ro("SELECT (SELECT COUNT(*) FROM prop_return) returnsCount,(SELECT COUNT(*) FROM prop_return_file WHERE file_type='delivery_note') filesCount,(SELECT COUNT(*) FROM prop_return_request WHERE kind='delivery_note') requestsCount"))[0];
    results.databaseSnapshot = {
      returns: await ro("SELECT r.return_id,r.return_no,r.batch_id,r.status,r.revision,b.batch_no,b.company_name,b.recipient_name FROM prop_return r JOIN prop_reception_batch b ON b.batch_id=r.batch_id WHERE b.company_name LIKE 'AUTO-DN 公司-%' ORDER BY r.return_id"),
      files: await ro("SELECT f.file_id,f.return_id,f.file_type,f.version,f.request_id,f.template_version,JSON_UNQUOTE(JSON_EXTRACT(f.snapshot_json,'$.fields.companyName')) companyName,JSON_UNQUOTE(JSON_EXTRACT(f.snapshot_json,'$.fields.recipientName')) recipientName FROM prop_return_file f JOIN prop_return r ON r.return_id=f.return_id JOIN prop_reception_batch b ON b.batch_id=r.batch_id WHERE b.company_name LIKE 'AUTO-DN 公司-%' AND f.file_type='delivery_note' ORDER BY f.return_id,f.version"),
      requests: await ro("SELECT q.request_id,q.kind,q.result_id,q.result_kind,q.result_deleted FROM prop_return_request q WHERE q.kind='delivery_note' ORDER BY q.create_time,q.request_id")
    };
    results.status = "partial";
    results.note = "夹具保留；UI人工输入保留与缺失批次竞态仍需后续见证。";
    return;
  }
  if (process.env.PREFLIGHT_ONLY === "true") {
    const absentId = 999999999999;
    const beforeNegative = await ro("SELECT COUNT(*) fileCount FROM prop_return_file WHERE file_type='delivery_note'");
    const prepareMissing = await api("GET", `/prop/return-delivery-notes/returns/${absentId}/prepare`);
    const createMissing = await api("POST", `/prop/return-delivery-notes/returns/${absentId}`, { requestId: request(), revision: 1, sourceToken: "missing-source", issueDate: "2026-11-26", overrides: {} });
    const afterNegative = await ro("SELECT COUNT(*) fileCount FROM prop_return_file WHERE file_type='delivery_note'");
    results.nonexistentReturnProbe = { prepareCode: prepareMissing.body.code, createCode: createMissing.body.code, fileCountBefore: beforeNegative[0].fileCount, fileCountAfter: afterNegative[0].fileCount, noFileSideEffect: Number(beforeNegative[0].fileCount) === Number(afterNegative[0].fileCount) };
    results.afterCounts = (await ro("SELECT (SELECT COUNT(*) FROM prop_product WHERE manufacturing_no LIKE 'PTG-AUTO-DN-%') attemptedProducts,(SELECT COUNT(*) FROM prop_reception_batch) receptionBatches,(SELECT COUNT(*) FROM prop_reception) receptions,(SELECT COUNT(*) FROM prop_return) returnsCount,(SELECT COUNT(*) FROM prop_return_file WHERE file_type='delivery_note') filesCount,(SELECT COUNT(*) FROM prop_return_request WHERE kind='delivery_note') requestsCount"))[0];
    results.status = results.nonexistentReturnProbe.prepareCode !== 200 && results.nonexistentReturnProbe.createCode !== 200 && results.nonexistentReturnProbe.noFileSideEffect ? "preflight_complete_with_negative_probe" : "negative_probe_failed";
    return;
  }

  const preparing = await createFixture("PREP");
  const initial = value(await api("GET", `/prop/return-delivery-notes/returns/${preparing.returnId}/prepare`), "准备返送納品書");
  must(initial.defaults.companyName === `AUTO-DN 公司-PREP` && initial.defaults.recipientName === `AUTO-DN 支店-PREP`, "准备中抬头未分别使用受付批次现值");
  const staleCommand = { requestId: request(), revision: initial.revision, sourceToken: initial.sourceToken, issueDate: "2026-11-26", overrides: { companyName: "AUTO-DN 用户输入保留" } };
  const arrival = value(await api("GET", `/prop/reception/batches/${preparing.batchId}/arrival`), "读取批次抬头");
  const updatedArrival = { ...arrival.savedArrival, companyName: "AUTO-DN 公司-改名A", recipientName: "AUTO-DN 支店-改名A" };
  value(await api("PUT", `/prop/reception/batches/${preparing.batchId}/arrival`, { arrival: updatedArrival, packageNote: arrival.packageNote ?? "", revision: arrival.revision }), "变更大番号名称");
  const stale = await api("POST", `/prop/return-delivery-notes/returns/${preparing.returnId}`, staleCommand);
  must(stale.body.code !== 200, "过期 sourceToken 未被拒绝");
  const afterStale = await ro("SELECT COUNT(*) filesCount FROM prop_return_file WHERE return_id=? AND file_type='delivery_note'", [preparing.returnId]);
  must(Number(afterStale[0].filesCount) === 0, "过期 sourceToken 产生了文件副作用");
  results.checks.staleSourceRejectedNoFile = true;
  const fresh1 = value(await api("GET", `/prop/return-delivery-notes/returns/${preparing.returnId}/prepare`), "刷新准备信息");
  must(fresh1.defaults.companyName === "AUTO-DN 公司-改名A" && fresh1.defaults.recipientName === "AUTO-DN 支店-改名A", "改名后准备中默认抬头不匹配");
  const createV1 = value(await api("POST", `/prop/return-delivery-notes/returns/${preparing.returnId}`, { requestId: request(), revision: fresh1.revision, sourceToken: fresh1.sourceToken, issueDate: "2026-11-26", overrides: {} }), "生成第一版納品書");
  must(createV1.version === 1, "第一版版本号不是1");
  const snap1 = await ro("SELECT file_id,version,request_id,snapshot_json FROM prop_return_file WHERE file_id=? AND return_id=? AND file_type='delivery_note'", [createV1.fileId, preparing.returnId]);
  must(snap1.length === 1 && parseJson(snap1[0].snapshot_json).fields.companyName === "AUTO-DN 公司-改名A", "第一版数据库冻结快照不符");
  const arrival2 = value(await api("GET", `/prop/reception/batches/${preparing.batchId}/arrival`), "再次读取批次抬头");
  value(await api("PUT", `/prop/reception/batches/${preparing.batchId}/arrival`, { arrival: { ...arrival2.savedArrival, companyName: "AUTO-DN 公司-改名B", recipientName: "AUTO-DN 支店-改名B" }, packageNote: arrival2.packageNote ?? "", revision: arrival2.revision }), "再次变更大番号名称");
  const fresh2 = value(await api("GET", `/prop/return-delivery-notes/returns/${preparing.returnId}/prepare`), "读取新版默认抬头");
  const createV2 = value(await api("POST", `/prop/return-delivery-notes/returns/${preparing.returnId}`, { requestId: request(), revision: fresh2.revision, sourceToken: fresh2.sourceToken, issueDate: "2026-11-26", overrides: {} }), "生成第二版納品書");
  const snap2 = await ro("SELECT file_id,version,snapshot_json FROM prop_return_file WHERE file_id=? AND return_id=? AND file_type='delivery_note'", [createV2.fileId, preparing.returnId]);
  must(createV2.version === 2 && snap2.length === 1, "第二版未产生或版本不符");
  const frozen1 = parseJson(snap1[0].snapshot_json);
  const frozen2 = parseJson(snap2[0].snapshot_json);
  must(frozen1.fields.companyName === "AUTO-DN 公司-改名A" && frozen2.fields.companyName === "AUTO-DN 公司-改名B", "新旧版本冻结抬头发生漂移或未更新");
  const history = value(await api("GET", `/prop/return-delivery-notes/returns/${preparing.returnId}/history?pageNum=1&pageSize=20`), "读取納品書历史");
  must(history.total === 2, "历史版本数量不为2");
  const pdfResp = await fetch(`${base}/prop/return-delivery-notes/returns/${preparing.returnId}/versions/${createV1.fileId}/pdf`, { headers: { Authorization: `Bearer ${token}` } });
  const pdfBytes = Buffer.from(await pdfResp.arrayBuffer());
  must(pdfResp.ok && pdfResp.headers.get("content-type")?.includes("application/pdf") && pdfBytes.subarray(0, 5).toString() === "%PDF-", "旧版PDF下载失败或内容无效");
  await mkdir(path.join(outDir, "pdf"), { recursive: true });
  await writeFile(path.join(outDir, "pdf", "version-1.pdf"), pdfBytes);
  results.checks.preparingDefaultsCurrentBatch = true;
  results.checks.versionSnapshotsFrozen = true;
  results.checks.historyAndOldPdf = true;
  results.versions = { returnId: preparing.returnId, v1: { fileId: createV1.fileId, frozenCompany: frozen1.fields.companyName }, v2: { fileId: createV2.fileId, frozenCompany: frozen2.fields.companyName }, historyTotal: history.total, oldPdfBytes: pdfBytes.length };

  const shipped = await createFixture("SHIPPED");
  const prep = value(await api("GET", `/prop/return/${shipped.returnId}`), "读取待寄出返送");
  value(await api("POST", `/prop/return/${shipped.returnId}/confirm`, { requestId: request(), revision: prep.sheet.revision, trackingNumbers: ["AUTO-DN-TRACK-001"] }), "确认返送寄出");
  const shippedPrepare = value(await api("GET", `/prop/return-delivery-notes/returns/${shipped.returnId}/prepare`), "已寄出返送准备納品書");
  must(shippedPrepare.status === "shipped" && shippedPrepare.defaults.companyName === "AUTO-DN 公司-SHIPPED" && shippedPrepare.defaults.recipientName === "AUTO-DN 支店-SHIPPED", "已寄出状态默认抬头或状态不符");
  results.checks.shippedDefaultsCurrentBatch = true;
  results.shippedFixture = shipped;

  const nonexistentId = 999999999999;
  const missingPrepare = await api("GET", `/prop/return-delivery-notes/returns/${nonexistentId}/prepare`);
  must(missingPrepare.body.code !== 200, "不存在的返送记录准备接口应失败");
  const missingCreate = await api("POST", `/prop/return-delivery-notes/returns/${nonexistentId}`, { requestId: request(), revision: 1, sourceToken: "missing", issueDate: "2026-11-26", overrides: {} });
  must(missingCreate.body.code !== 200, "不存在的返送记录生成接口应失败");
  results.checks.nonexistentReturnRejected = true;
  results.checks.missingBatchRace = "未验证：不删除/破坏关联批次；本地真实业务数据无安全缺失批次夹具";
  const after = await ro("SELECT (SELECT COUNT(*) FROM prop_return) returnsCount,(SELECT COUNT(*) FROM prop_return_file WHERE file_type='delivery_note') filesCount,(SELECT COUNT(*) FROM prop_return_request WHERE kind='delivery_note') requestsCount");
  results.afterCounts = after[0];
  const requestRows = await ro("SELECT request_id,kind,result_id,result_kind,result_deleted FROM prop_return_request WHERE request_id IN (?)", [log.filter(x => x.method === "POST" && x.endpoint.includes("return-delivery-notes/returns/")).map(x => x.endpoint)]).catch(() => []);
  results.checks = { ...results.checks, apiLogin: true, readonlyDbConnected: true, requestRowsQueried: requestRows.length };
  results.status = "partial";
  results.note = "脚本只使用业务API写入隔离夹具及只读数据库断言；夹具按用户要求保留。L3输入保留需UI见证，缺失批次竞态需安全隔离库。";
}
try { await main(); }
catch (error) { results.status = "blocked_or_failed"; results.error = String(error); }
finally {
  await mkdir(outDir, { recursive: true });
  await writeFile(path.join(outDir, "runtime-result.json"), JSON.stringify(results, null, 2), "utf8");
  await writeFile(path.join(outDir, "api-call-log.json"), JSON.stringify(log, null, 2), "utf8");
  await db.end();
  console.log(JSON.stringify({ status: results.status, checks: results.checks, fixtures: results.fixtures, shippedFixture: results.shippedFixture, error: results.error, evidence: outDir }, null, 2));
}
