import test from "node:test";
import assert from "node:assert/strict";
import { launch, base } from "./browser.mjs";

test(
  "batch numbering preserves existing shots, dispatch fills gaps, dependencies and weekly workload stay visible",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1420, height: 900 },
    });
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const call = async (route, data, method = data ? "POST" : "GET") => {
      const response = await page.request.fetch(base + "api/v1/" + route, {
        method,
        data,
      });
      assert.ok(
        response.ok(),
        route + " " + (await response.text()).slice(0, 120),
      );
      return response.json();
    };
    const project = await call("projects", {
      title: "镜头排产验证",
      first_episode: "候车室",
    });
    const path = "projects/" + project.id;
    const { user } = await call("session");
    const board = base + "?project=" + project.id;
    await call("episodes/" + project.episode + "/shots?revision=1", {
      场: "SQ01",
      场次: { title: "站台" },
      镜号: "B020",
      动作: "看向远方",
      净帧: 120,
    });
    const [original] = (await call(path + "/tasks")).episodes[0].shots;
    const schedule = board + "&view=schedule";
    const click = (name) =>
      page.getByRole("button", { name, exact: true }).click();
    const modal = page.getByRole("dialog");
    const field = (name) => modal.locator('[name="' + name + '"]');
    await page.goto(schedule);
    await click("批量建镜");
    await field("first").fill("B010");
    await click("预览镜号");
    await modal.locator(".planPreview").waitFor();
    assert.deepEqual(await modal.locator(".planPreview b").allTextContents(), [
      "B010",
      "B020",
      "B030",
    ]);
    assert.ok(
      await modal.getByRole("button", { name: /确认建镜/ }).isDisabled(),
    );
    await modal.getByLabel("跳过冲突，保留原镜头").check();
    await click("确认建镜 · 2");
    await page.locator(".planNotice").waitFor();
    const [ep] = (await call(path + "/tasks")).episodes;
    assert.equal(ep.shots.find((s) => s.code === "B020").id, original.id);
    const batch = {
      board_id: ep.id,
      scene: "SQ01",
      first: "B040",
      count: 9,
      step: 10,
    };
    const preview = await call(path + "/planning/shots", batch);
    await call(path + "/planning/shots", {
      ...batch,
      preview: preview.preview,
      request_id: crypto.randomUUID(),
    });
    const shots = (await call(path + "/tasks")).episodes[0].shots;
    assert.equal(shots.length, 12);
    for (const shot of shots.slice(0, 3)) {
      await call(path + "/tasks", {
        owner_id: user.id,
        stage: "视频",
        title: shot.code + " 旧任务",
        board_id: ep.id,
        shot_id: shot.id,
      });
    }
    for (const shot of shots.slice(3, 10)) {
      await call(
        path + "/inputs/shots/" + shot.id,
        { mode: "免资产", shot_revision: shot.shot_revision },
        "PUT",
      );
    }
    await page.reload();
    await page.getByLabel("筛选分集").selectOption(ep.id);
    await page.getByLabel("筛选场次").selectOption("SQ01");
    await click("按筛选派工");
    await field("owner_id").selectOption(user.id);
    await field("start_date").fill("2027-02-01");
    await field("due").fill("2027-02-03");
    await click("预览派工");
    await modal.locator(".planSummary").waitFor();
    assert.deepEqual(
      await modal.locator(".planSummary span").allTextContents(),
      ["可开工 7", "被阻塞 2", "已有 3"],
    );
    await click("只补缺项 · 9");
    await page.locator(".planNotice").waitFor();
    const tasks = (await call(path + "/tasks")).tasks;
    assert.equal(tasks.length, 12);
    assert.equal(tasks.filter((t) => t.blockers.length).length, 2);
    await page.getByLabel("排产筛选").selectOption("未派工");
    await page.getByText("没有匹配的镜头，重置筛选").waitFor();
    await click("成员周历");
    await page.getByLabel("跳到日期").fill("2027-02-01");
    await page.getByRole("button", { name: /2027-02-02/ }).waitFor();
    assert.equal(await page.locator(".crewWeek .planHeat").count(), 4);
    await page.getByRole("button", { name: /2027-02-02/ }).click();
    await modal.locator(".weekList a").first().waitFor();
    assert.equal(await modal.locator(".weekList a").count(), 9);
    await modal.locator(".weekList a").first().click();
    await modal.locator(".taskDetail").waitFor();
    await page.goBack();
    await page.locator(".crewWeek").waitFor();
    assert.equal(await page.getByLabel("跳到日期").inputValue(), "2027-02-01");
    if (await modal.isVisible()) await click("关闭");
    await click("镜头排产");
    assert.equal(await page.getByLabel("筛选场次").inputValue(), "SQ01");
    assert.equal(await page.getByLabel("排产筛选").inputValue(), "未派工");
    await page.getByLabel("排产筛选").selectOption("被阻塞");
    await page.locator(".shotMatrix .planJob").first().click();
    await modal.locator(".dependencyInfo").waitFor();
    assert.ok(
      await modal.getByRole("button", { name: "开始制作" }).isDisabled(),
    );
    await click("编辑任务");
    await field("check_inputs").uncheck();
    const previous = tasks.find((t) => t.title.endsWith("旧任务"));
    await modal
      .getByLabel("选择前置任务", { exact: true })
      .selectOption(previous.id);
    await click("保存修改");
    await modal
      .locator(".dependencyInfo a", { hasText: previous.title })
      .waitFor();
    assert.ok(
      await modal.getByRole("button", { name: "开始制作" }).isDisabled(),
    );
    await page.goBack();
    await page.locator(".shotMatrix").waitFor();
    assert.equal(await page.getByLabel("排产筛选").inputValue(), "被阻塞");

    // Exercise a separate grid page, with a private search string and both
    // axes of the nested scroll area moved before opening the storyboard.
    const extra = { ...batch, first: "H001", count: 80, step: 1 };
    const draft = await call(path + "/planning/shots", extra);
    await call(path + "/planning/shots", {
      ...extra,
      preview: draft.preview,
      request_id: crypto.randomUUID(),
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(schedule);
    await page.locator(".shotMatrix").waitFor();
    const clear = page.getByRole("button", { name: "重置筛选", exact: true });
    if (await clear.isVisible()) await clear.click();
    await page.getByLabel("搜索排产").fill("H0");
    await click("下一页");
    const secondPage = page.locator(".shotLead").first();
    await secondPage.locator("input").check();
    assert.equal(await secondPage.locator("b").textContent(), "H061");
    const grid = page.locator(".planGrid").first();
    await grid.evaluate((el) => el.scrollTo(130, 220));
    const position = await grid.evaluate((el) => [el.scrollLeft, el.scrollTop]);
    assert.deepEqual(position, [130, 220]);
    await page
      .locator(".shotLead a")
      .nth(5)
      .evaluate((el) => el.click());
    await page.waitForURL(/board=/);
    await page.goBack();
    await page.locator(".shotMatrix").waitFor();
    assert.equal(await page.getByLabel("搜索排产").inputValue(), "H0");
    assert.ok(!page.url().includes("H0"));
    assert.equal(await secondPage.locator("b").textContent(), "H061");
    assert.ok(await secondPage.locator("input").isChecked());
    assert.deepEqual(
      await grid.evaluate((el) => [el.scrollLeft, el.scrollTop]),
      position,
    );
    await click("重置筛选");
    await page.locator(".shotMatrix").waitFor();
    await page.locator(".shotMatrix tbody input").first().check();
    await page.getByLabel("调整必交范围").selectOption("no");
    await click("确认修改");
    await page.locator(".planNotice").waitFor();
    assert.equal(
      (await call(path + "/tasks")).episodes[0].shots.filter((s) => !s.required)
        .length,
      1,
    );
    await page.locator("button.language").click();
    await page.locator(".planPage h2", { hasText: "Shot schedule" }).waitFor();
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await click("Team week");
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    assert.deepEqual(errors, []);
  },
);
