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

test(
  "review conflicts preserve the draft and a lost note receipt is safe to retry",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const first = await browser.newPage();
    const second = await browser.newPage({
      viewport: { width: 390, height: 844 },
    });
    const errors = [];
    for (const tab of [first, second]) {
      tab.setDefaultTimeout(8000);
      tab.on("pageerror", (err) => errors.push(err.message));
    }
    const api = base + "api/v1/";
    const demo = await first.request.post(api + "demo", {
      data: { locale: "zh-CN" },
    });
    assert.ok(demo.ok());
    const { id } = await demo.json();
    const queue = api + "projects/" + id + "/reviews";
    const b03 = async () =>
      (await (await first.request.get(queue)).json()).shots.find(
        (s) => s.number === 1 && s.code === "B03",
      );
    const shot = await b03();
    const url =
      base +
      "?project=" +
      id +
      "&view=reviews&shot=" +
      shot.id +
      "&version=" +
      shot.videos[0].id +
      "&filter=" +
      encodeURIComponent("待复审");
    const button = (tab, name) =>
      tab.getByRole("button", { name, exact: true });
    await Promise.all([first.goto(url), second.goto(url)]);
    const note = second.locator(".decision textarea");
    const draft = "复核车窗反光";
    await note.fill(draft);
    await second
      .locator(".decision select[name=category]")
      .selectOption("画面");
    const player = second.locator(".monitors video");
    await second.waitForFunction(
      () => document.querySelector(".monitors video")?.duration === 5,
    );
    await player.evaluate((v) => (v.currentTime = v.duration));
    await button(second, "标记当前时间").click();
    await second.locator(".decision [role=alert]").waitFor();
    assert.ok(await button(second, "添加意见").isDisabled());
    await player.evaluate((v) => (v.currentTime = 1.25));
    await button(second, "标记当前时间").click();
    const reviewer = await first
      .locator(".decision input[readonly]")
      .inputValue();
    await button(first, "通过并采用").click();
    await first.locator(".versionTabs .on", { hasText: "已通过" }).waitFor();
    const race = second.waitForResponse(
      (r) => r.url().includes("/reviews?") && r.request().method() === "POST",
    );
    await button(second, "退回返工").click();
    assert.equal((await race).status(), 409);
    const warning = second.locator(".reviewConflict");
    await warning.waitFor();
    assert.ok(reviewer && (await warning.innerText()).includes(reviewer));
    assert.match(await warning.innerText(), /已通过/);
    assert.ok(await button(second, "退回返工").isDisabled());
    assert.equal(await note.inputValue(), draft);
    assert.equal(
      await second.locator(".decision select[name=category]").inputValue(),
      "画面",
    );
    assert.ok(
      await second.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await button(second, "Switch to English").click();
    await button(second, "Reviewed, continue").click();
    await button(second, "切换到简体中文").click();
    assert.ok(await button(second, "退回返工").isEnabled());
    assert.equal(await note.inputValue(), draft);

    // Let the real server commit, then drop only the first response.
    const ids = [];
    await second.route(/\/versions\/[\w-]+\/reviews\?/, async (route) => {
      ids.push(route.request().postDataJSON().request_id);
      if (ids.length === 1) {
        await route.fetch();
        await route.abort();
      } else await route.continue();
    });
    await button(second, "添加意见").click();
    await second.locator(".screen [role=alert]").waitFor();
    assert.equal(await note.inputValue(), draft);
    const messages = async () =>
      (await b03()).videos[0].events.filter((ev) => ev.message === draft);
    assert.equal((await messages()).length, 1);
    await button(second, "添加意见").click();
    await second.locator(".history article", { hasText: draft }).waitFor();
    assert.ok(ids[0]);
    assert.deepEqual(ids, [ids[0], ids[0]]);
    const events = await messages();
    assert.equal(events.length, 1);
    assert.equal(events[0].time_ms, 1250);
    assert.equal(events[0].category, "画面");
    assert.equal((await b03()).videos[0].review, "已通过");
    assert.equal(await note.inputValue(), "");
    assert.deepEqual(errors, []);
    assert.ok((await first.request.delete(api + "demo/" + id)).ok());
  },
);
