import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import test from "node:test";
import { launch, base } from "./browser.mjs";

test(
  "preflight catches missing sound, issued originals stay fixed, and a delta only includes changed media",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1380, height: 900 },
    });
    page.setDefaultTimeout(9000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const request = async (path, options = {}) => {
      const response = await page.request.fetch(
        base + "api/v1/" + path,
        options,
      );
      assert.ok(
        response.ok(),
        path + " " + (await response.text()).slice(0, 180),
      );
      return response.json();
    };
    const post = (path, data) => request(path, { method: "POST", data });
    const { id, episode } = await post("projects", {
      title: "试映签发",
      first_episode: "归途",
    });
    const path = "episodes/" + episode + "/shots";
    for (const code of ["B01", "B02"]) {
      await post(path + "?revision=" + (code === "B01" ? 1 : 2), {
        镜号: code,
        场: "B",
        净帧: 24,
        动作: "进站",
        ...(code === "B01" ? { 场次: { title: "站台" } } : {}),
      });
    }
    const { rows } = await request("boards/" + episode);
    const original = readFileSync(process.env.TEST_VIDEO);
    const replacement = readFileSync(process.env.TEST_LARGE);
    const approve = async (shot, revision, replace = false) => {
      const versions = path + "/" + shot.id + "/versions";
      const result = await request(
        versions + "?slot=video&revision=" + revision,
        {
          method: "POST",
          multipart: {
            file: replace
              ? { name: "two.mp4", mimeType: "video/mp4", buffer: replacement }
              : { name: "one.webm", mimeType: "video/webm", buffer: original },
          },
        },
      );
      await post(
        versions +
          "/" +
          result.version +
          "/reviews?revision=" +
          result.revision,
        { action: "通过并采用" },
      );
    };
    await approve(rows[0], 3);
    await approve(rows[1], 5);
    const btn = (name) => page.getByRole("button", { name, exact: true });
    const click = (name) => btn(name).click();
    const fits = async () =>
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    const grab = async (pattern) => {
      const [file] = await Promise.all([
        page.waitForEvent("download"),
        page.getByRole("link", { name: pattern }).click(),
      ]);
      assert.equal(await file.failure(), null);
      return readFileSync(await file.path());
    };
    const issue = async (code) => {
      await click("签发批次");
      await page.getByRole("dialog").waitFor();
      assert.ok(await btn("确认签发").isDisabled());
      await page.getByLabel("管理员应急签发原因").fill("内部验收");
      await click("确认签发");
      await page.locator(".releaseHero h2", { hasText: code }).waitFor();
      return new URL(page.url()).searchParams.get("release");
    };
    await page.goto(base + "?project=" + id);
    await page.getByRole("link", { name: "交付中心" }).click();
    await click("预检交付清单");
    await page.locator(".releaseErrors").first().waitFor();
    assert.equal(await page.locator(".releaseErrors").count(), 2);
    assert.ok(await btn("签发批次").isDisabled());
    await page.getByLabel("音频要求").selectOption("optional");
    await click("预检交付清单");
    await page.getByText("预检通过", { exact: true }).waitFor();
    await page.screenshot({ path: "../.local/release-draft.png" });
    const first = await issue("D001");
    assert.ok(first);
    const manifest = await grab(/清单 JSON/);
    const hash = createHash("sha256").update(manifest).digest("hex");
    assert.match(
      await page.locator(".releaseHero code").innerText(),
      new RegExp(hash),
    );
    assert.match((await grab(/CSV/)).toString(), /source_sha256/);
    await page.locator(".releaseGrid summary").first().click();
    assert.deepEqual(await grab(/下载原件/), original);
    assert.equal((await grab(/下载完整包/)).readUInt32BE(), 0x504b0304);
    await click("校验原件");
    await page.getByText("原件校验通过", { exact: true }).waitFor();
    await click("签收批次");
    await click("确认签收");
    await page.getByText("本人已签收").waitFor();
    await approve(rows[1], 7, true);
    await click("新建交付清单");
    assert.equal(await page.getByLabel("差量基准").inputValue(), first);
    await page.getByLabel("音频要求").selectOption("optional");
    await click("预检交付清单");
    await page.locator(".releaseDelta dd", { hasText: "B02" }).waitFor();
    const second = await issue("D002");
    assert.notEqual(first, second);
    await page.screenshot({ path: "../.local/release-d002.png" });
    const delta = await grab(/下载差量包/);
    assert.equal(delta.readUInt32BE(), 0x504b0304);
    const latest = JSON.parse((await grab(/清单 JSON/)).toString());
    assert.equal(latest.base_id, first);
    assert.deepEqual(latest.delta.changed, ["B02"]);
    assert.equal(latest.delta.unchanged, 1);
    assert.equal(latest.delta.files.length, 1);
    assert.ok(delta.includes(Buffer.from(latest.rows[1].video.filename)));
    assert.ok(!delta.includes(original));
    await page.goto(
      base + "?project=" + id + "&view=releases&episode=" + episode,
    );
    await page.locator(".releaseHero h2", { hasText: "D002" }).waitFor();
    await page.setViewportSize({ width: 320, height: 786 });
    await click("Switch to English");
    await page.getByRole("link", { name: /Delta ZIP/ }).waitFor();
    await page.locator(".releaseGrid summary").last().click();
    await page.screenshot({
      path: "../.local/release-mobile.png",
      fullPage: true,
    });
    await fits();
    await click("切换到简体中文");
    await page.locator(".releaseList button", { hasText: "D001" }).click();
    await page.getByText("本人已签收").waitFor();
    assert.deepEqual(await grab(/清单 JSON/), manifest);
    await click("废止批次");
    assert.ok(await btn("确认废止").isDisabled());
    await page.getByLabel("废止原因").fill("由 D002 替换");
    await click("确认废止");
    await page.getByText("已废止，仅保留清单和历史。").waitFor();
    assert.equal(
      await page.getByRole("link", { name: /下载完整包/ }).count(),
      0,
    );
    await page.locator(".releaseHistory summary").click();
    await page
      .locator(".releaseHistory")
      .getByText(/由 D002 替换/)
      .first()
      .waitFor();
    await page.reload();
    await page.getByText("已废止，仅保留清单和历史。").waitFor();
    await fits();
    assert.deepEqual(errors, []);
  },
);
