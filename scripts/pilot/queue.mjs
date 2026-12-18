// Called from load.py with a temporary frontend build and a synthetic session.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(
  new URL("../../frontend/package.json", import.meta.url),
);
const { chromium } = require("playwright");
const { build, preview } = await import(require.resolve("vite"));
const { token, port, sid, vid, outDir } = JSON.parse(readFileSync(0, "utf8"));
assert(Number.isInteger(port) && port > 0 && port < 65536);
const config = {
  envFile: false,
  configFile: false,
  logLevel: "error",
  build: { outDir, emptyOutDir: false },
};
await build(config);
const server = await preview({
  ...config,
  preview: {
    host: "127.0.0.1",
    port: 0,
    proxy: { "/api": { target: "http://127.0.0.1:" + port } },
  },
});
const base = server.resolvedUrls.local[0];
const browser = await chromium.launch({
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
});
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 934 },
  });
  page.setDefaultTimeout(10000);
  const issues = [];
  page.on("pageerror", (err) => issues.push(err.message));
  page.on("response", (r) => {
    if (r.status() >= 400) issues.push([r.status(), new URL(r.url()).pathname]);
  });
  await page
    .context()
    .addCookies([{ name: "studio_session", value: token, url: base }]);
  const queue = page.locator(".queueItems button");
  const ready = async (code) =>
    page.locator(".screen h2", { hasText: code }).waitFor();
  const click = async (name) =>
    page.getByRole("button", { name, exact: true }).click();
  await page.goto(
    base + "?project=capacity&view=reviews&shot=" + sid + "&version=" + vid,
  );
  await ready("C0999");
  await page.waitForFunction(
    () => document.querySelector(".screen video")?.readyState >= 2,
  );
  assert.equal(await queue.count(), 20);
  assert.equal(
    await page.locator(".reviewPages output").innerText(),
    "50 / 250",
  );
  assert.match(await page.locator(".versionTabs .on").innerText(), /V5/);
  await click("按场连看");
  await page.locator(".reelStrip button").last().waitFor();
  assert.equal(await page.locator(".reelStrip button").count(), 25);
  await page.getByLabel("连看场次").selectOption({ index: 2 });
  await page.locator(".reelTitle b", { hasText: "C0050" }).waitFor();
  await click("关闭");
  await page.getByLabel("查回片").fill("车窗倒影 383/3/1");
  await ready("C0383");
  assert.equal(await queue.count(), 1);
  assert.match(await page.locator(".versionTabs .on").innerText(), /V3/);
  await page.getByLabel("查回片").fill("");
  await page.locator(".reviewPages button").last().waitFor();
  await click("已通过 4000");
  await page.waitForFunction(
    () =>
      document.querySelector(".reviewPages output")?.textContent === "1 / 200",
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await click("下一页");
  await ready("C0005");
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.evaluate(() => localStorage.setItem("drama-studio.locale", "en"));
  await page.reload();
  const search = page.getByLabel("Search videos");
  await search.fill("not-a-take");
  await page.getByText("No matching videos.", { exact: true }).waitFor();
  await search.fill("visua");
  await ready("C0000");
  assert.equal(await queue.count(), 20);
  assert.equal(
    await page.locator(".reviewPages output").innerText(),
    "1 / 250",
  );
  assert.deepEqual(issues, []);
  console.log(
    JSON.stringify({
      pages: 250,
      deepLink: "C0999/V5",
      sceneShots: 25,
      search: "C0383/V3",
      mobileWidth: 390,
      labels: ["zh-CN", "en"],
    }),
  );
} finally {
  await browser.close();
  await server.close();
}
