// Opens the published report in a real browser: it must render with no script errors, and
// an issue must list its pages, and the filter must narrow the page list. Saves screenshots for the README.
//   node shots.mjs <site url> <out dir>
import { chromium } from "playwright";

const [base, out] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
await page.goto(base);
await page.locator(".issue").first().waitFor();
await page.evaluate(() => document.fonts.ready);
await page.screenshot({ path: `${out}/report.png` });
await page.locator('.issue[data-code="broken_link"]').click();
const listed = await page.locator("#panel li").count();
if (listed !== 2) throw new Error(`the broken link issue lists ${listed} pages, not 2`);
await page.locator("#fix-h").evaluate((e) => window.scrollTo(0, e.getBoundingClientRect().top + scrollY - 24));
await page.screenshot({ path: `${out}/issue.png` });
await page.locator("#panel .pagelink").first().click();
await page.locator("dialog[open]").waitFor();
await page.screenshot({ path: `${out}/page.png` });
await page.locator(".close").click();
const all = await page.locator("#pages tr").count();
await page.locator("#filter").fill("blog");
const filtered = await page.locator("#pages tr").count();
if (!(filtered > 0 && filtered < all)) throw new Error(`the filter showed ${filtered} of ${all} pages`);
// The report file itself, as a client would open it.
await page.goto(new URL("report.html", base).href);
await page.locator(".issue").first().waitFor();
await browser.close();
if (errors.length) throw new Error(errors.join("\n"));
console.log(`report checked: ${all} pages, ${filtered} about the blog`);
