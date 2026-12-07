import path from "node:path";
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright";
import { ReturnF4Context, must, requestId } from "./return-f4-utils.js";

const ctx = new ReturnF4Context();
const expected = ctx.caseId === "RET-L5-001"
  ? [
      ["RET-IDEMPOTENCY-01-A1", "同一创建请求并发重放只产生一条返送", "concurrency"],
      ["RET-IDEMPOTENCY-01-A2", "不同创建请求并发争用同一受付只有一个成功且无部分写入", "concurrency"],
      ["RET-IDEMPOTENCY-01-A3", "同一确认请求并发重放只产生一个文件和一次确认", "concurrency"],
      ["RET-IDEMPOTENCY-01-A4", "确认后不同请求不能再次确认或追加文件", "api"],
      ["RET-STATE-01-A2", "重复确认不新增返送记录和明细", "db"],
    ]
  : [
      ["RET-STATE-01-A1", "首次确认后返送状态由 preparing 变为 shipped", "api"],
      ["RET-STATE-01-A2", "重复确认不新增返送记录和明细", "db"],
      ["RET-STATE-01-A3", "返送确认人和确认时间非空", "db"],
      ["RET-STATE-01-A4", "确认前后产品集合一致", "db"],
      ["RET-STATE-01-A5", "納品書 prepare 默认取当前返送", "api"],
      ["RET-STATE-01-A6", "不存在或跨批次返送被拒绝且无副作用", "api"],
      ["RET-DATA-01-A1", "返送准备只关联同一批次的受付记录", "db"],
      ["RET-DATA-01-A2", "准备单数量与受付产品一致", "db"],
      ["RET-DATA-01-A3", "确认后明细产品集合与准备一致", "db"],
      ["RET-DATA-01-A4", "未纳入准备的受付不产生返送明细", "db"],
      ["RET-DATA-01-A5", "跨批次或缺失批次请求被拒绝且无部分写入", "db"],
      ["RET-DATA-01-A6", "页面、API 与只读数据库展示一致", "ui"],
    ];

function addSafe(id: string, title: string, source: string, status: string, message: string, evidence: string) {
  ctx.add({ assertion_id: id, title, source, status, message, evidence_ref: evidence });
}

async function captureUi(fixture: any, confirmed: boolean) {
  const browser = await chromium.launch({ headless: (process.env.HEADLESS || "true") === "true" });
  const uiDir = path.join(ctx.outDir, "ui");
  await mkdir(uiDir, { recursive: true });
  const browserContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  await browserContext.addCookies([{ name: "Admin-Token", value: ctx.adminToken, domain: "localhost", path: "/" }]);
  await browserContext.tracing.start({ screenshots: true, snapshots: true, sources: true });
  const page = await browserContext.newPage();
  try {
    const query = new URLSearchParams({ batchNo: fixture.batchNo });
    await page.goto(`${ctx.baseUrl}/periodic-inspection/returns?${query}`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
    let row = page.locator(".ant-table-row").filter({ hasText: fixture.batchNo }).first();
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
      row = page.locator(".ant-table-row").filter({ hasText: fixture.batchNo }).first();
      rowVisible = (await row.count()) > 0 && (await row.isVisible().catch(() => false));
    }
    const listText = (await page.locator("body").innerText()).replace(/\s+/g, " ");
    let detailOpened = false;
    let drawerOpened = false;
    let detailText = "";
    let drawerText = "";
    let preparingVisible = false;
    let shippedVisible = false;

    if (rowVisible) {
      await row.locator('a[role="button"]').first().click();
      await page.waitForTimeout(2000);
      detailOpened = /\/periodic-inspection\/returns\/\d+/.test(page.url());
      detailText = (await page.locator("body").innerText()).replace(/\s+/g, " ");

      const returnRow = page.locator(".ant-table-row").filter({ hasText: fixture.returnNo }).last();
      if ((await returnRow.count()) > 0) {
        preparingVisible = (await returnRow.innerText()).includes("準備中");
        shippedVisible = (await returnRow.innerText()).includes("返送済み");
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
      if (drawerOpened) {
        drawerText = (await drawer.innerText()).replace(/\s+/g, " ");
        preparingVisible = drawerText.includes("準備中");
        shippedVisible = drawerText.includes("返送済み") || shippedVisible;
      }
    }

    await page.screenshot({ path: path.join(uiDir, confirmed ? "return-confirmed.png" : "return-flow.png"), fullPage: true });
    return {
      capturedAt: new Date().toISOString(),
      url: page.url(),
      batchNo: fixture.batchNo,
      returnNo: fixture.returnNo,
      rowVisible,
      reloadAttempts,
      detailOpened,
      drawerOpened,
      listContainsBatch: listText.includes(fixture.batchNo),
      detailContainsBatch: detailText.includes(fixture.batchNo),
      detailContainsReturn: detailText.includes(fixture.returnNo),
      drawerContainsReturn: drawerText.includes(fixture.returnNo),
      drawerContainsProduct: drawerText.includes(fixture.manufacturingNo),
      preparingVisible,
      shippedVisible,
      textHead: (drawerText || detailText || listText).slice(0, 1500),
    };
  } finally {
    await browserContext.tracing.stop({ path: path.join(uiDir, confirmed ? "return-confirmed-trace.zip" : "return-flow-trace.zip") });
    await browser.close();
  }
}

function countsSql() {
  return `SELECT
    (SELECT COUNT(*) FROM prop_return WHERE return_id=?) returnsCount,
    (SELECT COUNT(*) FROM prop_return_item WHERE return_id=?) itemsCount,
    (SELECT COUNT(*) FROM prop_return_file WHERE return_id=?) filesCount,
    (SELECT COUNT(*) FROM prop_return_request WHERE result_id=? OR request_id IN (SELECT request_id FROM prop_return_file WHERE return_id=?)) requestCount`;
}

async function flowCase() {
  const fixtureA = await ctx.createFixture("FLOW-A", { createReturn: false });
  const fixtureB = await ctx.createFixture("FLOW-B", { createReturn: false });
  const createCommand = {
    requestId: requestId(),
    receptionIds: [fixtureA.receptionId],
    carrier: "yamato",
    shipDate: new Date().toISOString().slice(0, 10),
    boxCount: 1,
    trackingNumbers: [],
  };
  const create1 = ctx.value(await ctx.api("POST", `/prop/return/batches/${fixtureA.batchId}/preparations`, createCommand), "首次创建返送");
  const returnId = Number(create1.returnId);
  const createReplay = ctx.value(await ctx.api("POST", `/prop/return/batches/${fixtureA.batchId}/preparations`, createCommand), "同一请求重放创建返送");
  must(Number(createReplay.returnId) === returnId, "同一创建请求返回了不同返送 ID");
  const returnRows = await ctx.ro<{ return_no: string }>("SELECT return_no FROM prop_return WHERE return_id=?", [returnId]);
  fixtureA.returnId = returnId;
  fixtureA.returnNo = String(returnRows[0]?.return_no || "");

  const uiBefore = await captureUi(fixtureA, false);
  const uiBeforeRef = await ctx.write("ui/return-flow.json", uiBefore);
  const prepBefore = ctx.value(await ctx.api("GET", `/prop/return-delivery-notes/returns/${returnId}/prepare`), "读取确认前准备信息");
  const itemsBefore = await ctx.ro(
    "SELECT ri.return_id,ri.reception_id,ri.product_id,r.batch_id FROM prop_return_item ri JOIN prop_return r ON r.return_id=ri.return_id WHERE ri.return_id=? ORDER BY ri.reception_id",
    [returnId],
  );
  const requestSnapshotBefore = await ctx.ro(
    "SELECT request_id,kind,result_id,result_kind,result_deleted FROM prop_return_request ORDER BY request_id",
  );
  const crossBatch = await ctx.api("PUT", `/prop/return/${returnId}/preparation`, {
    requestId: requestId(),
    revision: prepBefore.revision,
    receptionIds: [fixtureB.receptionId],
    carrier: "yamato",
    shipDate: new Date().toISOString().slice(0, 10),
    boxCount: 1,
    trackingNumbers: [],
  });
  const missingReception = await ctx.api("PUT", `/prop/return/${returnId}/preparation`, {
    requestId: requestId(),
    revision: prepBefore.revision,
    receptionIds: [999999999999],
    carrier: "yamato",
    shipDate: new Date().toISOString().slice(0, 10),
    boxCount: 1,
    trackingNumbers: [],
  });
  const itemsAfterReject = await ctx.ro(
    "SELECT ri.return_id,ri.reception_id,ri.product_id,r.batch_id FROM prop_return_item ri JOIN prop_return r ON r.return_id=ri.return_id WHERE ri.return_id=? ORDER BY ri.reception_id",
    [returnId],
  );
  const requestSnapshotAfter = await ctx.ro(
    "SELECT request_id,kind,result_id,result_kind,result_deleted FROM prop_return_request ORDER BY request_id",
  );
  const noPartialWrite = JSON.stringify(itemsBefore) === JSON.stringify(itemsAfterReject)
    && JSON.stringify(requestSnapshotBefore) === JSON.stringify(requestSnapshotAfter);

  const confirmRequest = requestId();
  const confirmPayload = { requestId: confirmRequest, revision: prepBefore.revision, trackingNumbers: ["AUTO-F4-TRACK-1"] };
  const firstConfirm = await ctx.api("POST", `/prop/return/${returnId}/confirm`, confirmPayload);
  must(firstConfirm.code === 200, `确认返送失败：${firstConfirm.code} ${firstConfirm.msg}`);
  const afterFirst = (await ctx.ro<any>(countsSql(), [returnId, returnId, returnId, returnId, returnId]))[0];
  const duplicateConfirm = await ctx.api("POST", `/prop/return/${returnId}/confirm`, confirmPayload);
  const afterDuplicate = (await ctx.ro<any>(countsSql(), [returnId, returnId, returnId, returnId, returnId]))[0];
  const returnState = (await ctx.ro<any>(
    "SELECT status,revision,confirmed_at,confirmed_by FROM prop_return WHERE return_id=?",
    [returnId],
  ))[0];
  const itemsAfterConfirm = await ctx.ro(
    "SELECT ri.reception_id,ri.product_id,r.batch_id FROM prop_return_item ri JOIN prop_return r ON r.return_id=ri.return_id WHERE ri.return_id=? ORDER BY ri.reception_id",
    [returnId],
  );
  const preparedAfter = ctx.value(await ctx.api("GET", `/prop/return-delivery-notes/returns/${returnId}/prepare`), "读取确认后准备信息");
  const secondConfirmNewRequest = await ctx.api("POST", `/prop/return/${returnId}/confirm`, {
    requestId: requestId(),
    revision: prepBefore.revision,
    trackingNumbers: ["AUTO-F4-TRACK-2"],
  });
  const afterSecondRequest = (await ctx.ro<any>(countsSql(), [returnId, returnId, returnId, returnId, returnId]))[0];
  const uiAfter = await captureUi(fixtureA, true);
  const uiAfterRef = await ctx.write("ui/return-confirmed.json", uiAfter);
  const dbRef = await ctx.write("db-snapshots.json", {
    returnId,
    prepBefore,
    itemsBefore,
    itemsAfterReject,
    itemsAfterConfirm,
    returnState,
    afterFirst,
    afterDuplicate,
    afterSecondRequest,
    crossBatchCode: crossBatch.code,
    missingReceptionCode: missingReception.code,
    duplicateConfirmCode: duplicateConfirm.code,
    secondConfirmNewRequestCode: secondConfirmNewRequest.code,
  });
  const apiRef = `evidence/f4/${ctx.caseId}/api-call-log.json`;

  const stateA1 = confirmPayload.revision === prepBefore.revision && firstConfirm.code === 200 && returnState.status === "shipped";
  const stateA2 = duplicateConfirm.code === 200
    && afterFirst.returnsCount === afterDuplicate.returnsCount
    && afterFirst.itemsCount === afterDuplicate.itemsCount
    && afterFirst.filesCount === afterDuplicate.filesCount;
  const stateA3 = Boolean(returnState.confirmed_at) && Boolean(returnState.confirmed_by);
  const prepIds = (prepBefore.items || prepBefore.products || []).map((x: any) => Number(x.receptionId)).sort((a: number, b: number) => a - b);
  const beforeIds = itemsBefore.map((x: any) => Number(x.reception_id)).sort((a: number, b: number) => a - b);
  const afterIds = itemsAfterConfirm.map((x: any) => Number(x.reception_id)).sort((a: number, b: number) => a - b);
  const stateA4 = JSON.stringify(prepIds) === JSON.stringify(beforeIds) && JSON.stringify(beforeIds) === JSON.stringify(afterIds);
  const stateA5 = preparedAfter.status === "shipped"
    && preparedAfter.defaults?.companyName === `AUTO-RET 公司-${fixtureA.label}`
    && preparedAfter.defaults?.recipientName === `AUTO-RET 支店-${fixtureA.label}`;
  const stateA6 = crossBatch.code === 200 && crossBatch.data?.outcome === "rejected"
    && missingReception.code === 200 && missingReception.data?.outcome === "rejected"
    && noPartialWrite;
  const dataA1 = itemsBefore.every((x: any) => Number(x.batch_id) === fixtureA.batchId);
  const dataA2 = Number(prepBefore.items?.length ?? prepBefore.products?.length ?? 0) === 1 && itemsBefore.length === 1;
  const dataA3 = JSON.stringify(beforeIds) === JSON.stringify(afterIds);
  const dataA4 = !itemsBefore.some((x: any) => Number(x.reception_id) === fixtureB.receptionId);
  const dataA5 = stateA6;
  const dataA6 = uiBefore.rowVisible && uiBefore.listContainsBatch
    && uiBefore.detailOpened && uiBefore.detailContainsBatch && uiBefore.detailContainsReturn
    && uiBefore.drawerOpened && uiBefore.drawerContainsProduct && uiBefore.preparingVisible
    && uiAfter.detailOpened && uiAfter.detailContainsBatch && uiAfter.detailContainsReturn
    && uiAfter.drawerOpened && uiAfter.drawerContainsProduct && uiAfter.shippedVisible
    && returnState.status === "shipped";

  addSafe("RET-STATE-01-A1", "首次确认后返送状态由 preparing 变为 shipped", "api", stateA1 ? "passed" : "failed", `确认前 revision=${prepBefore.revision}，确认 code=${firstConfirm.code}，确认后 status=${returnState.status}`, apiRef);
  addSafe("RET-STATE-01-A2", "重复确认不新增返送记录和明细", "db", stateA2 ? "passed" : "failed", `首次确认后=${JSON.stringify(afterFirst)}；重放后=${JSON.stringify(afterDuplicate)}；重放 code=${duplicateConfirm.code}`, dbRef);
  addSafe("RET-STATE-01-A3", "返送确认人和确认时间非空", "db", stateA3 ? "passed" : "failed", `confirmed_by=${returnState.confirmed_by ?? ""}，confirmed_at=${returnState.confirmed_at ?? ""}`, dbRef);
  addSafe("RET-STATE-01-A4", "确认前后产品集合一致", "db", stateA4 ? "passed" : "failed", `准备=${JSON.stringify(prepIds)}；确认前明细=${JSON.stringify(beforeIds)}；确认后明细=${JSON.stringify(afterIds)}`, dbRef);
  addSafe("RET-STATE-01-A5", "納品書 prepare 默认取当前返送", "api", stateA5 ? "passed" : "failed", `status=${preparedAfter.status}，company=${preparedAfter.defaults?.companyName}，recipient=${preparedAfter.defaults?.recipientName}`, apiRef);
  addSafe("RET-STATE-01-A6", "不存在或跨批次返送被拒绝且无副作用", "api", stateA6 ? "passed" : "failed", `跨批次 code/outcome=${crossBatch.code}/${crossBatch.data?.outcome}，缺失受付 code/outcome=${missingReception.code}/${missingReception.data?.outcome}，无部分写入=${noPartialWrite}`, dbRef);
  addSafe("RET-DATA-01-A1", "返送准备只关联同一批次的受付记录", "db", dataA1 ? "passed" : "failed", `明细批次=${JSON.stringify(itemsBefore.map((x: any) => x.batch_id))}，返送批次=${fixtureA.batchId}`, dbRef);
  addSafe("RET-DATA-01-A2", "准备单数量与受付产品一致", "db", dataA2 ? "passed" : "failed", `准备产品数=${prepBefore.items?.length ?? prepBefore.products?.length ?? 0}，明细数=${itemsBefore.length}`, dbRef);
  addSafe("RET-DATA-01-A3", "确认后明细产品集合与准备一致", "db", dataA3 ? "passed" : "failed", `确认前=${JSON.stringify(beforeIds)}，确认后=${JSON.stringify(afterIds)}`, dbRef);
  addSafe("RET-DATA-01-A4", "未纳入准备的受付不产生返送明细", "db", dataA4 ? "passed" : "failed", `未纳入受付=${fixtureB.receptionId}，返送明细=${JSON.stringify(itemsBefore.map((x: any) => x.reception_id))}`, dbRef);
  addSafe("RET-DATA-01-A5", "跨批次或缺失批次请求被拒绝且无部分写入", "db", dataA5 ? "passed" : "failed", `请求结果=${crossBatch.code}/${crossBatch.data?.outcome}、${missingReception.code}/${missingReception.data?.outcome}，无部分写入=${noPartialWrite}`, dbRef);
  addSafe("RET-DATA-01-A6", "页面、API 与只读数据库展示一致", "ui", dataA6 ? "passed" : "failed", `列表含批次=${uiBefore.listContainsBatch}，详情含返送号=${uiBefore.detailContainsReturn}，抽屉已开/含产品=${uiBefore.drawerOpened}/${uiBefore.drawerContainsProduct}，确认前準備中=${uiBefore.preparingVisible}，确认后返送済み=${uiAfter.shippedVisible}，API/DB status=${returnState.status}`, uiBeforeRef);
  ctx.add({ assertion_id: "RET-DATA-01-A6-UI-AFTER", title: "确认后页面显示返送済み", source: "ui", status: uiAfter.shippedVisible ? "passed" : "failed", message: `${uiAfter.textHead.slice(0, 200)}`, evidence_ref: uiAfterRef });
  return { fixtureA, fixtureB, returnId, returnState };
}

async function concurrencyCase() {
  const fixture1 = await ctx.createFixture("CONC-1", { createReturn: false });
  const command = {
    requestId: requestId(),
    receptionIds: [fixture1.receptionId],
    carrier: "yamato",
    shipDate: new Date().toISOString().slice(0, 10),
    boxCount: 1,
    trackingNumbers: [],
  };
  const [createA, createB] = await Promise.all([
    ctx.api("POST", `/prop/return/batches/${fixture1.batchId}/preparations`, command),
    ctx.api("POST", `/prop/return/batches/${fixture1.batchId}/preparations`, command),
  ]);
  const sameCreateResults = createA.code === 200 && createB.code === 200 && Number(createA.data?.returnId) === Number(createB.data?.returnId);
  const returnId = Number(createA.data?.returnId || createB.data?.returnId || 0);
  const createCounts = (await ctx.ro<any>(
    "SELECT (SELECT COUNT(*) FROM prop_return WHERE batch_id=?) returnsCount,(SELECT COUNT(*) FROM prop_return_item WHERE return_id=?) itemsCount,(SELECT COUNT(*) FROM prop_return_request WHERE request_id=?) requestCount",
    [fixture1.batchId, returnId, command.requestId],
  ))[0];

  const fixture2 = await ctx.createFixture("CONC-2", { createReturn: false });
  const commands = [requestId(), requestId()].map((id) => ({
    requestId: id,
    receptionIds: [fixture2.receptionId],
    carrier: "yamato",
    shipDate: new Date().toISOString().slice(0, 10),
    boxCount: 1,
    trackingNumbers: [],
  }));
  const different = await Promise.all([
    ctx.api("POST", `/prop/return/batches/${fixture2.batchId}/preparations`, commands[0]),
    ctx.api("POST", `/prop/return/batches/${fixture2.batchId}/preparations`, commands[1]),
  ]);
  const successes = different.filter((x) => x.code === 200 && x.data?.outcome === "saved");
  const failures = different.filter((x) => x.code === 200 && x.data?.outcome === "rejected");
  const differentCounts = (await ctx.ro<any>(
    "SELECT (SELECT COUNT(*) FROM prop_return WHERE batch_id=?) returnsCount,(SELECT COUNT(*) FROM prop_return_item WHERE reception_id=?) itemsCount,(SELECT COUNT(*) FROM prop_return_request WHERE request_id IN (?,?)) requestCount",
    [fixture2.batchId, fixture2.receptionId, commands[0].requestId, commands[1].requestId],
  ))[0];

  const prep = ctx.value(await ctx.api("GET", `/prop/return-delivery-notes/returns/${returnId}/prepare`), "读取并发确认前准备信息");
  const confirmRequest = requestId();
  const confirmPayload = { requestId: confirmRequest, revision: prep.revision, trackingNumbers: ["AUTO-F4-CONC"] };
  const [confirmA, confirmB] = await Promise.all([
    ctx.api("POST", `/prop/return/${returnId}/confirm`, confirmPayload),
    ctx.api("POST", `/prop/return/${returnId}/confirm`, confirmPayload),
  ]);
  const confirmFileIds = [confirmA.data?.fileId, confirmB.data?.fileId].map(Number);
  const confirmCounts = (await ctx.ro<any>(
    "SELECT (SELECT COUNT(*) FROM prop_return_file WHERE return_id=? AND file_type='mail') mailFiles,(SELECT COUNT(*) FROM prop_return_request WHERE request_id=?) requestCount,(SELECT status FROM prop_return WHERE return_id=?) status",
    [returnId, confirmRequest, returnId],
  ))[0];
  const stateBeforeExtra = (await ctx.ro<any>(
    "SELECT status,revision,confirmed_at,confirmed_by FROM prop_return WHERE return_id=?",
    [returnId],
  ))[0];
  const extraConfirm = await ctx.api("POST", `/prop/return/${returnId}/confirm`, {
    requestId: requestId(),
    revision: prep.revision,
    trackingNumbers: ["AUTO-F4-CONC-2"],
  });
  const stateAfterExtra = (await ctx.ro<any>(
    "SELECT status,revision,confirmed_at,confirmed_by FROM prop_return WHERE return_id=?",
    [returnId],
  ))[0];
  const extraCounts = (await ctx.ro<any>(
    "SELECT (SELECT COUNT(*) FROM prop_return_file WHERE return_id=? AND file_type='mail') mailFiles,(SELECT COUNT(*) FROM prop_return_item WHERE return_id=?) itemsCount",
    [returnId, returnId],
  ))[0];
  const dbRef = await ctx.write("concurrency-snapshots.json", {
    fixture1,
    fixture2,
    createResults: [createA.code, createB.code],
    createCounts,
    differentResults: different.map((x) => ({ code: x.code, msg: x.msg })),
    differentCounts,
    confirmResults: [confirmA.code, confirmB.code],
    confirmFileIds,
    confirmCounts,
    extraConfirmCode: extraConfirm.code,
    stateBeforeExtra,
    stateAfterExtra,
    extraCounts,
  });
  const concurrencyRef = `evidence/f4/${ctx.caseId}/concurrency-snapshots.json`;
  const A1 = sameCreateResults && createCounts.returnsCount === 1 && createCounts.itemsCount === 1 && createCounts.requestCount === 1;
  const A2 = successes.length === 1 && failures.length === 1 && differentCounts.returnsCount === 1 && differentCounts.itemsCount === 1;
  const A3 = confirmA.code === 200 && confirmB.code === 200 && confirmFileIds[0] === confirmFileIds[1] && confirmCounts.mailFiles === 1 && confirmCounts.requestCount === 1;
  const A4 = extraConfirm.code === 200 && extraConfirm.data?.outcome === "already_shipped" && stateAfterExtra.status === "shipped" && Number(stateAfterExtra.revision) === Number(stateBeforeExtra.revision) && extraCounts.mailFiles === 1;
  ctx.add({ assertion_id: "RET-IDEMPOTENCY-01-A1", title: "同一创建请求并发重放只产生一条返送", source: "concurrency", status: A1 ? "passed" : "failed", message: `并发 code=${createA.code}/${createB.code}，returnId=${createA.data?.returnId}/${createB.data?.returnId}，计数=${JSON.stringify(createCounts)}`, evidence_ref: concurrencyRef });
  ctx.add({ assertion_id: "RET-IDEMPOTENCY-01-A2", title: "不同创建请求并发争用同一受付只有一个成功且无部分写入", source: "concurrency", status: A2 ? "passed" : "failed", message: `并发 code/outcome=${different.map((x) => `${x.code}/${x.data?.outcome}`).join("、")}，计数=${JSON.stringify(differentCounts)}`, evidence_ref: concurrencyRef });
  ctx.add({ assertion_id: "RET-IDEMPOTENCY-01-A3", title: "同一确认请求并发重放只产生一个文件和一次确认", source: "concurrency", status: A3 ? "passed" : "failed", message: `并发 code=${confirmA.code}/${confirmB.code}，fileId=${confirmFileIds.join("/")}，计数=${JSON.stringify(confirmCounts)}`, evidence_ref: concurrencyRef });
  ctx.add({ assertion_id: "RET-IDEMPOTENCY-01-A4", title: "确认后不同请求不能再次确认或追加文件", source: "api", status: A4 ? "passed" : "failed", message: `新请求 code/outcome=${extraConfirm.code}/${extraConfirm.data?.outcome}，revision ${stateBeforeExtra.revision}->${stateAfterExtra.revision}，文件=${extraCounts.mailFiles}`, evidence_ref: dbRef });
  ctx.add({ assertion_id: "RET-STATE-01-A2", title: "重复确认不新增返送记录和明细", source: "db", status: A3 ? "passed" : "failed", message: `并发确认后 mailFiles=${confirmCounts.mailFiles}，状态=${confirmCounts.status}`, evidence_ref: dbRef });
  return { returnId, createCounts, differentCounts, confirmCounts };
}

let status: "passed" | "failed" | "blocked_or_failed" = "failed";
let detail: any = null;
try {
  await ctx.init();
  detail = ctx.caseId === "RET-L5-001" ? await concurrencyCase() : await flowCase();
  status = ctx.assertions.every((item) => item.status === "passed") ? "passed" : "failed";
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