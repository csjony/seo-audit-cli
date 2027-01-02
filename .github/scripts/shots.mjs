// Opens the published report in a real browser: it must render with no script errors, and
// an issue must list its pages, and the filter must narrow the page list. Saves screenshots for the README.
//   node shots.mjs <site url> <out dir>
import { chromium } from "playwright";
import axe from "axe-core";

const [base, out] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await (await browser.newContext({ viewport: { width: 1280, height: 900 } })).newPage();
const errors = [];
/** Fails on accessibility faults, and on a page wider than its window. */
const audit = async (p, name) => {
  await p.evaluate(axe.source);
  const { violations } = await p.evaluate(() => window.axe.run({ resultTypes: ["violations"] }));
  for (const v of violations) errors.push(`${name}: ${v.id} at ${v.nodes.map((n) => n.target).join(", ")}`);
  const over = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  if (over > 0) errors.push(`${name}: ${over}px wider than the window`);
};
page.on("pageerror", (e) => errors.push(e.message));
await page.goto(base);
await page.locator(".issue").first().waitFor();
await page.evaluate(() => document.fonts.ready);
await page.screenshot({ path: `${out}/report.png` });
await audit(page, "demo");
await page.locator('.issue[data-code="broken_link"]').click();
const listed = await page.locator("#panel li").count();
if (listed !== 2) throw new Error(`the broken link issue lists ${listed} pages, not 2`);
await page.locator("#fix-h").evaluate((e) => window.scrollTo(0, e.getBoundingClientRect().top + scrollY - 24));
await page.screenshot({ path: `${out}/issue.png` });
await page.locator("#panel .pagelink").first().click();
await page.locator("dialog[open]").waitFor();
await page.screenshot({ path: `${out}/page.png` });
await audit(page, "one page");
await page.locator(".close").click();
const all = await page.locator("#pages tr").count();
await page.locator("#filter").fill("blog");
const filtered = await page.locator("#pages tr").count();
if (!(filtered > 0 && filtered < all)) throw new Error(`the filter showed ${filtered} of ${all} pages`);
// The report file itself, as a client would open it.
await page.goto(new URL("report.html", base).href);
await page.locator(".issue").first().waitFor();
await audit(page, "report");
await page.setViewportSize({ width: 390, height: 844 });
await audit(page, "report on a phone");
await page.goto(base);
await page.locator(".issue").first().waitFor();
await audit(page, "demo on a phone");
await page.screenshot({ path: `${out}/phone.png` });
await browser.close();
if (errors.length) throw new Error(errors.join("\n"));
console.log(`report checked: ${all} pages, ${filtered} about the blog`);
