import test from "node:test";
import assert from "node:assert/strict";
import { sample, launch, base } from "./browser.mjs";

test(
  "all V10 shots, keyboard, filters, search, copy and timed playback",
  { skip: !sample || !process.env.TEST_COOKIE },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1330, height: 945 },
    });
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("response", (r) => {
      if (r.status() >= 400) errors.push(r.url());
    });
    await page.addInitScript(() =>
      Object.defineProperty(navigator, "clipboard", {
        value: { writeText: async (text) => (window.clip = text) },
      }),
    );
    const loaded = page.waitForResponse((r) =>
      r.url().endsWith("/boards/" + sample.board),
    );
    await page.goto(base + "#" + sample.first);
    const board = await (await loaded).json();
    await page.waitForSelector("#chips .on");
    assert.equal(board.rows.length, sample.counts.all);
    const result = await page.evaluate(async (rows) => {
      let decoded = 0;
      for (const x of rows) {
        const code = document.querySelector("#chips .on")?.textContent;
        if (code !== x.镜号 || location.hash !== "#" + code)
          throw Error("Expected " + x.镜号 + " got " + code);
        const prompts = [...document.querySelectorAll("details p")].map(
          (p) => p.textContent,
        );
        if (prompts.join() !== [x.H3提示, x.首图提示, x.尾图提示].join())
          throw Error(code + " prompts");
        const images = [...document.images];
        if (images.length !== (x.frames ? 2 : 0))
          throw Error(code + " missing previews");
        await Promise.all(images.map((im) => im.decode()));
        decoded += images.length;
        if (document.documentElement.scrollWidth > innerWidth)
          throw Error(code + " overflow");
        document.querySelector("#next").click();
        await new Promise((resolve) => queueMicrotask(resolve));
      }
      return decoded;
    }, board.rows);
    assert.equal(result, sample.decoded);
    assert.ok(await page.isDisabled("#next"));
    for (const [value, n] of Object.entries(sample.counts)) {
      await page.selectOption("#filter", value);
      assert.ok((await page.innerText("#pos")).endsWith("/ " + n));
    }
    await page.fill("#search", sample.unique);
    assert.equal(await page.innerText("#pos"), "1 / 1");
    await page.fill("#search", "不存在的镜号");
    assert.ok(await page.isDisabled("#play"));
    await page.selectOption("#scene", sample.scene);
    assert.equal(await page.inputValue("#search"), "");
    await page.click("#s" + sample.other);
    assert.equal(await page.inputValue("#scene"), sample.other);
    await page.fill("#search", sample.search);
    assert.equal(await page.innerText("#chips .on"), sample.shot);
    await page.fill("#search", "");
    await page.locator("#title").click();
    await page.keyboard.press("ArrowLeft");
    assert.equal(await page.innerText("#chips .on"), sample.previous);
    await page.keyboard.press("ArrowRight");
    assert.equal(await page.innerText("#chips .on"), sample.shot);
    for (const name of ["H3提示", "首图提示", "尾图提示"]) {
      await page.locator("summary").filter({ hasText: name }).click();
      await page.locator('[data-copy="' + name + '"]').click();
      assert.equal(
        await page.evaluate(() => window.clip),
        board.rows.find((row) => row.镜号 === sample.shot)[name],
      );
    }
    await page.locator("#title").click();
    await page.keyboard.press("Space");
    await page.waitForSelector("#figS.playing");
    await page.waitForSelector("#figE.playing");
    await page.waitForFunction(
      (code) => location.hash === "#" + code,
      sample.following,
    );
    await page.keyboard.press("Space");
    assert.equal(await page.innerText("#play"), "连看");
    assert.deepEqual(errors, []);
  },
);
