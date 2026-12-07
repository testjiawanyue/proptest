import path from "node:path";
import { mkdir, writeFile } from "node:fs/promises";
import { chromium } from "playwright";
import { ReturnF4Context, must, requestId } from "./return-f4-utils.js";

const ctx = new ReturnF4Context();
const expected = [
  ["RET-AUTH-01-A1", "未登录不返回返送正文", "permission"],
  ["RET-AUTH-01-A2", "admin 具有返送菜单、列表、准备、确认与文件下载权限", "permission"],
  ["RET-AUTH-01-A3", "admin1 菜单和直接路由不可用", "ui"],
  ["RET-AUTH-01-A4", "admin1 列表、准备、确认与文件下载均被拒绝", "api"],
  ["RET-AUTH-01-A5", "前端不可见不能替代后端权限校验", "api"],
  ["RET-AUTH-01-A6", "被拒绝请求不产生数据库或文件副作用", "db"],
  ["RET-DIRECT-ACCESS-01-A1", "无返送菜单账号访问直接路由不显示返送正文", "ui"],
  ["RET-DIRECT-ACCESS-01-A2", "直接访问受保护接口返回 403 而非业务数据", "api"],
  ["RET-DIRECT-ACCESS-01-A3", "拒绝下载不泄漏 PDF/XLSX 文件内容", "file"],
  ["RET-DIRECT-ACCESS-01-A4", "确认直接请求返回 403 且不新增记录", "api"],
];

type Counts = Record<string, number>;

function add(id: string, title: string, source: string, passed: boolean, message: string, evidenceRef: string) {
  ctx.add({ assertion_id: id, title, source, status: passed ? "passed" : "failed", message, evidence_ref: evidenceRef });
}

async function binary(endpoint: string, token: string) {
  const response = await fetch(`${ctx.apiBase}${endpoint}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  const bytes = Buffer.from(await response.arrayBuffer());
  return {
    status: response.status,
    contentType: response.headers.get("content-type") || "",
    contentDisposition: response.headers.get("content-disposition") || "",
    bytes: bytes.length,
    pdfMagic: bytes.subarray(0, 4).toString("ascii") === "%PDF",
    xlsxMagic: bytes.subarray(0, 2).toString("ascii") === "PK",
    bodyExcerpt: bytes.subarray(0, 300).toString("utf8").replace(/\s+/g, " "),
    bodyCode: (() => {
      try { return Number(JSON.parse(bytes.toString("utf8")).code ?? -1); }
      catch { return -1; }
    })(),
  };
}

async function counts(): Promise<Counts> {
  return (await ctx.ro<Counts>(`SELECT
    (SELECT COUNT(*) FROM prop_return) returnsCount,
    (SELECT COUNT(*) FROM prop_return_item) itemsCount,
    (SELECT COUNT(*) FROM prop_return_file) filesCount,
    (SELECT COUNT(*) FROM prop_return_request) requestsCount`))[0];
}

function denied(result: { status: number; code: number }, code: number) {
  return result.status === code || (result.status === 200 && result.code === code);
}

function deniedBinary(result: { status: number; bodyCode: number }, code: number) {
  return result.status === code || (result.status === 200 && result.bodyCode === code);
}

async function captureUi(token: string, user: string, landingFile: string, directFile: string) {
  const uiDir = path.join(ctx.outDir, "ui");
  await mkdir(uiDir, { recursive: true });
  const browser = await chromium.launch({ headless: (process.env.HEADLESS || "true") === "true" });
  const browserContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  await browserContext.addCookies([{ name: "Admin-Token", value: token, domain: "localhost", path: "/" }]);
  await browserContext.tracing.start({ screenshots: true, snapshots: true, sources: true });
  const page = await browserContext.newPage();
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text().slice(0, 500));
  });
  try {
    await page.goto(`${ctx.baseUrl}/`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(3000);
    const landingUrl = page.url();
    const menuText = await page.locator(".ant-menu-item,.ant-menu-submenu-title,.el-menu-item,.el-submenu__title").allInnerTexts();
    const landingText = (await page.locator("body").innerText()).replace(/\s+/g, " ");
    const inspectionMenu = page.locator(".ant-menu-submenu-title,.el-submenu__title").filter({ hasText: /点検管理/ }).first();
    if (await inspectionMenu.count()) {
      await inspectionMenu.click();
      await page.waitForTimeout(1200);
    }
    const expandedMenuText = await page.locator(".ant-menu-item,.ant-menu-submenu-title,.el-menu-item,.el-submenu__title").allInnerTexts();
    await page.screenshot({ path: path.join(uiDir, landingFile), fullPage: false });

    await page.goto(`${ctx.baseUrl}/periodic-inspection/returns`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(3000);
    const directUrl = page.url();
    const directText = (await page.locator("body").innerText()).replace(/\s+/g, " ");
    await page.screenshot({ path: path.join(uiDir, directFile), fullPage: false });

    const result = {
      capturedAt: new Date().toISOString(),
      user,
      landingUrl,
      menuText: expandedMenuText,
      landingTextHead: landingText.slice(0, 1200),
      directUrl,
      directTextHead: directText.slice(0, 1800),
      hasReturnMenuText: expandedMenuText.some((text) => /返送管理|返送送り状/.test(text)),
      directShowsReturnBody: /返送対象製品|返送管理/.test(directText) && directUrl.includes("/periodic-inspection/returns"),
      consoleErrors,
    };
    await browserContext.tracing.stop({ path: path.join(uiDir, directFile.replace(/\.png$/, "-trace.zip")) });
    return result;
  } catch (error) {
    await browserContext.tracing.stop({ path: path.join(uiDir, directFile.replace(/\.png$/, "-trace.zip")) }).catch(() => undefined);
    throw error;
  } finally {
    await browser.close();
  }
}

let status: "passed" | "failed" | "blocked_or_failed" = "failed";
let detail: any = null;

try {
  await ctx.init();
  const restrictedUser = process.env.QF_USER_NO_PERMISSION || "admin1";
  const restrictedPassword = process.env.QF_PASSWORD_NO_PERMISSION || ctx.adminPassword;
  ctx.restrictedToken = await ctx.login(restrictedUser, restrictedPassword);

  const fixture = await ctx.createFixture("PERM", { createReturn: true });
  const sheetRows = await ctx.ro<any>("SELECT status,revision,carrier FROM prop_return WHERE return_id=?", [fixture.returnId]);
  must(sheetRows.length === 1, "权限夹具返送不存在");
  const revision = Number(sheetRows[0].revision);
  const confirmRequest = requestId();
  const confirmed = ctx.value(await ctx.api("POST", `/prop/return/${fixture.returnId}/confirm`, {
    requestId: confirmRequest,
    revision,
    trackingNumbers: ["AUTO-PERM-TRACK-1"],
  }), "admin 确认返送");
  must(confirmed.outcome === "saved", "admin 确认返送未成功");

  const notePrepare = ctx.value(await ctx.api("GET", `/prop/return-delivery-notes/returns/${fixture.returnId}/prepare`), "admin 准备納品書");
  const note = ctx.value(await ctx.api("POST", `/prop/return-delivery-notes/returns/${fixture.returnId}`, {
    requestId: requestId(),
    revision: notePrepare.revision,
    sourceToken: notePrepare.sourceToken,
    issueDate: new Date().toISOString().slice(0, 10),
    overrides: {},
  }), "admin 生成納品書");

  const waybillPrepare = ctx.value(await ctx.api("GET", `/prop/return/${fixture.returnId}/waybill-source`), "admin 准备面单");
  const waybill = ctx.value(await ctx.api("POST", `/prop/return/${fixture.returnId}/waybill-versions`, {
    requestId: requestId(),
    carrier: "yamato",
    issueDate: waybillPrepare.issueDate,
    members: [{
      returnId: fixture.returnId,
      returnNo: fixture.returnNo,
      revision: waybillPrepare.revision,
      sourceToken: waybillPrepare.sourceToken,
      copies: 1,
      edits: {},
    }],
  }), "admin 生成面单");
  const waybillFile = waybill.members?.[0]?.fileId;
  must(note.fileId && waybillFile && waybill.requestId, "生成文件身份不完整");

  const adminBatchList = await ctx.api("GET", "/prop/return/batches?pageNum=1&pageSize=20");
  const adminPrepare = await ctx.api("GET", `/prop/return-delivery-notes/returns/${fixture.returnId}/prepare`);
  const adminRouters = await ctx.api("GET", "/getRouters");
  const adminPdf = await binary(`/prop/return-delivery-notes/returns/${fixture.returnId}/versions/${note.fileId}/pdf`, ctx.adminToken);
  const adminXlsx = await binary(`/prop/return/waybills/requests/${waybill.requestId}/workbook`, ctx.adminToken);

  const noAuthList = await ctx.api("GET", "/prop/return/batches?pageNum=1&pageSize=20", undefined, "");
  const noAuthPrepare = await ctx.api("GET", `/prop/return-delivery-notes/returns/${fixture.returnId}/prepare`, undefined, "");
  const noAuthPdf = await binary(`/prop/return-delivery-notes/returns/${fixture.returnId}/versions/${note.fileId}/pdf`, "");

  const restrictedRouters = await ctx.api("GET", "/getRouters", undefined, ctx.restrictedToken);
  const restrictedBatchList = await ctx.api("GET", "/prop/return/batches?pageNum=1&pageSize=20", undefined, ctx.restrictedToken);
  const restrictedPrepare = await ctx.api("GET", `/prop/return-delivery-notes/returns/${fixture.returnId}/prepare`, undefined, ctx.restrictedToken);
  const restrictedConfirm = await ctx.api("POST", `/prop/return/${fixture.returnId}/confirm`, {
    requestId: requestId(),
    revision: waybillPrepare.revision,
    trackingNumbers: ["AUTO-PERM-DENIED"],
  }, ctx.restrictedToken);
  const restrictedPdf = await binary(`/prop/return-delivery-notes/returns/${fixture.returnId}/versions/${note.fileId}/pdf`, ctx.restrictedToken);
  const restrictedXlsx = await binary(`/prop/return/waybills/requests/${waybill.requestId}/workbook`, ctx.restrictedToken);

  const beforeDenied = await counts();
  const deniedReplay = await ctx.api("POST", `/prop/return/${fixture.returnId}/confirm`, {
    requestId: requestId(),
    revision: waybillPrepare.revision,
    trackingNumbers: ["AUTO-PERM-DENIED-2"],
  }, ctx.restrictedToken);
  const afterDenied = await counts();
  const noSideEffects = JSON.stringify(beforeDenied) === JSON.stringify(afterDenied)
    && denied(deniedReplay, 403);

  const adminUi = await captureUi(ctx.adminToken, "admin", "admin-return-menu.png", "admin-return-route.png");
  const restrictedUi = await captureUi(ctx.restrictedToken, restrictedUser, "admin1-menu.png", "admin1-direct-route.png");
  const adminUiRef = await ctx.write("ui/admin-permission-ui.json", adminUi);
  const restrictedUiRef = await ctx.write("ui/admin1-permission-ui.json", restrictedUi);
  const dbRef = await ctx.write("permission-snapshots.json", {
    fixture,
    noteFileId: note.fileId,
    waybillFileId: waybillFile,
    waybillRequestId: waybill.requestId,
    admin: {
      batchList: { status: adminBatchList.status, code: adminBatchList.code, total: adminBatchList.data?.total },
      prepare: { status: adminPrepare.status, code: adminPrepare.code },
      routersHasReturn: /prop\/return|PropReturn/.test(JSON.stringify(adminRouters.data)),
      pdf: adminPdf,
      xlsx: adminXlsx,
      ui: adminUi,
    },
    noAuth: { list: noAuthList, prepare: noAuthPrepare, pdf: noAuthPdf },
    restricted: {
      user: restrictedUser,
      routers: restrictedRouters,
      routersHasReturn: /prop\/return|PropReturn/.test(JSON.stringify(restrictedRouters.data)),
      list: { status: restrictedBatchList.status, code: restrictedBatchList.code },
      prepare: { status: restrictedPrepare.status, code: restrictedPrepare.code },
      confirm: { status: restrictedConfirm.status, code: restrictedConfirm.code },
      pdf: restrictedPdf,
      xlsx: restrictedXlsx,
      ui: restrictedUi,
    },
    counts: { beforeDenied, afterDenied },
    noSideEffects,
  });
  const dbRefPath = `evidence/f4/${ctx.caseId}/permission-snapshots.json`;

  const a1 = denied(noAuthList, 401) && denied(noAuthPrepare, 401) && deniedBinary(noAuthPdf, 401);
  const a2 = adminBatchList.code === 200 && adminPrepare.code === 200 && adminPdf.status === 200
    && adminPdf.pdfMagic && adminXlsx.status === 200 && adminXlsx.xlsxMagic
    && /prop\/return|PropReturn/.test(JSON.stringify(adminRouters.data)) && adminUi.hasReturnMenuText;
  const a3 = !restrictedUi.hasReturnMenuText && !restrictedUi.directShowsReturnBody;
  const a4 = denied(restrictedBatchList, 403) && denied(restrictedPrepare, 403)
    && denied(restrictedConfirm, 403) && deniedBinary(restrictedPdf, 403) && deniedBinary(restrictedXlsx, 403);
  const a5 = a4 && !/prop\/return|PropReturn/.test(JSON.stringify(restrictedRouters.data));
  const a6 = noSideEffects;
  const direct1 = !restrictedUi.directShowsReturnBody;
  const direct2 = denied(restrictedPrepare, 403) && denied(restrictedBatchList, 403);
  const direct3 = deniedBinary(restrictedPdf, 403) && deniedBinary(restrictedXlsx, 403)
    && !restrictedPdf.pdfMagic && !restrictedXlsx.xlsxMagic;
  const direct4 = denied(restrictedConfirm, 403) && noSideEffects;

  add("RET-AUTH-01-A1", "未登录不返回返送正文", "permission", a1, `列表/准备/PDF HTTP=${noAuthList.status}/${noAuthPrepare.status}/${noAuthPdf.status}，业务 code=${noAuthList.code}/${noAuthPrepare.code}/${noAuthPdf.bodyCode}`, dbRefPath);
  add("RET-AUTH-01-A2", "admin 具有返送菜单、列表、准备、确认与文件下载权限", "permission", a2, `菜单=${adminUi.hasReturnMenuText}，列表/准备=${adminBatchList.code}/${adminPrepare.code}，PDF/XLSX=${adminPdf.status}/${adminPdf.bytes}B、${adminXlsx.status}/${adminXlsx.bytes}B`, adminUiRef);
  add("RET-AUTH-01-A3", "admin1 菜单和直接路由不可用", "ui", a3, `菜单可见=${restrictedUi.hasReturnMenuText}，直接路由显示返送正文=${restrictedUi.directShowsReturnBody}，URL=${restrictedUi.directUrl}`, restrictedUiRef);
  add("RET-AUTH-01-A4", "admin1 列表、准备、确认与文件下载均被拒绝", "api", a4, `列表/准备/确认 HTTP=${restrictedBatchList.status}/${restrictedPrepare.status}/${restrictedConfirm.status}，业务 code=${restrictedBatchList.code}/${restrictedPrepare.code}/${restrictedConfirm.code}；PDF/XLSX business code=${restrictedPdf.bodyCode}/${restrictedXlsx.bodyCode}`, dbRefPath);
  add("RET-AUTH-01-A5", "前端不可见不能替代后端权限校验", "api", a5, `getRouters 含返送=${/prop\/return|PropReturn/.test(JSON.stringify(restrictedRouters.data))}，接口拒绝=${a4}`, dbRefPath);
  add("RET-AUTH-01-A6", "被拒绝请求不产生数据库或文件副作用", "db", a6, `拒绝前=${JSON.stringify(beforeDenied)}，拒绝后=${JSON.stringify(afterDenied)}，重复确认 HTTP/code=${deniedReplay.status}/${deniedReplay.code}`, dbRefPath);
  add("RET-DIRECT-ACCESS-01-A1", "无返送菜单账号访问直接路由不显示返送正文", "ui", direct1, `URL=${restrictedUi.directUrl}，正文=${restrictedUi.directTextHead.slice(0, 250)}`, restrictedUiRef);
  add("RET-DIRECT-ACCESS-01-A2", "直接访问受保护接口返回 403 而非业务数据", "api", direct2, `列表/准备 HTTP=${restrictedBatchList.status}/${restrictedPrepare.status}，业务 code=${restrictedBatchList.code}/${restrictedPrepare.code}`, dbRefPath);
  add("RET-DIRECT-ACCESS-01-A3", "拒绝下载不泄漏 PDF/XLSX 文件内容", "file", direct3, `PDF/XLSX HTTP=${restrictedPdf.status}/${restrictedXlsx.status}，业务 code=${restrictedPdf.bodyCode}/${restrictedXlsx.bodyCode}，magic=${restrictedPdf.pdfMagic}/${restrictedXlsx.xlsxMagic}，响应=${restrictedPdf.bodyExcerpt.slice(0, 120)}`, dbRefPath);
  add("RET-DIRECT-ACCESS-01-A4", "确认直接请求返回 403 且不新增记录", "api", direct4, `confirm HTTP/code=${restrictedConfirm.status}/${restrictedConfirm.code}，拒绝前=${JSON.stringify(beforeDenied)}，拒绝后=${JSON.stringify(afterDenied)}`, dbRefPath);

  status = ctx.assertions.every((item) => item.status === "passed") ? "passed" : "failed";
  detail = { fixture, noteFileId: note.fileId, waybillFileId: waybillFile, waybillRequestId: waybill.requestId, counts: { beforeDenied, afterDenied } };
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