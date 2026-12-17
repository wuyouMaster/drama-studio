import assert from "node:assert/strict";
import test from "node:test";
import { launch, base } from "./browser.mjs";

test(
  "language persists across pages without translating projects, drafts or API values",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const login = await (await browser.newContext()).newPage();
    const workspace = await browser.newContext();
    await workspace.addCookies([
      {
        name: "studio_session",
        value: process.env.TEST_COOKIE,
        url: base,
      },
    ]);
    const page = await workspace.newPage();
    const errors = [];
    for (const p of [login, page]) {
      p.setDefaultTimeout(6000);
      p.on("pageerror", (err) => errors.push(err.message));
    }
    const button = (p, name) => p.getByRole("button", { name, exact: true });
    const english = (p) => button(p, "Switch to English").click();
    const chinese = (p) => button(p, "切换到简体中文").click();
    const field = (name) => page.locator('dialog [name="' + name + '"]');
    const toFit = async (p) => {
      await p.setViewportSize({ width: 390, height: 844 });
      assert.ok(
        await p.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        p.url(),
      );
      await p.setViewportSize({ width: 1366, height: 860 });
    };
    await login.goto(base);
    await login.locator('[name="username"]').fill("test-user");
    await english(login);
    assert.equal(await login.getByLabel("Username").inputValue(), "test-user");
    await toFit(login);
    await login.reload();
    await button(login, "Sign in").waitFor();
    assert.equal(await login.locator("html").getAttribute("lang"), "en");

    const result = await page.request.post(base + "api/v1/projects", {
      data: { title: "审核", first_episode: "场景" },
    });
    assert.equal(result.status(), 201);
    const project = await result.json();
    const url = base + "?project=" + project.id;
    await page.goto(url);
    await english(page);
    await page.getByRole("heading", { name: "审核", exact: true }).waitFor();
    await toFit(page);
    await button(page, "Edit episode 1").click();
    assert.equal(await field("title").inputValue(), "场景");
    const otherTab = await workspace.newPage();
    otherTab.setDefaultTimeout(6000);
    await otherTab.goto(url);
    await field("title").fill("未保存");
    await chinese(otherTab);
    await page.getByRole("dialog", { name: "编辑分集" }).waitFor();
    await english(otherTab);
    await page.getByRole("dialog", { name: "Edit episode" }).waitFor();
    assert.equal(await field("title").inputValue(), "未保存");
    await field("title").fill("场景");
    await otherTab.close();
    await field("status").selectOption({ label: "In production" });
    assert.equal(await field("status").inputValue(), "制作中");
    await page.locator("dialog button[type=submit]").click();
    await page.locator(".phase").getByText("In production").waitFor();

    await page.locator(".epLead").first().click();
    await button(page, "＋ Add shot").click();
    await field("场").fill("A");
    await field("title").fill("Night");
    await field("镜号").fill("A01");
    await field("动作").fill("归档");
    await field("台词").fill("编辑项目");
    await page.locator("dialog button[type=submit]").click();
    await page
      .locator("#view")
      .getByText("编辑项目", { exact: true })
      .waitFor();
    await toFit(page);
    await page.locator("#search").fill("归档");
    await chinese(page);
    assert.equal(await page.locator("#search").inputValue(), "归档");
    await button(page, "编辑分镜").waitFor();
    await english(page);
    await button(page, "Edit shot").click();
    assert.equal(await field("动作").inputValue(), "归档");
    assert.equal(await field("台词").inputValue(), "编辑项目");
    await button(page, "Cancel").click();
    for (const [view, title] of Object.entries({
      assets: "Assets",
      reviews: "Video review & rework",
      team: "Team & roles",
      tasks: "Task board",
      media: "Media",
    })) {
      await page.goto(url + "&view=" + view);
      await page.locator("header h1").filter({ hasText: title }).waitFor();
      await toFit(page);
    }
    await chinese(page);
    await page.reload();
    await button(page, "Switch to English").waitFor();
    assert.equal(await page.locator("html").getAttribute("lang"), "zh-CN");
    assert.deepEqual(errors, []);
  },
);
