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

// A freshly uploaded take can already be on HLS by the time the review
// opens. Test source-clock cues on the original. ink.test.mjs independently
// checks the HLS-to-source handoff against the numbers in the video frames.
export async function seekReviewSource(page, seconds) {
  await page.waitForFunction(
    () => document.querySelector(".screen video")?.duration > 0,
  );
  const quality = page.locator(".monitorA").getByLabel("播放清晰度");
  if (await quality.count()) {
    const [asset] = await quality.selectOption({ label: "原片" });
    await page.waitForFunction((id) => {
      const v = document.querySelector(".screen video");
      return (
        v?.currentSrc.endsWith("/assets/" + id) &&
        v.readyState >= 1 &&
        !v.seeking
      );
    }, asset);
  }
  await page.locator(".screen video").evaluate((v, t) => {
    v.currentTime = t;
  }, seconds);
  await page.waitForFunction((t) => {
    const v = document.querySelector(".screen video");
    return v?.paused && !v.seeking && Math.abs(v.currentTime - t) < 0.001;
  }, seconds);
}
