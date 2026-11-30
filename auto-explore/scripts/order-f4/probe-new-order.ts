import { chromium } from "playwright";
import { mkdirSync, writeFileSync } from "node:fs";
const out = "E:/proptest/qualityflow/runs/ORDER-F4-REAL-001/20261126-114111-00a6df7-01/evidence/f4-real/ui/admin";
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ headless: true });
const ctx = await browser.newContext({ baseURL: "http://127.0.0.1:8091", locale: "zh-CN" });
const page = await ctx.newPage();
const responses: any[] = [];
page.on("response", async (r) => {
  if (!r.url().includes("/dev-api/")) return;
  let body = "";
  try { body = (await r.text()).slice(0, 2000); } catch {}
  responses.push({ status: r.status(), method: r.request().method(), url: r.url(), body });
});
await page.goto("/login");
await page.getByPlaceholder(/账号|用户名|user|アカウント/i).first().fill("admin");
await page.getByPlaceholder(/密码|password|パスワード/i).first().fill("admin123");
await page.getByRole("button", { name: /登\s*录|登录|login|ログイン/i }).first().click();
await page.waitForURL((u) => !u.pathname.includes("/login"));
await page.waitForTimeout(1500);
await page.goto("/orders/index");
await page.locator(".order-page").waitFor({ state: "visible", timeout: 20000 });
await page.locator(".order-page .toolbar button", { hasText: "注文を作成" }).first().click();
await page.locator("#orderForm_ordering").waitFor({ state: "visible", timeout: 20000 });
await page.locator(".customer-type-field .ant-radio-button-wrapper", { hasText: /^非代理$/ }).click();
await page.waitForFunction(() => !(document.querySelector("#orderForm_ordering") as HTMLButtonElement | null)?.disabled, undefined, { timeout: 10000 });
await page.locator("#orderForm_ordering").click();
const modal = page.locator(".ant-modal:visible").filter({ has: page.locator(".order-selector") }).last();
await modal.waitFor({ state: "visible", timeout: 15000 });
await page.waitForTimeout(1000);
const before = {
  text: (await modal.innerText()).replace(/\s+/g, " ").slice(0, 4000),
  inputs: await modal.locator("input").evaluateAll((xs) => xs.map((x) => ({ placeholder: (x as HTMLInputElement).placeholder, value: (x as HTMLInputElement).value }))),
  treeTitles: await modal.locator(".tree-title").allInnerTexts().catch(() => []),
  nodes: await modal.locator(".ant-tree-node-content-wrapper").allInnerTexts().catch(() => []),
  buttons: await modal.locator("button").allInnerTexts().catch(() => []),
};
const input = modal.getByPlaceholder("会社名・支店／現場名・顧客番号で検索");
await input.fill("公司名称1");
await input.press("Enter");
await page.waitForTimeout(2000);
const afterEnter = {
  text: (await modal.innerText()).replace(/\s+/g, " ").slice(0, 4000),
  treeTitles: await modal.locator(".tree-title").allInnerTexts().catch(() => []),
  nodes: await modal.locator(".ant-tree-node-content-wrapper").allInnerTexts().catch(() => []),
  buttons: await modal.locator("button").allInnerTexts().catch(() => []),
};
await page.screenshot({ path: out + "/party-modal-probe.png", fullPage: true });
writeFileSync(out + "/party-modal-probe.json", JSON.stringify({ before, afterEnter, responses }, null, 2), "utf8");
console.log(JSON.stringify({ before, afterEnter, responses: responses.filter((x) => x.url.includes("customer") || x.url.includes("order/product-names")) }, null, 2));
await ctx.close();
await browser.close();
