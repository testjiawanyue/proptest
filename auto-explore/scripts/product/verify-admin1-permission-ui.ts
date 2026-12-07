/**
 * admin1 权限回收后的前端表现取证（PRD-AUTH-01 的 ui 证据）。
 * 只做只读观察：登录 admin1，记录侧边栏菜单与直接访问产品页的结果，不修改任何数据。
 */
import { chromium } from "playwright";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

const OUT = process.argv[2];
if (!OUT) {
  console.error("usage: tsx verify-admin1-permission-ui.ts <out-dir>");
  process.exit(2);
}
const BASE = "http://localhost:8090";
const API = `${BASE}/dev-api`;
const PASSWORD = process.env.APP_LOGIN_PASSWORD || "admin123";

async function login(username: string): Promise<string> {
  const r = await fetch(`${API}/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password: PASSWORD }),
  });
  const body = (await r.json()) as { token?: string; code?: number };
  if (!body.token) throw new Error(`login failed for ${username}: ${body.code}`);
  return body.token;
}

function save(name: string, value: unknown) {
  const p = join(OUT, name);
  mkdirSync(dirname(p), { recursive: true });
  writeFileSync(p, JSON.stringify(value, null, 2), "utf-8");
}

async function main() {
  const token = await login("admin1");
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await ctx.addCookies([{ name: "Admin-Token", value: token, domain: "localhost", path: "/" }]);
  const page = await ctx.newPage();

  await page.goto(`${BASE}/`, { waitUntil: "networkidle" });
  await page.waitForTimeout(2500);
  const landingUrl = page.url();
  const menus = await page.$$eval(".el-menu .el-sub-menu__title, .el-menu .el-menu-item", (nodes) =>
    nodes.map((n) => (n.textContent || "").replace(/\s+/g, " ").trim()).filter(Boolean),
  );
  const hasProductMenu = menus.some((m) => m.includes("製品") || m.includes("产品"));
  await page.screenshot({ path: join(OUT, "admin1-sidebar.png"), fullPage: false });

  await page.goto(`${BASE}/products/list?mode=general`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2500);
  const bodyText = (await page.locator("body").innerText()).replace(/\s+/g, " ").slice(0, 400);
  const url = page.url();
  await page.screenshot({ path: join(OUT, "admin1-product-route.png"), fullPage: false });

  save("admin1-permission-ui.json", {
    capturedAt: new Date().toISOString(),
    user: "admin1",
    landingUrl,
    menus,
    hasProductMenu,
    directRoute: { url, bodyExcerpt: bodyText },
    verdict: {
      sidebarWithoutProduct: !hasProductMenu,
      directRouteBlocked: !/product-list|製品一覧/.test(bodyText) || url.includes("login"),
    },
  });
  await browser.close();
  console.log(JSON.stringify({ menus, hasProductMenu, url }, null, 2));
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
