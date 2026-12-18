import test from "node:test";
import assert from "node:assert/strict";
import { launch, base } from "./browser.mjs";

test(
  "project shots and production files retain their episode and shot scope",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage({ viewport: { width: 1280, height: 820 } });
    p.setDefaultTimeout(9000);
    const post = async (path, data) => {
      const res = await p.request.post(base + "api/v1/" + path, { data });
      assert.ok(res.ok(), path + " " + res.status());
      return res.json();
    };
    const { id, episode } = await post("projects", {
      title: "剪辑室",
      first_episode: "上",
    });
    const second = (
      await post("projects/" + id + "/episodes", { title: "下", number: 2 })
    ).id;
    for (const board of [episode, second])
      await post("episodes/" + board + "/shots?revision=1", {
        镜号: "R01",
        场: "R",
        场次: { title: "港口" },
        动作: board === episode ? "天明" : "入夜",
        净帧: 36,
      });
    await p.goto(base + "?project=" + id);
    await p.getByRole("link", { name: "分镜总览", exact: true }).click();
    await p.locator(".ovShot").nth(1).waitFor();
    const checkFilters = async () => {
      const styled = await p.locator(".ovFilters select").evaluateAll((items) =>
        items.map((el) => {
          const css = getComputedStyle(el);
          const arrow = getComputedStyle(el, "::picker-icon");
          return (
            css.appearance === "base-select" &&
            arrow.backgroundImage !== "none" &&
            arrow.position === "absolute" &&
            css.backgroundImage === "none" &&
            parseFloat(css.paddingRight) >= 28 &&
            parseFloat(arrow.width) <= parseFloat(css.paddingRight)
          );
        }),
      );
      assert.deepEqual(styled, [true, true, true]);
    };
    await checkFilters();
    await p.getByLabel("搜索分镜").fill("入夜");
    assert.equal(await p.locator(".ovShot").count(), 1);
    assert.ok(
      (await p.locator(".ovOpen").getAttribute("href")).includes(second),
    );
    await p.locator(".ovLinks a").first().click();
    await p.getByRole("button", { name: "上传制作文件" }).click();
    const dialog = p.getByRole("dialog");
    const episodeField = dialog.locator("select").first();
    assert.equal(await episodeField.inputValue(), second);
    await episodeField.click();
    assert.ok(await episodeField.evaluate((el) => el.matches(":open")));
    await p.keyboard.press("Home");
    await p.keyboard.press("Escape");
    assert.ok(await dialog.isVisible());
    assert.equal(await episodeField.inputValue(), second);
    await dialog.locator("input[type=file]").setInputFiles([
      {
        name: "edit.srt",
        mimeType: "text/plain",
        buffer: Buffer.from("Port at night"),
      },
      {
        name: "nodes.json",
        mimeType: "application/json",
        buffer: Buffer.from('{"nodes":[]}'),
      },
    ]);
    await dialog.locator("button[type=submit]").click();
    await p.locator(".matItem").nth(1).waitFor();
    await p.getByRole("button", { name: "文档", exact: true }).click();
    assert.equal(await p.locator(".matItem").count(), 1);
    await p.locator(".matItem").click();
    await dialog.getByText("Port at night", { exact: false }).waitFor();
    assert.ok(
      (
        await dialog.locator(".matLinked a").first().getAttribute("href")
      ).includes(second),
    );
    await p.keyboard.press("Escape");
    await p.setViewportSize({ width: 375, height: 812 });
    await p.locator(".matItem").waitFor();
    assert.equal(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
      true,
    );
    await p.goto(base + "?project=" + id + "&view=overview&episode=" + episode);
    await p.locator(".ovShot").waitFor();
    await checkFilters();
    assert.equal(await p.locator(".ovShot").count(), 1);
    await p.locator(".ovLinks a").first().click();
    await p.locator(".matEmpty").waitFor();
    assert.equal(await p.locator(".matItem").count(), 0);
    await p.getByRole("button", { name: "清除单镜筛选" }).click();
    await p.locator(".matItem").nth(1).waitFor();
  },
);

test(
  "compact project menu keeps the current view and clears project-specific filters",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage({ viewport: { width: 1280, height: 820 } });
    p.setDefaultTimeout(6000);
    const create = async (title) => {
      const r = await p.request.post(base + "api/v1/projects", {
        data: { title },
      });
      assert.ok(r.ok());
      return (await r.json()).id;
    };
    const short = "山海短片";
    const long = "群山与海 · 第一季 · 很长的项目名称".repeat(2);
    const a = await create(short);
    const b = await create(long);
    const trigger = p.getByRole("button", { name: "切换项目", exact: true });
    const menu = p.getByRole("navigation", { name: "切换项目" });
    for (const [view, width] of [
      ["overview", 1280],
      ["materials", 320],
    ]) {
      await p.setViewportSize({ width, height: 820 });
      await p.goto(
        base + "?project=" + a + "&view=" + view + "&episode=previous",
      );
      await trigger.click();
      const active = menu.locator('[aria-current="page"]');
      assert.equal(await active.textContent(), short);
      assert.ok(
        await active.evaluate(
          (el) => parseFloat(getComputedStyle(el).fontSize) <= 14,
        ),
      );
      const rect = await menu.boundingBox();
      assert.ok(
        rect.x >= 0 && rect.x + rect.width <= width && rect.width <= 280,
      );
      await p.keyboard.press("Escape");
      await menu.waitFor({ state: "hidden" });
      assert.ok(await trigger.evaluate((el) => el === document.activeElement));
      await trigger.press("Enter");
      assert.ok(await active.evaluate((el) => el === document.activeElement));
      await p.keyboard.press("ArrowDown");
      assert.ok(await menu.locator("a:focus").count());
      assert.ok(await active.evaluate((el) => el !== document.activeElement));
      await p.keyboard.press("ArrowUp");
      assert.ok(await active.evaluate((el) => el === document.activeElement));
      await p.keyboard.press("Enter");
      assert.equal(new URL(p.url()).searchParams.get("episode"), "previous");
      await trigger.click();
      await menu.getByRole("link", { name: long }).click();
      await p.waitForURL(base + "?project=" + b + "&view=" + view);
      await trigger.click();
      assert.equal(await active.textContent(), long);
      await p.locator("main").click({ position: { x: 2, y: 2 } });
      await menu.waitFor({ state: "hidden" });
      assert.ok(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    }

    // The team picker changes the permission view in place, without writing a role.
    const team = p.getByRole("button", { name: "选择项目" });
    const choices = p.getByRole("navigation", { name: "选择项目" });
    let writes = 0;
    p.on("request", (r) => {
      if (r.method() === "PUT" && r.url().includes("/members/")) writes++;
    });
    for (const width of [1280, 320]) {
      await p.setViewportSize({ width, height: 760 });
      await p.goto(base + "?project=" + a + "&view=team");
      await team.click();
      const caption = await p.locator(".teamProjectField > span").boundingBox();
      const field = await team.boundingBox();
      assert.ok(field.x - caption.x - caption.width >= 15.5);
      const box = await choices.boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= width);
      assert.equal(
        await choices.locator("[aria-current]").textContent(),
        short,
      );
      await p.keyboard.press("Escape");
      await choices.waitFor({ state: "hidden" });
      await team.press("Enter");
      await choices.getByRole("link", { name: long }).click();
      await choices.waitFor({ state: "hidden" });
      assert.equal(await team.textContent(), long);
      assert.ok(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
    }
    assert.equal(writes, 0);
  },
);
