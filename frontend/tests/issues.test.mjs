import { readFile } from "node:fs/promises";
import assert from "node:assert/strict";
import test from "node:test";
import { base, launch, seekReviewSource } from "./browser.mjs";

test(
  "review two blockers separately across a replacement, waive with a reason and preserve the old cue",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1290, height: 940 },
    });
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const button = (name, within = page) =>
      within.getByRole("button", { name, exact: true });
    const post = async (path, data) => {
      const response = await page.request.post(base + "api/v1/" + path, {
        data,
      });
      assert.ok(response.ok(), (await response.text()).slice(0, 180));
      return response.json();
    };
    const { id, episode } = await post("projects", {
      title: "逐项复核演练",
      first_episode: "站台",
    });
    const route = "episodes/" + episode + "/shots";
    await post(route + "?revision=1", {
      镜号: "B03",
      场: "B",
      场次: { title: "车窗" },
      动作: "回头",
      净帧: 24,
    });
    const [shot] = (
      await (await page.request.get(base + "api/v1/boards/" + episode)).json()
    ).rows;
    const source = await page.request.post(
      base +
        "api/v1/" +
        route +
        "/" +
        shot.id +
        "/versions?slot=video&revision=2",
      {
        multipart: {
          file: {
            name: "test.webm",
            mimeType: "video/webm",
            buffer: await readFile(process.env.TEST_VIDEO),
          },
        },
      },
    );
    assert.ok(source.ok(), (await source.text()).slice(0, 180));
    const queue = base + "?project=" + id + "&view=reviews&shot=" + shot.id;
    await page.goto(queue);
    const memo = page.locator(".decision textarea");
    const blocking = page.getByLabel("将意见列为阻塞问题");
    const approve = button("通过并采用");
    const item = (message) =>
      page.locator(".issueItem").filter({ hasText: message });
    const cue = "车门向左";
    const glow = "消除反光";
    await seekReviewSource(page, 0.5);
    await button("标记当前时间").click();
    for (const text of [cue, glow, "保留原声"]) {
      await memo.fill(text);
      if (text !== "保留原声") await blocking.check();
      else assert.equal(await blocking.isChecked(), false);
      await button("添加意见").click();
      await page.locator(".history article", { hasText: text }).waitFor();
    }
    assert.equal(await page.locator(".issueItem").count(), 2);
    assert.ok(await approve.isDisabled());
    await memo.fill("逐项修正");
    await page.locator(".decision [name=owner_id]").selectOption({ index: 1 });
    await button("退回返工").click();
    await button("开始返工").click();
    await page
      .locator(".returnUpload [name=file]")
      .setInputFiles(process.env.TEST_VIDEO);
    await page.locator(".returnUpload [name=note]").fill("车门和反光已调整");
    await button("重交复审").click();
    await page.locator(".versionTabs .on", { hasText: "待复审" }).waitFor();
    const handle = async (text, action, reason, status) => {
      const row = item(text);
      await button(action, row).click();
      if (reason) await row.locator("textarea").fill(reason);
      await button("确认 · " + action, row).click();
      await row.locator(".issueLine b", { hasText: status }).waitFor();
    };
    for (const text of [cue, glow])
      await handle(text, "回应问题", "已修改", "已回应");
    await handle(cue, "复核通过", "", "已复核");
    assert.ok(await approve.isDisabled());
    await page.locator(".issueList").scrollIntoViewIfNeeded();
    await page.screenshot({ path: "../.local/issues-c.png" });
    await page.setViewportSize({ width: 390, height: 844 });
    await button("豁免问题", item(glow)).click();
    assert.ok(await button("确认 · 豁免问题").isDisabled());
    const reason = "调色环节统一处理";
    await item(glow).locator("textarea").fill(reason);
    await button("确认 · 豁免问题").click();
    await item(glow).locator(".issueLine b", { hasText: "已豁免" }).waitFor();
    assert.ok(await approve.isEnabled());
    await page.locator(".issueList").scrollIntoViewIfNeeded();
    await page.screenshot({ path: "../.local/issues-c-mobile.png" });
    await approve.click();
    await page.locator(".versionTabs .on", { hasText: "已通过" }).waitFor();
    await page.reload();
    await item(glow).getByText(reason, { exact: true }).waitFor();
    await button("Switch to English").click();
    await page.getByText("All blockers cleared", { exact: true }).waitFor();
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await item(cue)
      .getByRole("link", { name: /V1 · 00:00.500/ })
      .click();
    await page.waitForFunction(
      () =>
        Math.abs(
          (document.querySelector(".monitors video")?.currentTime || 0) - 0.5,
        ) < 0.05,
    );
    assert.deepEqual(errors, []);
  },
);
