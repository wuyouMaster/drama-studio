import test from "node:test";
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { launch, base } from "./browser.mjs";

test(
  "real member sign-in, project role, assignment, inbox, acceptance and access revocation",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const admin = await browser.newPage({
      viewport: { width: 1380, height: 900 },
    });
    const member = await (await browser.newContext()).newPage();
    const errors = [];
    for (const p of [admin, member]) {
      p.setDefaultTimeout(6000);
      p.on("pageerror", (e) => errors.push(e.message));
      p.on("response", (r) => {
        if (r.status() >= 400) console.log(r.url(), r.status());
      });
    }
    const api = base + "api/v1/";
    // Keep assignment independent of imported boards, sort order and other tests.
    const created = await admin.request.post(api + "projects", {
      data: { title: "协作验证", first_episode: "展厅" },
    });
    assert.equal(created.status(), 201);
    const project = await created.json();
    const shot = await admin.request.post(
      api + "episodes/" + project.episode + "/shots?revision=1",
      {
        data: {
          镜号: "A01",
          场: "A",
          场次: { title: "展厅" },
          动作: "抬头",
          净帧: 72,
        },
      },
    );
    assert.equal(shot.status(), 201);
    const url = base + "?project=" + project.id;
    const tasks = api + "projects/" + project.id + "/tasks";
    const click = (p, name) =>
      p.getByRole("button", { name, exact: true }).click();
    const field = (p, name) => p.locator('[name="' + name + '"]');
    const temp = randomUUID(),
      secret = randomUUID();
    await admin.goto(url + "&view=team");
    await click(admin, "＋ 新增成员");
    for (const [k, v] of Object.entries({
      name: "林青",
      username: "linqing",
      password: temp,
      repeat: temp,
    }))
      await field(admin, k).fill(v);
    await click(admin, "创建账号");
    const select = admin.getByLabel("linqing 项目角色");
    const role = async (value) => {
      const done = admin.waitForResponse(
        (r) => r.url().includes("/members/") && r.request().method() === "PUT",
      );
      await select.selectOption(value);
      assert.equal((await done).status(), 200);
      await admin.waitForFunction(
        (value) =>
          document.querySelector('[aria-label="linqing 项目角色"]')?.value ===
          value,
        value,
      );
    };
    await role("制作");
    await admin.screenshot({ path: "../.local/team-v4.png" });
    await member.goto(base);
    await field(member, "username").fill("linqing");
    await field(member, "password").fill(temp);
    await click(member, "登录");
    await field(member, "previous").fill(temp);
    await field(member, "password").fill(secret);
    await field(member, "repeat").fill(secret);
    await click(member, "修改密码");
    await member.locator(".productionNav").waitFor();
    assert.equal(await member.locator(".projectList a").count(), 1);
    assert.equal(await member.getByText("团队权限").count(), 0);
    const user = (await (await member.request.get(api + "session")).json())
      .user;
    assert.equal(
      (
        await member.request.post(tasks, {
          data: { title: "无法分配", owner_id: user.id, stage: "分镜" },
        })
      ).status(),
      403,
    );
    await admin.goto(url + "&view=tasks");
    await click(admin, "＋ 分配任务");
    await field(admin, "title").fill("确认展厅镜头的视线与光位");
    await field(admin, "stage").selectOption("分镜");
    await field(admin, "priority").selectOption("紧急");
    await field(admin, "owner_id").selectOption(user.id);
    await field(admin, "due").fill("2026-12-10");
    await admin
      .locator("dialog")
      .getByLabel(/^分集/)
      .selectOption(project.episode);
    await field(admin, "shot_id").selectOption({ label: "A01" });
    await click(admin, "分配任务");
    await admin.locator(".taskDetail").waitFor();
    await click(admin, "关闭");
    await member.getByRole("button", { name: /消息/ }).click();
    await member
      .locator("button.noticeItem", { hasText: "确认展厅镜头" })
      .click();
    await click(member, "开始制作");
    await member.getByLabel("处理说明").fill("已逐帧核对");
    await click(member, "提交验收");
    await member.locator(".taskDetail .label", { hasText: "待验收" }).waitFor();
    assert.equal(
      await member.getByText("验收通过", { exact: true }).count(),
      0,
    );
    await click(member, "关闭");
    await member.getByRole("button", { name: /消息/ }).click();
    await click(member, "全部已读");
    await member
      .locator(".noticeItem.fresh")
      .first()
      .waitFor({ state: "detached" });
    await click(member, "关闭");
    await admin.reload();
    await admin.locator(".ticket", { hasText: "确认展厅镜头" }).click();
    await click(admin, "验收通过");
    await admin.locator(".taskDetail .label", { hasText: "已完成" }).waitFor();
    await click(admin, "关闭");
    for (const [title, stage, action] of [
      ["整理道具参考图", "资产", null],
      ["检查第 2 集对白同步", "声音", "开始制作"],
      ["复核首尾帧连戏", "审核", "提交验收"],
    ]) {
      const result = await admin.request.post(tasks, {
        data: { title, stage, owner_id: user.id },
      });
      assert.equal(result.status(), 201);
      const id = (await result.json()).id;
      if (action)
        assert.equal(
          (
            await admin.request.post(tasks + "/" + id + "/actions?revision=1", {
              data: { action: "开始制作" },
            })
          ).status(),
          200,
        );
      if (action === "提交验收")
        assert.equal(
          (
            await admin.request.post(tasks + "/" + id + "/actions?revision=2", {
              data: { action },
            })
          ).status(),
          200,
        );
    }
    await admin.reload();
    await admin.locator(".ticket", { hasText: "复核首尾帧" }).waitFor();
    await admin.screenshot({ path: "../.local/tasks-v4.png" });
    await admin.setViewportSize({ width: 393, height: 852 });
    await admin.screenshot({
      path: "../.local/tasks-mobile-v4.png",
      fullPage: true,
    });
    assert.ok(
      await admin.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await admin.goto(url + "&view=team");
    await role("只读");
    await member.goto(base + "?board=" + project.episode + "&upload=new");
    await member.locator(".boardAccess", { hasText: "分镜只读" }).waitFor();
    assert.equal(
      await member.locator(".tools, .shotUpload, dialog[open]").count(),
      0,
    );
    await member.locator(".account .flyoutToggle").click();
    await member.getByRole("button", { name: "修改密码" }).waitFor();
    assert.equal(await member.getByText("团队权限").count(), 0);
    await member.keyboard.press("Escape");
    assert.equal(
      (
        await member.request.post(tasks, {
          data: { title: "不允许", stage: "剪辑", owner_id: user.id },
        })
      ).status(),
      403,
    );
    await role("");
    assert.equal((await member.request.get(tasks)).status(), 403);
    assert.equal(
      (await (await member.request.get(api + "notices")).json()).length,
      0,
    );
    admin.on("dialog", (d) => d.accept());
    await click(admin, "停用");
    await click(admin, "启用");
    await admin.getByText("停用", { exact: true }).waitFor();
    assert.equal((await member.request.get(api + "projects")).status(), 401);
    assert.deepEqual(errors, []);
  },
);
