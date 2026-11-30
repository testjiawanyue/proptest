import { chromium } from "playwright";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
const base = process.env.APP_BASE_URL || "http://127.0.0.1:8091";
const out = process.env.QF4_EVIDENCE_DIR || path.resolve("reports/order-f4");
await mkdir(out, { recursive: true });
async function loginAs(browser:any, user:string, pass:string, tag:string) {
  const ctx = await browser.newContext({ baseURL: base, locale: "zh-CN" });
  await ctx.tracing.start({ screenshots:true, snapshots:true });
  const page = await ctx.newPage();
  await page.goto("/login");
  await page.getByPlaceholder(/账号|用户名|user|アカウント/i).first().fill(user);
  await page.getByPlaceholder(/密码|password|パスワード/i).first().fill(pass);
  await page.getByRole("button", { name: /登\s*录|登录|login|ログイン/i }).first().click();
  await page.waitForURL((u)=>!u.pathname.includes("/login"), { timeout: 20000 });
  await page.waitForTimeout(1500);
  const body = await page.locator("body").innerText();
  await page.screenshot({ path: path.join(out, `${tag}-home.png`), fullPage:true });
  const home={url:page.url(),menuOrder:/订单|注文/.test(body),ordersMenu:/订单管理|订单列表|注文一覧/.test(body),bodyPrefix:body.replace(/\s+/g," ").slice(0,800)};
  await page.goto("/orders/index");
  await page.waitForTimeout(2000);
  await page.screenshot({ path: path.join(out, `${tag}-orders.png`), fullPage:true });
  const result={home,orders:{url:page.url(),rows:await page.locator("tr.ant-table-row").count(),table:await page.locator(".ant-table").count(),empty:await page.locator(".ant-empty").count(),bodyPrefix:(await page.locator("body").innerText()).replace(/\s+/g," ").slice(0,800)}};
  await ctx.tracing.stop({path:path.join(out,`${tag}.zip`)});
  await ctx.close();
  return result;
}
const browser=await chromium.launch({headless:true});
try{
 const admin=await loginAs(browser,"admin","admin123","admin");
 const admin1=await loginAs(browser,"admin1","admin123","admin1");
 const result={capturedAt:new Date().toISOString(),base,admin,admin1};
 await writeFile(path.join(out,"ui-probe.json"),JSON.stringify(result,null,2));
 console.log(JSON.stringify(result,null,2));
}finally{await browser.close();}
