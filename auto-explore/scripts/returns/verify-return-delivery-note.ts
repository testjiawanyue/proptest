import path from "node:path";
import { mkdir, writeFile } from "node:fs/promises";
import { execFileSync } from "node:child_process";
import { chromium } from "playwright";
import { ReturnF4Context, must, requestId } from "./return-f4-utils.js";

const ctx = new ReturnF4Context();
const expected = [
  ["RET-STATE-01-A1", "首次确认后返送状态由 preparing 变为 shipped", "api"],
  ["RET-STATE-01-A2", "重复确认不新增返送记录和明细", "db"],
  ["RET-STATE-01-A3", "返送确认人和确认时间非空", "db"],
  ["RET-STATE-01-A4", "确认前后产品集合一致", "db"],
  ["RET-STATE-01-A5", "納品書 prepare 默认取当前返送", "api"],
  ["RET-STATE-01-A6", "不存在或跨批次返送被拒绝且无副作用", "api"],
  ["RET-FILE-01-A1", "文件绑定正确 return_id", "db"],
  ["RET-FILE-01-A2", "file_type 合法且版本单调递增", "db"],
  ["RET-FILE-01-A3", "request_id、payload_hash、template_version 非空", "db"],
  ["RET-FILE-01-A4", "相同请求幂等且不新增版本", "db"],
  ["RET-FILE-01-A5", "版本快照生成后内容冻结", "db"],
  ["RET-FILE-01-A6", "历史接口列出全部版本且旧版 PDF 可下载", "file"],
  ["RET-FILE-01-A7", "过期源数据拒绝出文件且无半成品", "db"],
  ["RET-FILE-01-A8", "納品書 PDF 可打开且关键字段与数据库一致", "file"],
  ["RET-FILE-01-A9", "面单 XLSX 可打开且承运商、箱数和收件信息匹配", "file"],
  ["RET-FILE-01-A10", "返送详情页面可访问并展示納品書与送り状入口", "ui"],
];

function add(id: string, title: string, source: string, passed: boolean, message: string, evidenceRef: string) {
  ctx.add({ assertion_id: id, title, source, status: passed ? "passed" : "failed", message, evidence_ref: evidenceRef });
}

async function binary(endpoint: string) {
  const response = await fetch(`${ctx.apiBase}${endpoint}`, { headers: { Authorization: `Bearer ${ctx.adminToken}` } });
  const bytes = Buffer.from(await response.arrayBuffer());
  return {
    status: response.status,
    contentType: response.headers.get("content-type") || "",
    contentDisposition: response.headers.get("content-disposition") || "",
    bytes,
  };
}

function extractPdf(filePath: string) {
  const script = `from pypdf import PdfReader\nimport json,sys\nr=PdfReader(sys.argv[1])\nt='\\n'.join((p.extract_text() or '') for p in r.pages)\nprint(json.dumps({'pages':len(r.pages),'text':t},ensure_ascii=True))`;
  return JSON.parse(execFileSync("py", ["-3.11", "-c", script, filePath], { encoding: "utf8" }));
}

function extractWorkbook(filePath: string) {
  const script = `import openpyxl,json,sys\nw=openpyxl.load_workbook(sys.argv[1],data_only=True,read_only=True)\nsheets=[]\nfor ws in w.worksheets:\n cells={}\n for row in ws.iter_rows():\n  for c in row:\n   if c.value not in (None,''): cells[c.coordinate]=c.value\n sheets.append({'title':ws.title,'cells':cells})\nprint(json.dumps({'sheets':sheets},ensure_ascii=True,default=str))`;
  return JSON.parse(execFileSync("py", ["-3.11", "-c", script, filePath], { encoding: "utf8" }));
}

async function captureUi(batchNo: string, returnNo: string) {
  const uiDir = path.join(ctx.outDir, "ui");
  await mkdir(uiDir, { recursive: true });
  const browser = await chromium.launch({ headless: (process.env.HEADLESS || "true") === "true" });
  const browserContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  await browserContext.addCookies([{ name: "Admin-Token", value: ctx.adminToken, domain: "localhost", path: "/" }]);
  await browserContext.tracing.start({ screenshots: true, snapshots: true, sources: true });
  const page = await browserContext.newPage();
  try {
    const query = new URLSearchParams({ batchNo });
    await page.goto(`${ctx.baseUrl}/periodic-inspection/returns?${query}`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
    let row = page.locator(".ant-table-row").filter({ hasText: batchNo }).first();
    let rowVisible = (await row.count()) > 0 && (await row.isVisible().catch(() => false));
    let reloadAttempts = 0;
    // 列表首次加载可能返回瞬态接口错误；命中“再読み込み”后重试，缺失时整页刷新。
    while (!rowVisible && reloadAttempts < 4) {
      reloadAttempts += 1;
      const reloadButton = page.getByText("再読み込み", { exact: true }).first();
      if ((await reloadButton.count()) > 0 && (await reloadButton.isVisible().catch(() => false))) {
        await reloadButton.click();
        await page.waitForTimeout(2200);
      } else {
        await page.reload({ waitUntil: "domcontentloaded" });
        await page.waitForTimeout(2500);
      }
      row = page.locator(".ant-table-row").filter({ hasText: batchNo }).first();
      rowVisible = (await row.count()) > 0 && (await row.isVisible().catch(() => false));
    }
    const listText = (await page.locator("body").innerText()).replace(/\s+/g, " ");
    let detailOpened = false;
    let drawerOpened = false;
    let drawerText = "";
    if (rowVisible) {
      await row.locator('a[role="button"]').first().click();
      await page.waitForTimeout(2000);
      detailOpened = /\/periodic-inspection\/returns\/\d+/.test(page.url());
      const returnRow = page.locator(".ant-table-row").filter({ hasText: returnNo }).last();
      if ((await returnRow.count()) > 0) {
        const drawerAction = returnRow.locator('button,a[role="button"]').filter({
          hasText: /返送を続ける|返送を確認|表示|詳細/,
        }).last();
        if ((await drawerAction.count()) > 0) {
          await drawerAction.click();
          await page.waitForTimeout(1800);
        }
      }
      const drawer = page.locator(".ant-drawer").last();
      drawerOpened = (await drawer.count()) > 0 && (await drawer.isVisible().catch(() => false));
      if (drawerOpened) drawerText = (await drawer.innerText()).replace(/\s+/g, " ");
    }
    const detailText = (await page.locator("body").innerText()).replace(/\s+/g, " ");
    await page.screenshot({ path: path.join(uiDir, "return-file-flow.png"), fullPage: true });
    return {
      capturedAt: new Date().toISOString(),
      url: page.url(),
      batchNo,
      returnNo,
      rowVisible,
      reloadAttempts,
      detailOpened,
      drawerOpened,
      listContainsBatch: listText.includes(batchNo),
      detailContainsBatch: detailText.includes(batchNo),
      detailContainsReturn: detailText.includes(returnNo),
      drawerContainsReturn: drawerText.includes(returnNo),
      drawerContainsDeliveryNote: drawerText.includes("納品書"),
      drawerContainsWaybill: drawerText.includes("送り状"),
      textHead: (drawerText || detailText).slice(0, 1800),
    };
  } finally {
    await browserContext.tracing.stop({ path: path.join(uiDir, "return-file-flow-trace.zip") });
    await browser.close();
  }
}

function asJson(value: any) {
  return typeof value === "string" ? JSON.parse(value) : value;
}

function itemIds(rows: any[]) {
  return rows.map((row) => Number(row.reception_id)).sort((a, b) => a - b);
}

let status: "passed" | "failed" | "blocked_or_failed" = "failed";
let detail: any = null;

try {
  await ctx.init();
  const main = await ctx.createFixture("FILE", { createReturn: true, carrier: "sagawa", shipDate: "2026-12-04" });
  const cross = await ctx.createFixture("CROSS", { createReturn: false });

  const initial = ctx.value(await ctx.api("GET", `/prop/return-delivery-notes/returns/${main.returnId}/prepare`), "读取准备信息");
  const itemsBefore = await ctx.ro<any>("SELECT reception_id,product_id FROM prop_return_item WHERE return_id=? ORDER BY reception_id", [main.returnId]);
  const requestsBeforeReject = await ctx.ro<any>("SELECT request_id FROM prop_return_request ORDER BY request_id");
  const crossReject = await ctx.api("PUT", `/prop/return/${main.returnId}/preparation`, {
    requestId: requestId(), revision: initial.revision, receptionIds: [cross.receptionId], carrier: "sagawa",
    shipDate: "2026-12-04", boxCount: 1, trackingNumbers: [],
  });
  const missingReject = await ctx.api("PUT", `/prop/return/${main.returnId}/preparation`, {
    requestId: requestId(), revision: initial.revision, receptionIds: [999999999999], carrier: "sagawa",
    shipDate: "2026-12-04", boxCount: 1, trackingNumbers: [],
  });
  const itemsAfterReject = await ctx.ro<any>("SELECT reception_id,product_id FROM prop_return_item WHERE return_id=? ORDER BY reception_id", [main.returnId]);
  const requestsAfterReject = await ctx.ro<any>("SELECT request_id FROM prop_return_request ORDER BY request_id");
  const noPartialWrite = JSON.stringify(itemsBefore) === JSON.stringify(itemsAfterReject)
    && JSON.stringify(requestsBeforeReject) === JSON.stringify(requestsAfterReject);
  const crossRejected = crossReject.code !== 200 || crossReject.data?.outcome === "rejected";
  const missingRejected = missingReject.code !== 200 || missingReject.data?.outcome === "rejected";

  const v1Command = {
    requestId: requestId(), revision: initial.revision, sourceToken: initial.sourceToken,
    issueDate: "2026-12-04", overrides: {},
  };
  const v1 = ctx.value(await ctx.api("POST", `/prop/return-delivery-notes/returns/${main.returnId}`, v1Command), "生成納品書 v1");
  const fileCountAfterV1 = Number((await ctx.ro<any>("SELECT COUNT(*) count FROM prop_return_file WHERE return_id=? AND file_type='delivery_note'", [main.returnId]))[0].count);
  const replay = ctx.value(await ctx.api("POST", `/prop/return-delivery-notes/returns/${main.returnId}`, v1Command), "重放納品書 v1");
  const fileCountAfterReplay = Number((await ctx.ro<any>("SELECT COUNT(*) count FROM prop_return_file WHERE return_id=? AND file_type='delivery_note'", [main.returnId]))[0].count);

  const fileV1Rows = await ctx.ro<any>(`SELECT file_id,return_id,file_type,version,request_id,payload_hash,template_key,template_version,snapshot_json
    FROM prop_return_file WHERE file_id=? AND return_id=?`, [v1.fileId, main.returnId]);
  must(fileV1Rows.length === 1, "納品書 v1 数据库记录不存在");
  const snapshotV1 = asJson(fileV1Rows[0].snapshot_json);

  const arrival = ctx.value(await ctx.api("GET", `/prop/reception/batches/${main.batchId}/arrival`), "读取大番号抬头");
  const updatedName = "AUTO-DN 公司-冻结B";
  const updatedRecipient = "AUTO-DN 支店-冻结B";
  ctx.value(await ctx.api("PUT", `/prop/reception/batches/${main.batchId}/arrival`, {
    arrival: { ...arrival.savedArrival, companyName: updatedName, recipientName: updatedRecipient },
    packageNote: arrival.packageNote ?? "", revision: arrival.revision,
  }), "修改大番号抬头");

  const fileCountBeforeStale = Number((await ctx.ro<any>("SELECT COUNT(*) count FROM prop_return_file WHERE return_id=? AND file_type='delivery_note'", [main.returnId]))[0].count);
  const stale = await ctx.api("POST", `/prop/return-delivery-notes/returns/${main.returnId}`, {
    requestId: requestId(), revision: initial.revision, sourceToken: initial.sourceToken,
    issueDate: "2026-12-04", overrides: {},
  });
  const fileCountAfterStale = Number((await ctx.ro<any>("SELECT COUNT(*) count FROM prop_return_file WHERE return_id=? AND file_type='delivery_note'", [main.returnId]))[0].count);

  const fresh = ctx.value(await ctx.api("GET", `/prop/return-delivery-notes/returns/${main.returnId}/prepare`), "刷新准备信息");
  const v2 = ctx.value(await ctx.api("POST", `/prop/return-delivery-notes/returns/${main.returnId}`, {
    requestId: requestId(), revision: fresh.revision, sourceToken: fresh.sourceToken,
    issueDate: "2026-12-04", overrides: {},
  }), "生成納品書 v2");
  const noteFiles = await ctx.ro<any>(`SELECT file_id,return_id,file_type,version,request_id,payload_hash,template_key,template_version,snapshot_json
    FROM prop_return_file WHERE return_id=? AND file_type='delivery_note' ORDER BY version`, [main.returnId]);
  const snapshotV2 = asJson(noteFiles.find((row) => Number(row.file_id) === Number(v2.fileId))?.snapshot_json || "{}");
  const history = ctx.value(await ctx.api("GET", `/prop/return-delivery-notes/returns/${main.returnId}/history?pageNum=1&pageSize=20`), "读取納品書历史");
  const oldPdf = await binary(`/prop/return-delivery-notes/returns/${main.returnId}/versions/${v1.fileId}/pdf`);
  must(oldPdf.status === 200 && oldPdf.contentType.includes("application/pdf"), `旧 PDF 下载失败：${oldPdf.status}`);

  const waybillPrep = ctx.value(await ctx.api("GET", `/prop/return/${main.returnId}/waybill-source`), "准备面单");
  const waybill = ctx.value(await ctx.api("POST", `/prop/return/${main.returnId}/waybill-versions`, {
    requestId: requestId(), carrier: "sagawa", issueDate: waybillPrep.issueDate,
    members: [{ returnId: main.returnId, returnNo: main.returnNo, revision: waybillPrep.revision, sourceToken: waybillPrep.sourceToken, copies: 1, edits: {} }],
  }), "生成面单");
  const waybillRows = await ctx.ro<any>(`SELECT file_id,return_id,file_type,version,request_id,payload_hash,template_key,template_version,snapshot_json
    FROM prop_return_file WHERE file_id=? AND return_id=?`, [waybill.members?.[0]?.fileId, main.returnId]);
  must(waybillRows.length === 1, "面单数据库记录不存在");
  const waybillSnapshot = asJson(waybillRows[0].snapshot_json);
  const xlsx = await binary(`/prop/return/waybills/requests/${waybill.requestId}/workbook`);
  must(xlsx.status === 200 && xlsx.contentType.includes("spreadsheetml.sheet"), `面单下载失败：${xlsx.status}`);

  const filesDir = path.join(ctx.outDir, "files");
  await mkdir(filesDir, { recursive: true });
  const pdfPath = path.join(filesDir, "delivery-note-v1.pdf");
  const xlsxPath = path.join(filesDir, "waybill-sagawa-v1.xlsx");
  await writeFile(pdfPath, oldPdf.bytes);
  await writeFile(xlsxPath, xlsx.bytes);
  const pdf = extractPdf(pdfPath);
  const workbook = extractWorkbook(xlsxPath);

  const ui = await captureUi(main.batchNo, main.returnNo);
  const uiRef = await ctx.write("ui/return-file-flow.json", ui);

  const prepIds = (initial.products || []).map((row: any) => Number(row.receptionId)).sort((a: number, b: number) => a - b);
  const beforeIds = itemIds(itemsBefore);
  const confirmPayload = { requestId: requestId(), revision: fresh.revision, trackingNumbers: ["AUTO-DN-TRACK-001"] };
  const firstConfirm = await ctx.api("POST", `/prop/return/${main.returnId}/confirm`, confirmPayload);
  must(firstConfirm.code === 200 && firstConfirm.data?.outcome === "saved", `确认返送失败：${firstConfirm.code}/${firstConfirm.data?.outcome}`);
  const countsSql = `SELECT
    (SELECT COUNT(*) FROM prop_return WHERE return_id=?) returnsCount,
    (SELECT COUNT(*) FROM prop_return_item WHERE return_id=?) itemsCount,
    (SELECT COUNT(*) FROM prop_return_file WHERE return_id=? AND file_type='mail') mailFiles,
    (SELECT COUNT(*) FROM prop_return_file WHERE return_id=?) totalFiles,
    (SELECT COUNT(*) FROM prop_return_request WHERE result_id=? OR request_id IN (SELECT request_id FROM prop_return_file WHERE return_id=?)) requestsCount`;
  const afterFirst = (await ctx.ro<any>(countsSql, [main.returnId, main.returnId, main.returnId, main.returnId, main.returnId, main.returnId]))[0];
  const duplicateConfirm = await ctx.api("POST", `/prop/return/${main.returnId}/confirm`, confirmPayload);
  const afterDuplicate = (await ctx.ro<any>(countsSql, [main.returnId, main.returnId, main.returnId, main.returnId, main.returnId, main.returnId]))[0];
  const secondRequest = await ctx.api("POST", `/prop/return/${main.returnId}/confirm`, {
    requestId: requestId(), revision: fresh.revision, trackingNumbers: ["AUTO-DN-TRACK-002"],
  });
  const afterSecondRequest = (await ctx.ro<any>(countsSql, [main.returnId, main.returnId, main.returnId, main.returnId, main.returnId, main.returnId]))[0];
  const returnState = (await ctx.ro<any>("SELECT status,revision,confirmed_at,confirmed_by FROM prop_return WHERE return_id=?", [main.returnId]))[0];
  const itemsAfterConfirm = await ctx.ro<any>("SELECT reception_id,product_id FROM prop_return_item WHERE return_id=? ORDER BY reception_id", [main.returnId]);
  const afterIds = itemIds(itemsAfterConfirm);
  const preparedAfter = ctx.value(await ctx.api("GET", `/prop/return-delivery-notes/returns/${main.returnId}/prepare`), "读取确认后准备信息");

  const pdfCompact = String(pdf.text || "").replace(/\s+/g, "");
  const firstSheet = workbook.sheets?.[0];
  const xlsxCells = firstSheet?.cells || {};
  const xlsxText = Object.values(xlsxCells).map((value: any) => String(value)).join("\n");
  const carrierMatched = waybillSnapshot.carrier === "sagawa" && String(waybillRows[0].template_key).toLowerCase().includes("sagawa");
  const boxMatched = Number(xlsxCells.K3) === Number(waybillSnapshot.fields?.boxCount ?? 1);
  const waybillCompany = String(waybillSnapshot.fields?.companyName || "");
  const waybillRecipient = String(waybillSnapshot.fields?.recipientName || "");
  const waybillAddress = String(waybillSnapshot.fields?.address || "");
  const recipientMatched = xlsxText.includes(waybillCompany) && xlsxText.includes(waybillRecipient)
    && xlsxText.includes(waybillAddress)
    && xlsxText.includes(String(waybillSnapshot.products?.[0]?.manufacturingNo || main.manufacturingNo));
  const compact = (value: unknown) => String(value || "").replace(/\s+/g, "");
  const pdfMatched = Number(pdf.pages) === 1
    && pdfCompact.includes(compact(snapshotV1.returnNo))
    && pdfCompact.includes(compact(snapshotV1.fields?.companyName))
    && pdfCompact.includes(compact(snapshotV1.fields?.recipientName))
    && pdfCompact.includes(compact(snapshotV1.products?.[0]?.manufacturingNo || main.manufacturingNo));

  const dbRef = await ctx.write("file-db-snapshots.json", {
    main, cross, initial, itemsBefore, itemsAfterReject, requestsBeforeReject, requestsAfterReject,
    crossReject: { status: crossReject.status, code: crossReject.code, outcome: crossReject.data?.outcome },
    missingReject: { status: missingReject.status, code: missingReject.code, outcome: missingReject.data?.outcome },
    v1: { response: v1, file: fileV1Rows[0], snapshot: snapshotV1 },
    replay: { response: replay, fileCountAfterV1, fileCountAfterReplay },
    v2: { response: v2, snapshot: snapshotV2 },
    noteFiles: noteFiles.map((row) => ({ file_id: row.file_id, return_id: row.return_id, file_type: row.file_type, version: row.version, request_id: row.request_id, payload_hash: row.payload_hash, template_key: row.template_key, template_version: row.template_version })),
    history, stale: { status: stale.status, code: stale.code, outcome: stale.data?.outcome, fileCountBeforeStale, fileCountAfterStale },
    waybill: { response: waybill, file: waybillRows[0], snapshot: waybillSnapshot },
    pdf: { pages: pdf.pages, text: pdf.text, file: pdfPath, bytes: oldPdf.bytes.length },
    xlsx: { file: xlsxPath, bytes: xlsx.bytes.length, workbook },
    afterFirst, afterDuplicate, afterSecondRequest, returnState,
    secondRequest: { status: secondRequest.status, code: secondRequest.code, outcome: secondRequest.data?.outcome },
  });
  const dbRefPath = `evidence/f4/${ctx.caseId}/file-db-snapshots.json`;

  const versions = noteFiles.map((row) => Number(row.version));
  const monotonic = versions.length === 2 && versions[0] === 1 && versions[1] === 2;
  const fieldsComplete = noteFiles.every((row) => row.request_id && row.payload_hash && row.template_version !== null && row.template_version !== undefined);
  const frozen = snapshotV1.fields?.companyName !== updatedName
    && snapshotV2.fields?.companyName === updatedName
    && snapshotV1.fields?.recipientName !== updatedRecipient
    && snapshotV2.fields?.recipientName === updatedRecipient;
  const historyAndOldPdf = Number(history.total) === 2 && oldPdf.status === 200 && oldPdf.contentType.includes("application/pdf");
  const staleRejected = (stale.code !== 200 || stale.data?.outcome === "rejected") && fileCountBeforeStale === fileCountAfterStale;
  const stateA1 = Array.isArray(initial.products) && initial.status === "preparing" && firstConfirm.code === 200 && returnState.status === "shipped";
  const stateA2 = duplicateConfirm.code === 200
    && ["saved", "already_shipped"].includes(String(duplicateConfirm.data?.outcome))
    && JSON.stringify(afterFirst) === JSON.stringify(afterDuplicate)
    && JSON.stringify(afterDuplicate) === JSON.stringify(afterSecondRequest)
    && secondRequest.code === 200 && secondRequest.data?.outcome === "already_shipped";
  const stateA3 = Boolean(returnState.confirmed_at) && Boolean(returnState.confirmed_by);
  const stateA4 = JSON.stringify(prepIds) === JSON.stringify(beforeIds) && JSON.stringify(beforeIds) === JSON.stringify(afterIds);
  const stateA5 = preparedAfter.status === "shipped" && preparedAfter.defaults?.companyName === updatedName && preparedAfter.defaults?.recipientName === updatedRecipient;
  const stateA6 = crossRejected && missingRejected && noPartialWrite;
  const fileA1 = Number(fileV1Rows[0].return_id) === main.returnId;
  const fileA3 = fieldsComplete;
  const fileA4 = Number(replay.fileId) === Number(v1.fileId) && fileCountAfterV1 === fileCountAfterReplay;

  add("RET-STATE-01-A1", "首次确认后返送状态由 preparing 变为 shipped", "api", stateA1, `确认前=${initial.status}，确认后=${returnState.status}，revision=${returnState.revision}`, dbRefPath);
  add("RET-STATE-01-A2", "重复确认不新增返送记录和明细", "db", stateA2, `首次=${JSON.stringify(afterFirst)}；重放后=${JSON.stringify(afterDuplicate)}；新请求=${JSON.stringify(afterSecondRequest)}`, dbRefPath);
  add("RET-STATE-01-A3", "返送确认人和确认时间非空", "db", stateA3, `confirmed_by=${returnState.confirmed_by}，confirmed_at=${returnState.confirmed_at}`, dbRefPath);
  add("RET-STATE-01-A4", "确认前后产品集合一致", "db", stateA4, `准备=${JSON.stringify(prepIds)}，确认前=${JSON.stringify(beforeIds)}，确认后=${JSON.stringify(afterIds)}`, dbRefPath);
  add("RET-STATE-01-A5", "納品書 prepare 默认取当前返送", "api", stateA5, `status=${preparedAfter.status}，company=${preparedAfter.defaults?.companyName}，recipient=${preparedAfter.defaults?.recipientName}`, dbRefPath);
  add("RET-STATE-01-A6", "不存在或跨批次返送被拒绝且无副作用", "api", stateA6, `跨批次=${crossReject.code}/${crossReject.data?.outcome}，缺失受付=${missingReject.code}/${missingReject.data?.outcome}，无副作用=${noPartialWrite}`, dbRefPath);
  add("RET-FILE-01-A1", "文件绑定正确 return_id", "db", fileA1, `file.return_id=${fileV1Rows[0].return_id}，returnId=${main.returnId}`, dbRefPath);
  add("RET-FILE-01-A2", "file_type 合法且版本单调递增", "db", monotonic && noteFiles.every((row) => row.file_type === "delivery_note"), `file_type=${noteFiles.map((row) => row.file_type).join(",")}，versions=${versions.join(",")}`, dbRefPath);
  add("RET-FILE-01-A3", "request_id、payload_hash、template_version 非空", "db", fileA3, `request_id/payload_hash/template_version=${noteFiles.map((row) => `${Boolean(row.request_id)}/${Boolean(row.payload_hash)}/${row.template_version}`).join("、")}`, dbRefPath);
  add("RET-FILE-01-A4", "相同请求幂等且不新增版本", "db", fileA4, `v1/replay fileId=${v1.fileId}/${replay.fileId}，文件数=${fileCountAfterV1}/${fileCountAfterReplay}`, dbRefPath);
  add("RET-FILE-01-A5", "版本快照生成后内容冻结", "db", frozen, `v1=${snapshotV1.fields?.companyName}；v2=${snapshotV2.fields?.companyName}；源数据=${updatedName}`, dbRefPath);
  add("RET-FILE-01-A6", "历史接口列出全部版本且旧版 PDF 可下载", "file", historyAndOldPdf, `history.total=${history.total}，旧 PDF=${oldPdf.status}/${oldPdf.contentType}/${oldPdf.bytes.length}B`, dbRefPath);
  add("RET-FILE-01-A7", "过期源数据拒绝出文件且无半成品", "db", staleRejected, `旧 sourceToken=${stale.code}/${stale.data?.outcome}，文件数=${fileCountBeforeStale}/${fileCountAfterStale}`, dbRefPath);
  add("RET-FILE-01-A8", "納品書 PDF 可打开且关键字段与数据库一致", "file", pdfMatched, `pages=${pdf.pages}，returnNo/company/recipient/manufacturingNo 匹配=${pdfMatched}，文件=${pdfPath}`, dbRefPath);
  add("RET-FILE-01-A9", "面单 XLSX 可打开且承运商、箱数和收件信息匹配", "file", carrierMatched && boxMatched && recipientMatched, `sheets=${workbook.sheets?.map((sheet: any) => sheet.title).join(",")}，carrier=${waybillSnapshot.carrier}，box=${xlsxCells.K3}，recipient=${recipientMatched}，文件=${xlsxPath}`, dbRefPath);
  const uiPassed = ui.rowVisible && ui.listContainsBatch && ui.detailOpened && ui.detailContainsBatch
    && ui.detailContainsReturn && ui.drawerOpened && ui.drawerContainsReturn
    && ui.drawerContainsDeliveryNote && ui.drawerContainsWaybill;
  add("RET-FILE-01-A10", "返送详情页面可访问并展示納品書与送り状入口", "ui", uiPassed, `列表命中=${ui.listContainsBatch}，详情=${ui.detailOpened}，抽屉=${ui.drawerOpened}，納品書入口=${ui.drawerContainsDeliveryNote}，送り状入口=${ui.drawerContainsWaybill}`, uiRef);

  status = ctx.assertions.every((item) => item.status === "passed") ? "passed" : "failed";
  detail = { main, cross, v1FileId: v1.fileId, v2FileId: v2.fileId, waybillFileId: waybill.members?.[0]?.fileId, pdfPath, xlsxPath };
} catch (error) {
  const message = error instanceof Error ? `${error.message}\n${error.stack || ""}` : String(error);
  for (const [id, title, source] of expected) {
    if (!ctx.assertions.some((item) => item.assertion_id === id)) {
      ctx.add({ assertion_id: id, title, source, status: "error", message, evidence_ref: `evidence/f4/${ctx.caseId}/runtime-result.json` });
    }
  }
  status = "blocked_or_failed";
  detail = { error: message };
  await ctx.write("runtime/fatal-error.json", { error: message, at: new Date().toISOString() });
} finally {
  await ctx.finish(status, detail);
}