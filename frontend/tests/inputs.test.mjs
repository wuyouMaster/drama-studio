import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { launch, base } from "./browser.mjs";

test(
  "reference requirements, waiver and mobile release review keep the selected photo explicit",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1260, height: 850 },
    });
    page.setDefaultTimeout(7500);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const post = async (path, options) => {
      const response = await page.request.post(
        base + "api/v1/" + path,
        options,
      );
      assert.ok(
        response.ok(),
        path + " " + (await response.text()).slice(0, 100),
      );
      return response.json();
    };
    const project = await post("projects", {
      data: { title: "参考换版", first_episode: "沿海车站" },
    });
    await post("episodes/" + project.episode + "/shots?revision=1", {
      data: {
        镜号: "A01",
        场: "A",
        场次: { title: "站台" },
        动作: "回头确认列车方向",
        净帧: 96,
      },
    });
    const body = new FormData();
    body.append("metadata", JSON.stringify({ kind: "场景", name: "海岸车站" }));
    for (const photo of ["station.webp", "train.webp"]) {
      body.append(
        "image",
        new File(
          [
            readFileSync(
              new URL("../../backend/app/tideline/" + photo, import.meta.url),
            ),
          ],
          photo,
          { type: "image/webp" },
        ),
      );
    }
    const { id: rid } = await post("projects/" + project.id + "/resources", {
      multipart: body,
    });
    const url = base + "?project=" + project.id + "&view=inputs";
    const click = (name) =>
      page.getByRole("button", { name, exact: true }).click();
    const dialog = page.getByRole("dialog");
    const status = (text) =>
      page.locator(".inputDetail .inputStatus", { hasText: text }).waitFor();
    const fits = async () => {
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    };
    const publish = async (n, count) => {
      await click("预览影响");
      await dialog.getByRole("button", { name: "确认发布" }).waitFor();
      assert.equal(await dialog.locator(".inputUses span").count(), count);
      assert.ok(
        await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
      );
      await click("确认发布");
      await page.locator(".inputPublished", { hasText: "V" + n }).waitFor();
    };
    await page.goto(url + "&resource=" + rid);
    await publish(1, 0);
    await page.goto(url);
    await status("未核对");
    await click("豁免放行");
    await dialog.getByLabel("豁免理由").fill("先核对机位");
    await click("确认豁免");
    await status("已豁免");
    await click("撤销豁免");
    await status("未核对");
    await click("配置参考");
    await dialog.getByLabel("免资产").check();
    await click("保存配置");
    await status("免资产");
    await page.setViewportSize({ width: 390, height: 844 });
    await click("配置参考");
    await dialog.getByLabel("必需", { exact: true }).check();
    await dialog.getByRole("checkbox", { name: /海岸车站/ }).check();
    assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth));
    await click("保存配置");
    await status("缺参考");
    await click("选用 V1");
    await status("已就绪");
    const original = await page
      .locator(".inputDigest code")
      .getAttribute("title");
    assert.match(original, /^SHA-256 [a-f0-9]{64}$/);
    await page.locator(".inputButtons a").first().click();
    await publish(2, 1);
    await fits();
    await page.locator(".inputUses a", { hasText: "A01" }).click();
    await status("待复核");
    await fits();
    assert.equal(
      await page.locator(".inputDigest code").getAttribute("title"),
      original,
    );
    await click("改用 V2");
    await status("已就绪");
    assert.notEqual(
      await page.locator(".inputDigest code").getAttribute("title"),
      original,
    );
    await click("Switch to English");
    await status("Ready");
    await page.setViewportSize({ width: 320, height: 720 });
    await fits();
    await page.reload();
    await status("Ready");
    await page.locator(".inputDigest b", { hasText: "V2" }).waitFor();
    await fits();
    assert.deepEqual(errors, []);
  },
);
