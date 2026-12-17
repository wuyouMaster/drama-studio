import { readFileSync, existsSync } from "node:fs";
import { chromium } from "playwright";
export const root = process.env.V10_ROOT;
const fixture = new URL("../../.local/v10-tests.json", import.meta.url);
export const sample =
  root && existsSync(fixture)
    ? JSON.parse(readFileSync(fixture, "utf8"))
    : null;
export const base = process.env.WEB_URL || "http://127.0.0.1:5186/";
export const launch = async () => {
  const browser = await chromium.launch({
    executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
  });

  const newPage = browser.newPage.bind(browser);
  browser.newPage = async (options) => {
    const p = await newPage(options);
    if (process.env.TEST_COOKIE)
      await p
        .context()
        .addCookies([
          { name: "studio_session", value: process.env.TEST_COOKIE, url: base },
        ]);
    return p;
  };
  return browser;
};
