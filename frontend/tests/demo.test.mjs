import assert from "node:assert/strict";
import test from "node:test";
import { base, launch } from "./browser.mjs";

test(
  "import Tide Line, compare B03, approve it, clear and start again in English",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 },
    });
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on("pageerror", (err) => errors.push(err.message));
    const button = (name) => page.getByRole("button", { name, exact: true });
    const getProjects = async () =>
      (await page.request.get(base + "api/v1/projects")).json();
    const initial = (await getProjects()).map((p) => p.id);
    await page.goto(base);
    await button("导入演示项目").click();
    await page.locator(".demoGuide a").waitFor();
    assert.match(await page.innerText(".cover .label"), /演示项目/);
    assert.match(await page.innerText(".projectList .demoTag"), /演示/);
    const url = page.url();
    await page.locator(".demoGuide a").click();
    await page.locator("#view .pendingClip", { hasText: "待复审" }).click();
    await button("与旧版对比").click();
    await page.waitForFunction(() => {
      const videos = [...document.querySelectorAll(".monitors video")];
      return videos.length === 2 && videos.every((v) => v.duration === 5);
    });
    await button("通过并采用").click();
    await page.getByText("V2 · 已通过 · 采用").first().waitFor();
    await page.goto(url);
    await button("清除演示项目").click();
    await page.getByRole("dialog", { name: "清除演示项目" }).waitFor();
    await button("取消").click();
    await button("清除演示项目").click();
    await button("确认清除").click();
    await button("导入演示项目").waitFor();
    assert.deepEqual(
      (await getProjects()).map((p) => p.id),
      initial,
    );
    await button("Switch to English").click();
    await button("Import demo project").click();
    await page.locator(".cover h2", { hasText: "Tide Line" }).waitFor();
    assert.notEqual(page.url(), url);
    await page.setViewportSize({ width: 390, height: 840 });
    await button("Clear demo project").click();
    await page.getByRole("dialog", { name: "Clear demo project" }).waitFor();
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await button("Confirm removal").click();
    await button("Import demo project").waitFor();
    assert.deepEqual(
      (await getProjects()).map((p) => p.id),
      initial,
    );
    assert.deepEqual(errors, []);
  },
);
