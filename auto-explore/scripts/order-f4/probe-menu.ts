import { chromium } from "playwright";
const base="http://127.0.0.1:8091"; const browser=await chromium.launch({headless:true});
for(const [u,p] of [["admin","admin123"],["admin1","admin123"]]){
 const ctx=await browser.newContext({baseURL:base}); const page=await ctx.newPage(); await page.goto('/login');
 await page.getByPlaceholder(/账号|用户名|user|アカウント/i).first().fill(u); await page.getByPlaceholder(/密码|password|パスワード/i).first().fill(p);
 await page.getByRole('button',{name:/登\s*录|登录|login|ログイン/i}).first().click(); await page.waitForURL(x=>!x.pathname.includes('/login')); await page.waitForTimeout(1000);
 const anchors=await page.locator('a').evaluateAll(xs=>xs.map(x=>({text:(x.textContent||'').trim().slice(0,40),href:x.getAttribute('href')})).filter(x=>x.href?.includes('order')||x.text.includes('订单')||x.text.includes('注文')));
 const menus=await page.locator('.ant-menu, .sidebar-container, .topbar, header').evaluateAll(xs=>xs.map(x=>({cls:x.className,text:(x.textContent||'').replace(/\s+/g,' ').trim().slice(0,500)})).slice(0,20));
 console.log(u,JSON.stringify({anchors,menus},null,2)); await ctx.close();
}
await browser.close();
