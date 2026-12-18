import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { setTimeout as delay } from "node:timers/promises";
import { launch, base } from "./browser.mjs";

const button = (page, name) =>
  page.getByRole("button", { name, exact: typeof name === "string" });
const field = (page, name) => page.getByLabel(name, { exact: true });
async function fits(page) {
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
}

test(
  "invited clients annotate a fixed proxy, producers accept feedback and revoke access, only the reassigned vendor can deliver",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const manager = await browser.newPage({
      viewport: { width: 1440, height: 900 },
    });
    // browser.newPage installs a staff session in this test suite. Guests need a pristine context.
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
    });
    const guest = await context.newPage();
    const errors = [];
    for (const page of [manager, guest]) {
      page.setDefaultTimeout(10000);
      page.on("pageerror", (e) => errors.push(e.message));
    }
    const outside = [];
    guest.on("request", (req) => {
      const path = new URL(req.url()).pathname;
      if (path.startsWith("/api/") && !path.startsWith("/api/v1/guest/"))
        outside.push(path);
    });
    const request = async (path, options = {}) => {
      const response = await manager.request.fetch(
        base + "api/v1/" + path,
        options,
      );
      assert.ok(response.ok(), path + " " + response.status());
      return response.json();
    };
    const post = (path, data) => request(path, { method: "POST", data });
    const { id, episode } = await post("projects", {
      title: "潮港",
      first_episode: "归港",
    });
    const path = "episodes/" + episode + "/shots";
    const shares = "projects/" + id + "/shares";
    for (const [index, code] of ["A01", "A02", "A03"].entries()) {
      await post(path + "?revision=" + (index + 1), {
        镜号: code,
        场: "A",
        净帧: 24,
        动作: "入港",
        ...(index === 0 ? { 场次: { title: "码头" } } : {}),
      });
    }
    const { rows } = await request("boards/" + episode);
    const { user } = await request("session");
    await request(path + "/" + rows[0].id + "/versions?slot=video&revision=4", {
      method: "POST",
      multipart: {
        file: {
          name: "test.webm",
          mimeType: "video/webm",
          buffer: readFileSync(process.env.TEST_VIDEO),
        },
      },
    });
    const projectPath = "projects/" + id;
    const { id: resource } = await request(projectPath + "/resources", {
      method: "POST",
      multipart: {
        metadata: JSON.stringify({ kind: "场景", name: "码头参考" }),
        image: {
          name: "port.webp",
          mimeType: "image/webp",
          buffer: readFileSync(
            new URL("../../backend/app/tideline/port.webp", import.meta.url),
          ),
        },
      },
    });
    const sources = projectPath + "/inputs";
    const photo = (await request(sources)).resources[0].photos[0].id;
    const release = sources + "/resources/" + resource;
    const selection = { revision: 1, photo_id: photo };
    const { token } = await post(release + "/preview", selection);
    await post(release + "/publish", { ...selection, token });
    await request(sources + "/shots/" + rows[1].id, {
      method: "PUT",
      data: {
        mode: "必需",
        shot_revision: 1,
        items: [{ resource_id: resource, owner_id: user.id, photo_id: photo }],
      },
    });
    for (const row of rows.slice(1)) {
      await post("projects/" + id + "/tasks", {
        title: "夜景合成",
        stage: "视频",
        owner_id: user.id,
        shot_id: row.id,
        board_id: episode,
      });
    }
    for (let i = 0; !(await request(shares)).videos[0].ready; i++) {
      assert.ok(i < 100, "Playback proxy did not become ready");
      await delay(300);
    }
    await manager.goto(base + "?project=" + id + "&view=collaboration");
    const link = async () => {
      const url = await field(manager, "访客链接").inputValue();
      assert.ok(new URL(url).hash.length > 16);
      await button(manager, "关闭").click();
      return url;
    };
    const publish = async (code, title) => {
      await field(manager, "分享标题").fill(title);
      await field(manager, "收件人").fill("南港工作室");
      await field(manager, "给收件人的说明").fill("请留意海面反光。");
      await manager
        .locator(".shareChoice")
        .filter({ hasText: code })
        .locator("input")
        .check();
      if (code === "A02") {
        const ref = field(manager, "码头参考");
        assert.equal(await ref.isChecked(), false);
        await ref.check();
        await field(manager, "允许下载所选参考图").check();
      }
      await button(manager, "核对分享").click();
      await button(manager, "创建分享链接").click();
      return link();
    };
    await button(manager, "Switch to English").click();
    await field(manager, "Allow comments and drawings").waitFor();
    await fits(manager);
    await button(manager, "切换到简体中文").click();
    assert.equal(await field(manager, "允许评论和画批").isChecked(), false);
    assert.equal(await field(manager, "有效期（天）").inputValue(), "7");
    const readOnly = await publish("A01", "仅供预览");
    await guest.goto(readOnly);
    await guest.locator("video").waitFor();
    await button(guest, "Switch to English").click();
    await guest.getByText(/View only/).waitFor();
    assert.equal(
      await guest.locator("textarea,a[download],.inkTools").count(),
      0,
    );
    await fits(guest);
    await button(guest, "切换到简体中文").click();
    await button(manager, "新建分享").click();
    await field(manager, "允许评论和画批").check();
    await fits(manager);
    const client = await publish("A01", "归港 · 初剪审片");
    await guest.goto(client);
    await field(guest, "审片留言").waitFor();
    assert.ok(!new URL(guest.url()).hash);
    // Measure the preview's first presented frame independently. Different
    // HLS/MP4 demuxers can either retain its presentation offset or zero it.
    await guest.addInitScript(() => {
      document.addEventListener(
        "loadstart",
        ({ target }) => {
          if (target instanceof HTMLVideoElement)
            target.requestVideoFrameCallback((_, frame) => {
              window.previewStart = frame.mediaTime;
            });
        },
        true,
      );
    });
    await guest.reload();
    await guest.waitForFunction(
      () => document.querySelector("video")?.readyState >= 2,
    );
    await fits(guest);
    await guest.locator("video").evaluate(async (video) => {
      video.muted = true;
      await video.play();
    });
    await guest.waitForFunction(
      () => document.querySelector("video").currentTime > 0.05,
    );
    await guest.waitForFunction(() => Number.isFinite(window.previewStart));
    const start = await guest.evaluate(() => window.previewStart);
    await guest.locator("video").evaluate((el) => {
      el.pause();
      el.currentTime = 0.5;
    });
    await guest.waitForFunction(() => !document.querySelector("video").seeking);
    await button(guest, "画面批注").click();
    await button(guest, "圈选").click();
    const sheet = guest.locator(".inkSheet[data-active=true]");
    const box = await sheet.boundingBox();
    await guest.mouse.move(box.x + box.width * 0.25, box.y + box.height * 0.25);
    await guest.mouse.down();
    await guest.mouse.move(box.x + box.width * 0.65, box.y + box.height * 0.6, {
      steps: 5,
    });
    await guest.mouse.up();
    await sheet.locator("ellipse").waitFor();
    await fits(guest);
    await button(guest, "Switch to English").click();
    await field(guest, "Review comment").waitFor();
    await sheet.locator("ellipse").waitFor();
    await fits(guest);
    await button(guest, "切换到简体中文").click();
    await button(guest, "完成绘制").click();
    await field(guest, "审片留言").fill("请减弱高光");
    await button(guest, "发送留言").click();
    await guest.getByText("留言已发送").waitFor();
    await button(guest, /查看画批/).click();
    await guest.locator(".inkSheet ellipse").waitFor();
    await button(manager, "刷新").click();
    await button(manager, "转为内部意见").click();
    await manager.locator(".noteFrame .inkSheet ellipse").waitFor();
    const sourceTime = await manager
      .locator(".noteFrame video")
      .evaluate((v) => v.currentTime);
    assert.ok(Math.abs(sourceTime - (0.5 - start)) < 0.003);
    await field(manager, "内部意见").fill("内部调色调整");
    await button(manager, "确认转入").click();
    await manager.getByText("已转为内部意见").waitFor();
    const snapshot = (await request(shares)).shares[0];
    assert.ok(snapshot.notes[0].event_id);
    assert.ok(
      Math.abs(snapshot.notes[0].time_ms - (0.5 - start) * 1000) <= 2,
      "Comment should use source time",
    );
    const replayTime = await guest
      .locator("video")
      .evaluate((el) => el.currentTime);
    assert.ok(
      Math.abs(replayTime - 0.5) < 0.003,
      "Replaying a comment should seek to the same frame",
    );
    assert.equal(snapshot.notes[0].drawing.strokes[0].tool, "ellipse");
    const guestUrl = base + "api/v1/guest/" + snapshot.id;
    const media = guestUrl + "/items/" + snapshot.items[0].id + "/master.m3u8";
    assert.ok((await guest.request.get(media)).ok());
    assert.doesNotMatch(
      await (await guest.request.get(guestUrl)).text(),
      /内部调色调整|shot_id|version_id|event_id|asset_id/,
    );
    await button(manager, "撤销分享").click();
    await field(manager, "操作原因").fill("审片结束");
    const [revoked] = await Promise.all([
      manager.waitForResponse(
        (res) =>
          res.request().method() === "POST" &&
          res.url() ===
            base + "api/v1/" + shares + "/" + snapshot.id + "/revoke",
      ),
      button(manager, "确认撤销").click(),
    ]);
    assert.equal(revoked.status(), 200);
    await manager.getByRole("dialog").waitFor({ state: "hidden" });
    await manager
      .locator(".shareCard")
      .getByText("审片结束", { exact: true })
      .waitFor();
    assert.equal((await guest.request.get(media)).status(), 404);
    await guest.getByText("分享已失效").waitFor({ timeout: 19000 });
    assert.equal(await guest.locator("video").count(), 0);

    await button(manager, "新建分享").click();
    await button(manager, /外包任务包/).click();
    await manager.setViewportSize({ width: 375, height: 800 });
    await fits(manager);
    const vendor = await publish("A02", "海港 · 夜景合成");
    await guest.goto(vendor);
    await field(guest, "选择视频").waitFor();
    assert.doesNotMatch(await guest.locator("main").innerText(), /A01|A03/);
    await button(manager, "改派任务包").click();
    await field(manager, "收件人").fill("西岸工作室");
    await field(manager, "操作原因").fill("调整档期");
    await button(manager, "生成新链接").click();
    const replacement = await link();
    await guest.reload();
    await guest.getByText("分享已失效").waitFor();
    await guest.goto(replacement);
    await guest.getByText("西岸工作室").waitFor();
    const photoEl = guest.getByRole("img", { name: "码头参考" });
    await photoEl.scrollIntoViewIfNeeded();
    assert.ok(
      await photoEl.evaluate(async (el) => {
        await el.decode();
        return el.naturalWidth > 0;
      }),
    );
    const href = await guest
      .getByRole("link", { name: "下载参考图" })
      .getAttribute("href");
    assert.ok((await guest.request.get(new URL(href, base).href)).ok());
    await field(guest, "选择视频").setInputFiles(process.env.TEST_VIDEO);
    await field(guest, "交片说明").fill("夜景合成初版");
    await fits(guest);
    await button(guest, "Switch to English").click();
    await button(guest, "Deliver video").waitFor();
    await fits(guest);
    await button(guest, "切换到简体中文").click();
    await button(guest, "提交回片").click();
    await guest.getByText("已交片 V1").waitFor();
    await button(manager, "刷新").click();
    await manager.getByText("已交片 V1").waitFor();
    assert.equal(await button(manager, "改派任务包").count(), 0);
    assert.equal(await field(guest, "选择视频").count(), 0);
    await fits(manager);
    assert.deepEqual(outside, []);
    assert.deepEqual(errors, []);
  },
);
