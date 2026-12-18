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
    // Browsing roles must not grant permissions until the user commits a choice.
    const writes = [];
    admin.on("request", (r) => {
      if (r.url().includes("/members/") && r.method() === "PUT") writes.push(r);
    });
    await select.click();
    const menu = await select.evaluate((el) => {
      const picker = getComputedStyle(el, "::picker(select)");
      const item = el.selectedOptions[0].getBoundingClientRect();
      const box = el.getBoundingClientRect();
      return {
        open: el.matches(":open"),
        dark: picker.backgroundColor === "rgb(24, 33, 29)",
        aligned:
          item.top > box.bottom && item.width <= box.width && item.height >= 32,
      };
    });
    assert.deepEqual(menu, { open: true, dark: true, aligned: true });
    await admin.keyboard.press("ArrowDown");
    await admin.keyboard.press("Escape");
    assert.equal(await select.inputValue(), "");
    assert.equal(writes.length, 0);
    const role = async (value) => {
      const done = admin.waitForResponse(
        (r) => r.url().includes("/members/") && r.request().method() === "PUT",
      );
      await select.click();
      await select.locator(`option[value="${value}"]`).click();
      assert.equal((await done).status(), 200);
      await admin.waitForFunction(
        (value) =>
          document.querySelector('[aria-label="linqing 项目角色"]')?.value ===
          value,
        value,
      );
    };
    await role("制片");
    assert.equal(writes.length, 1);
    const signer = admin.getByLabel("linqing 签发资格");
    await signer.check();
    await admin.waitForFunction(() =>
      document.querySelector('[aria-label="linqing 签发资格"]:checked:enabled'),
    );
    await role("制作");
    await signer.waitFor({ state: "detached" });
    await admin.goto(url);
    await click(admin, "生产记录");
    const log = admin.getByRole("dialog", { name: "生产记录" });
    await log.getByText("变更签发资格", { exact: true }).waitFor();
    await log.getByText(/已收回签发资格/).waitFor();
    await admin.goto(url + "&view=team");
    await select.waitFor();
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

test(
  "video assignments bind a reviewed version and unowned rework returns to the producer",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const producer = await browser.newPage();
    const creator = await (
      await browser.newContext({ viewport: { width: 390, height: 844 } })
    ).newPage();
    const errors = [];
    for (const page of [producer, creator]) {
      page.setDefaultTimeout(7000);
      page.on("pageerror", (e) => errors.push(e.message));
    }
    const button = (page, name) =>
      page.getByRole("button", { name, exact: true });
    const click = (page, name) => button(page, name).click();
    const api = base + "api/v1/";
    const request = async (context, method, route, data) => {
      const response = await context.fetch(api + route, { method, data });
      assert.ok(
        response.ok(),
        route + " " + (await response.text()).slice(0, 120),
      );
      return response.json();
    };
    const post = (route, data) =>
      request(producer.request, "POST", route, data);
    const project = await post("projects", {
      title: "交付与接手",
      first_episode: "站台",
    });
    await post("episodes/" + project.episode + "/shots?revision=1", {
      镜号: "A01",
      场: "A",
      场次: { title: "站台" },
      动作: "回头",
      净帧: 24,
    });
    const username = "creator-" + randomUUID().slice(0, 8);
    const password = randomUUID();
    const { id: uid } = await post("accounts", {
      username,
      name: "制作甲",
      password,
    });
    const route = "projects/" + project.id;
    const grant = (role) =>
      request(producer.request, "PUT", route + "/members/" + uid, { role });
    await grant("制作");
    await request(creator.request, "POST", "login", { username, password });
    await request(creator.request, "POST", "password", {
      previous: password,
      password: randomUUID(),
    });

    const board = base + "?project=" + project.id + "&view=tasks";
    await producer.goto(board);
    await click(producer, "＋ 分配任务");
    const form = producer.getByRole("dialog");
    await form.getByLabel("任务名称").fill("站台动效交片");
    await form.getByLabel("制作环节").selectOption("视频");
    const requirement = form.locator("select[name=requirement]");
    assert.equal(await requirement.inputValue(), "视频");
    assert.ok(await requirement.isDisabled());
    await form.getByLabel("负责人").selectOption(uid);
    await form.getByLabel(/^分集/).selectOption(project.episode);
    await click(producer, "分配任务");
    assert.ok(await form.locator("select[name=shot_id]:invalid").count());
    const [shot] = await form
      .getByLabel("关联镜头")
      .selectOption({ label: "A01" });
    await click(producer, "分配任务");
    await form.locator(".taskDetail").waitFor();
    await click(producer, "关闭");

    await creator.goto(board);
    await creator.locator(".ticket", { hasText: "站台动效交片" }).click();
    await click(creator, "开始制作");
    const submit = button(creator, "提交验收");
    await submit.waitFor();
    assert.ok(await submit.isDisabled());
    await creator.locator(".taskDelivery summary").click();
    await creator
      .locator(".taskUpload input[type=file]")
      .setInputFiles(process.env.TEST_VIDEO);
    await click(creator, "上传并选中");
    const pick = creator.locator("select[name=delivery_id]");
    await creator.waitForFunction(
      () => !!document.querySelector("select[name=delivery_id]")?.value,
    );
    const version = await pick.inputValue();
    await pick.selectOption("");
    assert.ok(await submit.isDisabled());
    await pick.selectOption(version);
    await creator.getByLabel("处理说明").fill("交付镜头 A01");
    await submit.click();
    await creator
      .locator(".deliveryLine", { hasText: "V1 · 待审核" })
      .waitFor();
    const detail = creator.locator("dialog");
    assert.ok(await detail.evaluate((el) => el.scrollWidth <= el.clientWidth));
    assert.equal(await button(creator, "验收通过").count(), 0);

    await producer.reload();
    await producer.locator(".ticket", { hasText: "站台动效交片" }).click();
    const accept = button(producer, "验收通过");
    assert.ok(await accept.isDisabled());
    assert.ok(
      (await producer.locator(".taskDelivery a").getAttribute("href")).endsWith(
        "&version=" + version,
      ),
    );
    const review = async (action) => {
      const queue = await request(producer.request, "GET", route + "/reviews");
      const target = queue.shots.find((s) => s.id === shot);
      await post(
        "episodes/" +
          project.episode +
          "/shots/" +
          shot +
          "/versions/" +
          version +
          "/reviews?revision=" +
          target.revision,
        { action, message: "请核对运动方向" },
      );
    };
    // Verify the real browser controls across production, read-only and review roles.
    const screening =
      base +
      "?project=" +
      project.id +
      "&view=reviews&shot=" +
      shot +
      "&version=" +
      version;
    await creator.goto(screening);
    await button(creator, "添加意见").waitFor();
    assert.equal(await button(creator, "通过").count(), 0);
    await grant("制片");
    await creator.reload();
    await creator.getByText(/这是你交付的版本/).waitFor();
    assert.equal(await button(creator, "通过并采用").count(), 0);
    assert.equal(await button(creator, "通过").count(), 0);
    await grant("制作");
    const director = await (await browser.newContext()).newPage();
    director.setDefaultTimeout(7000);
    director.on("pageerror", (e) => errors.push(e.message));
    const account = {
      username: "director-" + randomUUID().slice(0, 8),
      password: randomUUID(),
    };
    const { id: did } = await post("accounts", { name: "审核乙", ...account });
    const roleForDirector = (role) =>
      request(producer.request, "PUT", route + "/members/" + did, { role });
    await roleForDirector("只读");
    await request(director.request, "POST", "login", account);
    await request(director.request, "POST", "password", {
      previous: account.password,
      password: randomUUID(),
    });
    await director.goto(screening);
    await director.locator(".versionTabs .on").waitFor();
    assert.equal(await director.locator(".decision").count(), 0);
    await roleForDirector("审核");
    await director.reload();
    await button(director, "通过").waitFor();
    assert.equal(await button(director, "通过并采用").count(), 0);
    await click(director, "通过");
    await director.locator(".versionTabs .on", { hasText: "已通过" }).waitFor();
    await producer.reload();
    await click(producer, "验收通过");
    await producer
      .locator(".taskDetail .label", { hasText: "已完成" })
      .waitFor();
    assert.ok(
      (
        await producer.locator(".deliveryHistory").first().getAttribute("href")
      ).endsWith("&version=" + version),
    );

    await review("退回返工");
    await producer.goto(board);
    const openHandoff = async () => {
      await producer
        .locator(".taskFilters")
        .getByRole("button", { name: /待接手/ })
        .click();
      await producer.locator(".ticket", { hasText: "视频返工" }).click();
      await producer.locator(".taskHandoff").waitFor();
    };
    await openHandoff();
    await form.locator("select[name=owner_id]").selectOption(uid);
    await click(producer, "确认分配");
    await form.locator(".taskHandoff").waitFor({ state: "hidden" });
    await form
      .locator(".history")
      .getByText("改派任务", { exact: true })
      .waitFor();
    await creator.goto(board);
    await creator.locator(".ticket", { hasText: "视频返工" }).click();
    assert.equal(await button(creator, "改派任务").count(), 0);
    await grant(null);
    assert.equal(
      (await creator.request.get(api + route + "/tasks")).status(),
      403,
    );

    await producer.goto(board);
    await openHandoff();
    await form
      .locator(".history")
      .getByText("待接手", { exact: true })
      .waitFor();
    const { user } = await request(producer.request, "GET", "session");
    await form.locator("select[name=owner_id]").selectOption(user.id);
    await click(producer, "确认分配");
    await form.locator(".taskHandoff").waitFor({ state: "hidden" });
    assert.equal(
      await form
        .locator(".history")
        .getByText("改派任务", { exact: true })
        .count(),
      2,
    );
    await click(producer, "关闭");
    await click(producer, "Switch to English");
    await click(producer, "Unassigned");
    assert.equal(await producer.locator(".ticket").count(), 0);
    await click(producer, "All");
    await producer.locator(".ticket", { hasText: "Video rework" }).click();
    await form
      .locator(".history")
      .getByText("Unassigned", { exact: true })
      .waitFor();
    assert.deepEqual(errors, []);
  },
);
