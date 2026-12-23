// Opens the published report in a real browser: it must render with no script errors, and
// filtering by an issue must narrow the page list. Saves screenshots for the README.
//   node shots.mjs <site url> <out dir>
import { chromium } from "playwright";

const [base, out] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
await page.goto(new URL("report.html", base).href);
await page.locator("tr.row").first().waitFor();
const all = await page.locator("tr.row").count();
await page.screenshot({ path: `${out}/report.png` });
await page.locator('.issue[data-code="broken_link"]').click();
const filtered = await page.locator("tr.row").count();
if (!(filtered > 0 && filtered < all)) throw new Error(`filter showed ${filtered} of ${all} pages`);
await page.locator("tr.row").first().click();
await page.locator("tr.detail").waitFor();
await page.locator("tr.detail").scrollIntoViewIfNeeded();
await page.screenshot({ path: `${out}/report-page.png` });
await browser.close();
if (errors.length) throw new Error(errors.join("\n"));
console.log(`report checked: ${all} pages, ${filtered} with broken links`);
