import assert from "node:assert/strict";
import test from "node:test";
import { launch, base } from "./browser.mjs";

test(
  "personal desk restores a three-shot batch across lost responses, a script change and locale switch",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage({ viewport: { width: 1366, height: 890 } });
    p.setDefaultTimeout(6500);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    const call = async (method, path, body) => {
      const r = await p.request.fetch(base + "api/v1/" + path, {
        method,
        data: body,
      });
      assert.ok(r.ok(), path + " " + (await r.text()).slice(0, 160));
      return r.json();
    };
    const { id, episode } = await call("POST", "projects", {
      title: "三镜回片",
      first_episode: "开场",
    });
    const path = "episodes/" + episode + "/shots";
    const source = (n) => ({
      镜号: "B0" + n,
      场: "B",
      净帧: 120,
      动作: "回头",
      台词: "原对白",
    });
    for (let n = 1; n <= 3; n++)
      await call("POST", path + "?revision=" + n, {
        ...source(n),
        ...(n === 1 ? { 场次: { title: "站台" } } : {}),
      });
    const { rows } = await call("GET", "boards/" + episode);
    const user = (await call("GET", "session")).user;
    const key = "projects/" + id;
    await call("POST", key + "/tasks", {
      stage: "视频",
      owner_id: user.id,
      title: "列车入场",
      shot_id: rows[0].id,
      board_id: episode,
      check_inputs: true,
    });
    const btn = (name) => p.getByRole("button", { name, exact: true });
    await p.goto(base + "?project=" + id);
    await p.getByRole("link", { name: "个人工作台" }).click();
    await p.locator(".deskEntry", { hasText: "列车入场" }).waitFor();
    assert.match(await p.locator(".deskReason").innerText(), /未核对/);
    await btn("任务包 ↗").click();
    await p.locator(".inputSummary").getByText("原对白").waitFor();
    await btn("关闭").click();
    await p.screenshot({ path: "../.local/desk-b.png" });
    await btn("批次交付").click();
    await p.getByLabel("新批次名称").fill("批次一");
    for (const code of ["B01", "B02", "B03"])
      await p.getByRole("checkbox", { name: new RegExp(code) }).check();
    await btn("保存输入并建批").click();
    const line = (code) => p.locator(".batchTake").filter({ hasText: code });
    await line("B03").waitFor();
    const batch = new URL(p.url()).searchParams.get("batch");
    const endpoint = key + "/batches/" + batch;
    // Let Chromium send the original binary multipart request, then drop the
    // successful response before the application can read the receipt.
    await p.evaluate(
      (endpoint) => {
        const original = window.fetch.bind(window);
        window.fetch = async (path, options) => {
          const response = await original(path, options);
          if (
            typeof path === "string" &&
            path.endsWith(endpoint) &&
            response.ok
          ) {
            window.fetch = original;
            window.lostAck = true;
            throw new TypeError("Lost acknowledgement");
          }
          return response;
        };
      },
      endpoint + "/" + rows[0].id,
    );
    const upload = async (code) => {
      const row = line(code);
      await row
        .locator("input[type=file]")
        .setInputFiles(process.env.TEST_VIDEO);
      await row.getByRole("button", { name: "仅交本镜" }).click();
      await row.getByText(/V1 · 已接收/).waitFor();
    };
    await upload("B01");
    assert.equal(await p.evaluate(() => window.lostAck), true);
    await p.reload();
    await line("B01")
      .getByText(/V1 · 已接收/)
      .waitFor();
    assert.equal(await line("B01").locator("input[type=file]").count(), 0);
    await call("PUT", path + "/" + rows[2].id + "?revision=5", {
      ...source(3),
      台词: "替换对白",
    });
    await upload("B02");
    await upload("B03");
    await line("B03").getByText("旧输入待核对").waitFor();
    await btn("关闭").click();
    await btn("Switch to English").click();
    await btn("Batch delivery").click();
    await p
      .locator(".batchHistory button")
      .filter({ hasText: "批次一" })
      .click();
    await p.getByText("All videos received").waitFor();
    assert.equal(
      (await call("GET", endpoint)).items.every((r) => r.receipt.number === 1),
      true,
    );
    await p.setViewportSize({ width: 390, height: 844 });
    await p.screenshot({ path: "../.local/batch-b.png" });
    assert.ok(
      await p
        .locator("dialog")
        .evaluate((e) => e.scrollWidth <= e.clientWidth + 1),
    );
    await p
      .locator("dialog")
      .getByRole("button", { name: "切换到简体中文" })
      .click();
    await line("B03").getByRole("link", { name: /V1/ }).click();
    await btn("交付依据 ↗").click();
    await p
      .locator(".deskCompare")
      .getByText("原对白", { exact: true })
      .waitFor();
    await p
      .locator(".deskCompare")
      .getByText("替换对白", { exact: true })
      .waitFor();
    await btn("关闭").click();
    assert.equal(await btn("通过并采用").count(), 0);
    await p.locator(".decision textarea").fill("已核对旧对白与替换方案");
    await btn("核对输入").click();
    await btn("通过并采用").click();
    await p.locator(".versionTabs .on", { hasText: "已通过" }).waitFor();
    const extra = await call("POST", key + "/episodes", {
      title: "尾声",
      number: 2,
    });
    await call("POST", "episodes/" + extra.id + "/shots?revision=1", {
      ...source(1),
      场次: { title: "车站" },
    });
    await p.goto(base + "?project=" + id + "&view=desk&tab=progress");
    const ready = p.locator(".deskMeter", { hasText: "画面就绪" });
    await ready.getByText("25%").waitFor();
    const scope = p.getByLabel("筛选分集");
    await scope.selectOption(extra.id);
    await ready.getByText("0%").waitFor();
    await ready.click();
    await p.locator(".deskEntry", { hasText: "第 2 集 · B01" }).waitFor();
    assert.equal(await p.locator(".deskEntry").count(), 1);
    await scope.selectOption(episode);
    await p.locator(".deskFilters button", { hasText: "被阻塞" }).click();
    await p.getByRole("searchbox").fill("列车");
    await p.getByRole("link", { name: "打开任务 ↗" }).click();
    await p.waitForURL(/view=tasks/);
    await p.goBack();
    await p.locator(".deskEntry", { hasText: "列车入场" }).waitFor();
    assert.equal(await scope.inputValue(), episode);
    assert.equal(await p.getByRole("searchbox").inputValue(), "列车");
    assert.match(
      await p.locator(".deskFilters [aria-pressed=true]").innerText(),
      /被阻塞/,
    );
    await p
      .locator(".deskMeter", { hasText: "画面就绪" })
      .getByText("33%")
      .waitFor();
    assert.ok(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    assert.deepEqual(errors, []);
  },
);
