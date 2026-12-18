import test from "node:test";
import assert from "node:assert/strict";
import { base, launch } from "./browser.mjs";

test(
  "large review queue pages, searches all pages, and keeps a full scene",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1340, height: 850 },
    });
    page.setDefaultTimeout(6500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const api = base + "api/v1/";
    const post = async (url, data) => {
      const response = await page.request.post(api + url, { data });
      assert(response.ok(), (await response.text()).slice(0, 140));
      return response.json();
    };
    const { id, episode } = await post("projects", {
      title: "长场次复核",
      first_episode: "港口",
    });
    const path = "projects/" + id + "/planning";
    const body = {
      board_id: episode,
      scene: "A",
      scene_title: "码头",
      first: "A001",
      count: 45,
      step: 1,
      frames: 24,
    };
    const spec = await post(path + "/shots", body);
    await post(path + "/shots", {
      ...body,
      preview: spec.preview,
      request_id: crypto.randomUUID(),
    });
    const click = async (name) =>
      page.getByRole("button", { name, exact: true }).click();
    await page.goto(base + "?project=" + id + "&view=reviews");
    const queue = page.locator(".queueItems button");
    const current = page.locator(".screen h2");
    const head = async (code) =>
      page.locator(".screen h2", { hasText: code }).waitFor();
    await head("A001");
    assert.equal(await queue.count(), 20);
    await click("下一页");
    await head("A021");
    await click("下一页");
    await head("A041");
    assert.equal(await queue.count(), 5);
    await queue.last().click();
    await head("A045");
    await page.reload();
    await head("A045");
    assert.match(
      await page.locator(".reviewPages output").innerText(),
      /3\s*\/\s*3/,
    );
    await click("按场连看");
    const reels = page.locator(".reelStrip button");
    await reels.first().waitFor();
    assert.equal(await reels.count(), 45);
    await click("关闭");
    await page.setViewportSize({ width: 390, height: 844 });
    await click("上一页");
    await head("A021");
    await page.getByLabel("查回片").fill("A012");
    await head("A012");
    assert.equal(await queue.count(), 1);
    assert.equal(await page.locator(".reviewPages").count(), 0);
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
      true,
    );
    assert.match(await current.innerText(), /A012/);
    assert.deepEqual(errors, []);
  },
);
