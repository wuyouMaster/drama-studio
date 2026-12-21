import assert from "node:assert/strict";
import test from "node:test";
import { sample, launch, base, seekReviewSource } from "./browser.mjs";

test(
  "project, episode, edits, uploads, comparisons and recovery",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage({ viewport: { width: 1200, height: 900 } });
    p.setDefaultTimeout(4500);
    const errors = [];
    p.on("pageerror", (e) => errors.push(String(e)));
    p.on("dialog", (d) => d.accept());
    p.on("response", async (r) => {
      if (r.status() >= 400)
        console.log(r.url(), r.status(), await r.text().catch(() => ""));
    });
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).click();
    const field = (name) => p.locator('dialog [name="' + name + '"]');
    const ready = (text) =>
      p.getByText(text, { exact: true }).first().waitFor();
    const save = async (name) => {
      await p.locator("dialog button[type=submit]").click();
      await ready(name);
    };
    await p.goto(base);
    await p.locator("header button.primary").click();
    await field("title").fill("制作验证");
    await save("制作验证");
    await p.locator(".sectionHead .primary").click();
    await field("title").fill("雨夜");
    await save("本集暂无分镜");
    await p.locator(".tools .primary").click();
    await field("场").fill("S1");
    await field("title").fill("初见");
    await field("镜号").fill("001");
    await field("动作").fill("回头");
    await save("001");
    await click("编辑分镜");
    await field("台词").fill("下雨了");
    const frames = field("净帧");
    const steps = p.locator(".numberControl", {
      has: p.locator('[name="净帧"]'),
    });
    await frames.fill("84");
    await steps.getByRole("button", { name: "增加数值" }).click();
    assert.equal(await frames.inputValue(), "85");
    await ready("净帧 · 3.54 秒");
    await steps.getByRole("button", { name: "减少数值" }).click();
    assert.equal(await frames.inputValue(), "84");
    await frames.fill("1");
    assert.ok(
      await steps.getByRole("button", { name: "减少数值" }).isDisabled(),
    );
    await frames.fill("86400");
    assert.ok(
      await steps.getByRole("button", { name: "增加数值" }).isDisabled(),
    );
    await frames.fill("71");
    await frames.press("ArrowUp");
    assert.equal(await frames.inputValue(), "72");
    await click("声音与连戏");
    await field("接法").fill("接雨声");
    await click("生成参数");
    await field("H3提示").fill("静机位");
    await save("下雨了");
    assert.match(await p.innerText("#view .mono"), /3 秒/);
    await click("编辑场次");
    await field("title").fill("雨夜初见");
    await save("S1 雨夜初见");
    await click("素材版本 · 0");
    for (const [i, color] of ["red", "blue"].entries()) {
      const png = await p.evaluate((c) => {
        let canvas = document.createElement("canvas");
        let ctx = canvas.getContext("2d");
        ctx.fillStyle = c;
        ctx.fillRect(0, 0, 300, 150);
        return canvas.toDataURL().split(",")[1];
      }, color);
      await field("file").setInputFiles({
        name: color + ".png",
        mimeType: "image/png",
        buffer: Buffer.from(png, "base64"),
      });
      await field("note").fill("测试" + i);
      await click("上传新版本");
      await ready("V" + (i + 1));
    }
    assert.equal(await p.locator(".compare img").count(), 2);
    await click("采用");
    await p
      .locator(".compare figure:first-child figcaption")
      .filter({ hasText: "V2" })
      .waitFor();
    await click("采用");
    await p
      .locator(".compare figure:first-child figcaption")
      .filter({ hasText: "V1" })
      .waitFor();
    await click("关闭");
    await p.waitForSelector("#figS img");
    assert.equal(await p.locator("#figE img").count(), 0);
    await p.selectOption("#filter", "multiple");
    await p.fill("#search", "blue.png");
    await ready("1 / 1");
    await p.fill("#search", "");
    await p.selectOption("#filter", "all");
    await p.locator(".tools .primary").click();
    await field("镜号").fill("002");
    await field("动作").fill("转身");
    await save("002");
    await click("编辑分镜");
    await click("前移");
    await ready("1 / 2");
    await click("编辑分镜");
    await click("移出");
    await ready("1 / 1");
    await click("已移出 1");
    await click("恢复");
    await ready("1 / 2");
    await p.setViewportSize({ width: 393, height: 852 });
    assert.ok(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await p.getByRole("link", { name: "← 分集管理" }).click();
    await click("编辑第1集");
    await field("status").selectOption("制作中");
    await save("制作中");
    await click("编辑第1集");
    await click("归档分集");
    await ready("已归档 (1)");
    await click("已归档 (1)");
    await click("编辑第1集");
    await click("恢复分集");
    await ready("制作中");
    await click("编辑项目");
    await field("title").fill("验证通过");
    await save("验证通过");
    assert.deepEqual(errors, []);
  },
);

test(
  "V10 opens an editable draft and retains the source when the shot is renamed",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    const library = await (
      await page.request.get(base + "api/v1/projects")
    ).json();
    if (!sample || !library.some((x) => x.id === sample.project))
      return t.skip("Missing original V10 delivery");
    await page.goto(base + "#" + sample.shot);
    await page.getByText("编辑工作稿 →").click();
    await page.waitForSelector(".tools");
    assert.equal(await page.innerText("#chips .on"), sample.shot);
    await page.getByText("编辑分镜", { exact: true }).click();
    await page.locator('input[name="镜号"]').fill(sample.shot + "Z");
    await page.locator('textarea[name="台词"]').fill("工作稿修改");
    await page.getByText("保存修改").click();
    await page.getByText("工作稿修改", { exact: true }).waitFor();
    await page.goto(base + "#" + sample.shot);
    assert.equal(await page.innerText(".quote"), sample.quote);
    await page.getByText("编辑工作稿 →").click();
    await page.waitForSelector(".tools");
    assert.equal(await page.innerText("#chips .on"), sample.shot + "Z");
    await page.getByText("素材版本 · 2").click();
    await page.waitForSelector(".compare img");
    assert.ok(
      await page
        .locator(".compare img")
        .evaluate((img) => img.decode().then(() => !!img.naturalWidth)),
    );
  },
);

test(
  "link an asset, review a returned video, resubmit and compare the replacement",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage({ viewport: { width: 1320, height: 900 } });
    p.setDefaultTimeout(5500);
    const errors = [];
    p.on("pageerror", (e) => errors.push(String(e)));
    p.on("response", (r) => {
      if (r.status() >= 400) errors.push(r.url() + " " + r.status());
    });
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).click();
    const ready = (text) =>
      p.getByText(text, { exact: true }).first().waitFor();
    const create = async (path, data) => {
      const result = await p.request.post(base + "api/v1/" + path, { data });
      assert.equal(result.status(), 201);
      return result.json();
    };
    const project = await create("projects", { title: "油纸伞" });
    const board = (
      await create("projects/" + project.id + "/episodes", {
        number: 1,
        title: "街口",
      })
    ).id;
    await create("episodes/" + board + "/shots?revision=1", {
      镜号: "A01",
      场: "A",
      场次: { title: "街口" },
      动作: "撑伞",
      净帧: 24,
    });
    const url = base + "?project=" + project.id;
    await p.goto(url + "&view=assets");
    await p.locator("header button.primary").click();
    await p.locator("dialog [name=kind]").selectOption("道具");
    await p.locator("dialog [name=code]").fill("D08");
    await p.locator("dialog [name=name]").fill("油纸伞");
    await p.locator("dialog button[type=submit]").click();
    await p.locator(".resourceDetail h2", { hasText: "油纸伞" }).waitFor();
    await p.goto(base + "?board=" + board + "#A01");
    await click("关联资产");
    await p.getByLabel("搜索关联资产").fill("D08");
    await p.locator(".pick").click();
    await click("保存关联 · 1");
    await p.locator(".linked a", { hasText: "油纸伞" }).waitFor();
    await p.goto(url + "&view=assets");
    await p.locator(".usages a").click();
    await p.getByRole("button", { name: /素材版本 · / }).click();
    await click("视频 · 0");
    await p
      .locator(".upload input[type=file]")
      .setInputFiles(process.env.TEST_VIDEO);
    await click("上传新版本");
    await ready("待审核 ↗");
    assert.equal(
      await p.getByRole("button", { name: "采用", exact: true }).count(),
      0,
    );
    await p.getByText("待审核 ↗").click();
    await seekReviewSource(p, 0.5);
    await p.locator(".screen .linked a", { hasText: "油纸伞" }).waitFor();
    await click("标记当前时间");
    const note = p.locator(".decision textarea");
    await note.fill("伞柄穿帮");
    await click("添加意见");
    await click("▶ 00:00.500");
    await note.fill("换左手持伞");
    await p.locator(".decision [name=owner_id]").selectOption({ index: 1 });
    await p.locator(".decision [name=priority]").selectOption("紧急");
    await click("退回返工");
    await ready("V1 · 待返工");
    assert.equal(
      await p.locator(".decision [name=priority]").inputValue(),
      "紧急",
    );
    await p.goto(url + "&view=reviews&filter=rework");
    await p.locator(".queueItems .on", { hasText: "美术组" }).waitFor();
    await click("开始返工");
    await ready("V1 · 返工中");
    assert.match(await p.innerText(".workTabs .on"), /返工管理/);
    await p
      .locator(".returnUpload [name=file]")
      .setInputFiles(process.env.TEST_VIDEO);
    await p.locator(".returnUpload [name=note]").fill("已换手");
    await click("重交复审");
    await ready("V2 · 待复审");
    await click("与旧版对比");
    assert.equal(await p.locator(".monitors video").count(), 2);
    await click("通过并采用");
    await ready("V2 · 已通过 · 采用");
    await p.reload();
    await ready("V2 · 已通过 · 采用");
    await click("查看原意见");
    await ready("伞柄穿帮");
    await ready("V1 · 已重交");
    assert.equal(await p.locator(".decision .reject").count(), 0);
    await p.setViewportSize({ width: 393, height: 840 });
    assert.ok(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    assert.deepEqual(errors, []);
  },
);

test(
  "V10 inferred props stay tentative until explicitly confirmed",
  { skip: process.env.STUDIO_ISOLATED !== "yes" || !sample },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage();
    p.setDefaultTimeout(5000);
    const path = base + "api/v1/projects/" + sample.project + "/resources";
    const read = async () => (await (await p.request.get(path)).json()).items;
    const assets = await read();
    assert.equal(assets.length, sample.resources);
    const tentative = assets.flatMap((r) =>
      r.uses.filter((u) => u.basis.endsWith("待核")).map((u) => ({ ...u, r })),
    );
    assert.equal(tentative.length, sample.tentative);
    const { board, code, r } = tentative[0];
    assert.equal(r.kind, "道具");
    await p.goto(base + "?board=" + board + "#" + code);
    await p.getByRole("button", { name: "关联资产", exact: true }).click();
    await p.getByLabel("搜索关联资产").fill(r.code);
    await p.getByText("确认关联", { exact: true }).click();
    await p.getByRole("button", { name: /保存关联 · / }).click();
    await p
      .locator(".linked a", { hasText: r.name })
      .filter({ hasNotText: "待核" })
      .waitFor();
    const updated = (await read()).find((x) => x.id === r.id);
    assert.equal(
      updated.uses.find((u) => u.board === board && u.code === code).basis,
      "画面描述 · 已确认",
    );
  },
);

test(
  "fresh project with its first episode, simultaneous uploads, new versions and batch shooting",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage({ viewport: { width: 1360, height: 920 } });
    p.setDefaultTimeout(5000);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("response", async (r) => {
      if (r.status() >= 400)
        console.log(r.url(), r.status(), await r.text().catch(() => ""));
    });
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).click();
    const shotForm = p.locator(".shotUpload");
    const screenshot = async (name) =>
      p.screenshot({ path: "../.local/" + name + ".png" });
    await p.goto(base + "?new=project");
    await p.locator("dialog [name=title]").fill("雨巷");
    await p.locator("dialog [name=first_episode]").fill("故人归");
    await screenshot("manual-create");
    await click("新建项目");
    await shotForm.waitFor();
    await screenshot("manual-upload");
    await p.setViewportSize({ width: 393, height: 850 });
    await screenshot("manual-mobile");
    assert.ok(
      await shotForm.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    );
    await p.setViewportSize({ width: 1360, height: 920 });
    const board = new URL(p.url()).searchParams.get("board");
    const load = async () =>
      (await p.request.get(base + "api/v1/boards/" + board)).json();
    const png = await p.evaluate(
      () => document.createElement("canvas").toDataURL().split(",")[1],
    );
    const frame = {
      name: "first.png",
      buffer: Buffer.from(png, "base64"),
      mimeType: "image/png",
    };
    await p.getByLabel("选择首帧").setInputFiles(frame);
    await p
      .getByLabel("选择尾帧")
      .setInputFiles({ ...frame, name: "tail.png" });
    await p.getByLabel("选择视频").setInputFiles(process.env.TEST_VIDEO);
    await p.waitForFunction(
      () => document.querySelector("[name=frames]")?.value === "24",
    );
    await click("创建并上传");
    await p.locator(".pendingClip").waitFor();
    const initial = await load();
    assert.equal(initial.rows.length, 1);
    assert.equal(initial.rows[0].versions.length, 3);
    assert.equal(initial.rows[0].净帧, 24);
    assert.equal(
      initial.rows[0].versions.find((x) => x.slot === "video").review,
      "待审核",
    );
    await click("上传镜头");
    await p.getByLabel("选择首帧").setInputFiles({ ...frame, name: "v2.png" });
    await click("上传新版本");
    await shotForm.waitFor({ state: "detached" });
    await p.getByText("素材版本 · 4", { exact: true }).waitFor();
    await p.getByRole("link", { name: "← 分集管理" }).click();
    await p.locator(".epActions .uploadEntry").waitFor();
    await screenshot("manual-home");
    await p.locator(".epActions .uploadEntry").click();
    await click("批量建镜");
    const { readFileSync } = await import("node:fs");
    const buffer = readFileSync(process.env.TEST_VIDEO);
    await p.getByLabel("选择多个视频").setInputFiles(
      ["B01", "B02"].map((name) => ({
        name: name + ".webm",
        buffer,
        mimeType: "video/webm",
      })),
    );
    await click("上传 2 镜");
    await p.locator("#chips .on", { hasText: "B01" }).waitFor();
    assert.deepEqual(
      (await load()).rows.map((s) => s.镜号),
      ["A001", "B01", "B02"],
    );
    assert.deepEqual(errors, []);
  },
);

test(
  "manual resource gallery, multiple photos, batch creation and cross-episode shot linking",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage({ viewport: { width: 1360, height: 900 } });
    p.setDefaultTimeout(5000);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("response", async (r) => {
      if (r.status() >= 400)
        console.log(r.url(), r.status(), await r.text().catch(() => ""));
    });
    const api = base + "api/v1/";
    const create = async (path, data) => {
      const response = await p.request.post(api + path, { data });
      assert.equal(response.status(), 201);
      return (await response.json()).id;
    };
    const project = await create("projects", { title: "春雨" });
    for (const [n, name] of ["桥头", "归家"].entries()) {
      const board = await create("projects/" + project + "/episodes", {
        number: n + 1,
        title: name,
      });
      await create("episodes/" + board + "/shots?revision=1", {
        镜号: "A01",
        场: "A",
        场次: { title: name },
        动作: "撑伞",
        净帧: 72,
      });
      await create("episodes/" + board + "/shots?revision=2", {
        镜号: "A02",
        场: "A",
        动作: "回头",
        净帧: 48,
      });
    }
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).click();
    const field = (name) => p.locator("dialog [name=" + name + "]");
    const pics = p.getByLabel("选择参考图", { exact: true });
    const heading = (text) =>
      p.locator(".resourceDetail h2", { hasText: text }).waitFor();
    const url = base + "?project=" + project + "&view=assets";
    const screenshot = (name) =>
      p.screenshot({ path: "../.local/ref-" + name + ".png" });
    await p.goto(url);
    await click("＋ 新增资产");
    await field("name").fill("阿青");
    const file = async (name, color) => ({
      name: name + ".png",
      mimeType: "image/png",
      buffer: Buffer.from(
        await p.evaluate((bg) => {
          const c = document.createElement("canvas");
          const ctx = c.getContext("2d");
          ctx.fillStyle = bg;
          ctx.fillRect(0, 0, c.width, c.height);
          return c.toDataURL().split(",")[1];
        }, color),
        "base64",
      ),
    });
    const front = await file("正面", "teal"),
      back = await file("背面", "navy");
    await pics.setInputFiles([front, back]);
    await click("选择封面 背面.png");
    await click("创建资产");
    await heading("阿青");
    await p.locator('.mainPhoto img[alt="背面.png"]').waitFor();
    await click("上传参考图");
    await pics.setInputFiles([
      await file("侧面", "gray"),
      await file("近景", "olive"),
    ]);
    await click("上传 2 张参考图");
    await p.locator(".galleryStrip button").nth(3).waitFor();
    assert.equal(await p.getAttribute(".mainPhoto img", "alt"), "背面.png");
    await click("查看参考图 3");
    await click("设为封面");
    await p
      .locator(
        '.galleryStrip button[aria-pressed=true][title="侧面.png"]:first-child',
      )
      .waitFor();
    await click("关联分镜");
    await p.getByLabel("选择场次").selectOption({ index: 1 });
    assert.equal(await p.locator(".shotTargets button").count(), 2);
    await p.getByLabel("选择场次").selectOption("");
    await p.getByLabel("搜索分镜").fill("撑伞");
    await click("全选当前结果 · 2");
    await p.getByLabel("搜索分镜").fill("");
    await p.setViewportSize({ width: 393, height: 850 });
    await screenshot("targets-mobile");
    assert.ok(
      await p
        .locator(".resourceTargets")
        .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    );
    await click("保存关联");
    await p.locator(".usages a").nth(1).waitFor();
    await click("关联分镜");
    await p.locator(".shotTargets button").first().click();
    await click("保存关联");
    await p.getByText("关联分镜 · 1", { exact: true }).waitFor();
    await p.setViewportSize({ width: 1360, height: 900 });
    await click("批量建档");
    await pics.setInputFiles([
      await file("石桥", "slategray"),
      await file("纸伞", "orange"),
    ]);
    await p.locator(".batchEntry select").first().selectOption("场景");
    await p.locator(".batchEntry select").last().selectOption("道具");
    await p.setViewportSize({ width: 393, height: 850 });
    await screenshot("batch-mobile");
    assert.ok(
      await p
        .locator(".resourceForm")
        .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    );
    await click("创建 2 项资产");
    await heading("石桥");
    await p.setViewportSize({ width: 1360, height: 900 });
    await click("全部 3");
    await p.locator(".assetCard", { hasText: "阿青" }).click();
    await p.locator(".usages a").click();
    await p.locator(".linked a", { hasText: "阿青" }).waitFor();
    await click("关联资产");
    await p.locator(".pick", { hasText: "纸伞" }).click();
    await p.locator(".pick", { hasText: "石桥" }).click();
    await click("保存关联 · 3");
    await p.locator(".linked a", { hasText: "纸伞" }).waitFor();
    assert.equal(await p.locator(".linked a").count(), 3);
    await p.reload();
    await p.locator(".linked a", { hasText: "石桥" }).waitFor();
    const items = (
      await (
        await p.request.get(api + "projects/" + project + "/resources")
      ).json()
    ).items;
    assert.equal(items.length, 3);
    assert.ok(
      items.every(
        (r) =>
          r.uses.length === 1 &&
          r.uses[0].number === 2 &&
          r.uses[0].code === "A01",
      ),
    );
    if (sample) {
      await p.goto(base + "?project=" + sample.project + "&view=assets");
      await p.locator(".resourceDetail h2").waitFor();
      await p.evaluate(() =>
        Promise.all(
          Array.from(document.images)
            .filter((img) => img.getBoundingClientRect().top < 900)
            .map((img) => img.decode()),
        ),
      );
      await screenshot("library");
      await click("关联分镜");
      await p.getByLabel("选择分集").selectOption({ index: 1 });
      await p.getByLabel("选择场次").selectOption({ index: 1 });
      await p.evaluate(() =>
        Promise.all(
          Array.from(document.querySelectorAll(".shotTargets img")).map((img) =>
            img.decode(),
          ),
        ),
      );
      await screenshot("targets");
      await click("取消");
      const assets = (
        await (
          await p.request.get(api + "projects/" + sample.project + "/resources")
        ).json()
      ).items;
      const refs = await Promise.all(
        assets
          .filter((a) => a.kind === "人物" && a.cover)
          .slice(0, 3)
          .map(async (a) => {
            const resp = await p.request.get(
              api + "resources/" + a.id + "/photos/" + a.cover,
            );
            return {
              name: a.name + "." + a.photos[0].name.split(".").pop(),
              mimeType: resp.headers()["content-type"],
              buffer: await resp.body(),
            };
          }),
      );
      await click("批量建档");
      await pics.setInputFiles(refs);
      await p.evaluate(() =>
        Promise.all(
          [...document.querySelectorAll(".batchEntry img")].map((img) =>
            img.decode(),
          ),
        ),
      );
      await screenshot("batch");
    }
    assert.deepEqual(errors, []);
  },
);

test(
  "project AI keys, isolated OpenAPI, Python delivery, audit and revocation",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const { execFileSync } = await import("node:child_process");
    const { readFileSync } = await import("node:fs");
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage({ viewport: { width: 1360, height: 900 } });
    p.setDefaultTimeout(6000);
    p.on("dialog", (d) => d.accept());
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).click();
    const api = base + "api/v1/";
    const created = await p.request.post(api + "projects", {
      data: { title: "短剧 · AI 制作验证", first_episode: "雨夜归来" },
    });
    assert.equal(created.status(), 201);
    const project = await created.json();
    await p.goto(base + "?project=" + project.id);
    await click("AI 集成中心");
    const dialog = p.getByRole("dialog", { name: "AI 集成中心" });
    await dialog.getByText("尚未创建密钥").waitFor();
    const endpoint = dialog.locator(".endpoint code");
    assert.equal(await endpoint.textContent(), api + "mcp");
    assert.match(
      await dialog.locator("pre").innerText(),
      /bearer_token_env_var = "STUDIO_TOKEN"/,
    );
    await click("MCP · stdio");
    const launcher = dialog.getByLabel("本机启动器路径");
    if (process.env.STUDIO_STDIO_LAUNCHER === "") {
      assert.equal(await launcher.inputValue(), "");
      assert.equal(await dialog.locator("pre").count(), 0);
    } else {
      assert.match(await launcher.inputValue(), /scripts\/studio-mcp$/);
      assert.match(
        await dialog.locator("pre").innerText(),
        /env_vars = \["STUDIO_TOKEN"\]/,
      );
    }
    await click("OpenAPI");
    await dialog.getByText("下载 Python 工具").waitFor();
    await click("MCP · HTTP");
    const download = await p.request.get(api + "ai/studio_cli.py");
    assert.equal(download.status(), 200);
    const script = await download.text();
    const notice = readFileSync("../LICENSE", "utf8")
      .trimEnd()
      .split(/\r?\n/)
      .map((line) => "# " + line)
      .join("\n");
    const source = readFileSync("../backend/app/studio_cli.py", "utf8");
    assert.equal(script, `${source}\n${notice}\n`);
    assert.match(
      await (await p.request.get(api + "ai/guide.md")).text(),
      /Idempotency-Key/,
    );
    await click("密钥与记录");
    await dialog.getByLabel("密钥名称").fill("分镜制作助手");
    await dialog.getByLabel("权限").selectOption("deliver");
    await click("创建密钥");
    const input = dialog.getByLabel("新密钥");
    await input.waitFor();
    assert.equal(await input.getAttribute("type"), "password");
    const token = await input.inputValue();
    assert.ok(token.startsWith("ds_"));
    await click("测试 HTTP 连接");
    await dialog.getByText(/浏览器验证通过.*15 项工具/).waitFor();
    await click("已保存");
    const cli = (...args) =>
      JSON.parse(
        execFileSync("../backend/.venv/bin/python", ["-", ...args], {
          input: script,
          encoding: "utf8",
          env: { ...process.env, STUDIO_URL: base, STUDIO_TOKEN: token },
        }),
      );
    const workspace = cli("project");
    assert.equal(workspace.id, project.id);
    assert.equal(workspace.scope, "deliver");
    const path = api + "ai/episodes/" + project.episode + "/shots";
    const createShot = await p.request.post(path, {
      headers: {
        Authorization: "Bearer " + token,
        "Idempotency-Key": "shot-001",
      },
      data: {
        revision: 1,
        shot: {
          镜号: "A01",
          场: "A",
          场次: { title: "渡口" },
          净帧: 24,
          动作: "回首",
        },
      },
    });
    assert.equal(createShot.status(), 200);
    const shot = cli("shots", project.episode, "--code", "A01").shots[0];
    const revision = cli("shot", shot.id).revision;
    const args = [
      "deliver",
      shot.id,
      "--revision",
      String(revision),
      "--key",
      "render-A01-v1",
      "--video",
      process.env.TEST_LARGE,
      "--note",
      "雨夜归来 · 第一次试拍",
    ];
    const result = cli(...args);
    assert.equal(result.versions[0].review, "待审核");
    assert.deepEqual(cli(...args), result);
    assert.deepEqual(cli("receipt", "render-A01-v1"), result);
    assert.equal(cli("shot", shot.id).versions.length, 1);
    await click("刷新");
    await dialog.getByText("交付素材 · A01").waitFor();
    assert.ok(!(await dialog.innerText()).includes(token));
    await dialog.getByText("文件交换目录").click();
    assert.ok(
      (await dialog.locator(".folderHelp code").textContent()).endsWith(
        workspace.key_id,
      ),
    );
    await dialog.getByText("文件交换目录").click();
    await p.screenshot({ path: "../.local/mcp-connect.png" });
    await p.setViewportSize({ width: 393, height: 852 });
    assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth));
    await p.screenshot({ path: "../.local/mcp-mobile.png" });
    await click("撤销");
    await dialog.getByText("已撤销", { exact: true }).waitFor();
    assert.equal(
      (
        await p.request.get(api + "ai/project", {
          headers: { Authorization: "Bearer " + token },
        })
      ).status(),
      401,
    );

    if (sample) {
      const response = await p.request.post(
        api + "projects/" + sample.project + "/api-keys",
        { data: { name: "原版工作稿只读测试" } },
      );
      const { secret } = await response.json();
      const headers = { Authorization: "Bearer " + secret };
      const get = async (path) => {
        const res = await p.request.get(base.slice(0, -1) + path, { headers });
        assert.equal(res.status(), 200, path);
        return res;
      };
      const refs = await (await get("/api/v1/ai/resources")).json();
      const photo = refs.find((r) => r.photos.length).photos[0];
      assert.match((await get(photo.url)).headers()["content-type"], /^image/);
      const ws = await (await get("/api/v1/ai/project")).json();
      const list = await (
        await get("/api/v1/ai/episodes/" + ws.episodes[0].id + "/shots")
      ).json();
      const first = list.shots.find(
        (s) =>
          s.available_slots.includes("S") &&
          !s.available_slots.includes("video"),
      );
      assert.ok(first);
      const empty = list.shots.find((s) => s.available_slots.length === 0);
      assert.ok(empty);
      assert.deepEqual(
        (await (await get("/api/v1/ai/shots/" + empty.id)).json()).versions,
        [],
      );
      const detail = await (await get("/api/v1/ai/shots/" + first.id)).json();
      assert.ok(detail.script["净帧"]);
      assert.match(
        (await get(detail.versions[0].url)).headers()["content-type"],
        /^image/,
      );
    }
  },
);

test(
  "administrator storage settings and browser OSS direct upload",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage({ viewport: { width: 1340, height: 990 } });
    p.setDefaultTimeout(5000);
    const api = base + "api/v1/";
    const storage = api + "storage";
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).click();
    const modal = p.getByRole("dialog", { name: "存储与加速" });
    const created = await (
      await p.request.post(api + "projects", {
        data: { title: "云端制作", first_episode: "开场" },
      })
    ).json();
    try {
      await p.goto(base + "?project=" + created.id + "&view=storage");
      await modal.getByText("阿里云 OSS", { exact: true }).click();
      await modal.getByLabel("Bucket 名称").fill("demo-studio");
      await modal.getByLabel("AccessKey ID").fill("demo-id");
      await modal.getByLabel("AccessKey Secret").fill("example-key");
      await modal.getByLabel("启用 CDN 下载与播放加速").check();
      await modal.getByLabel("HTTPS 加速域名").fill("media.example.org");
      await modal.getByLabel("A 类 URL 鉴权密钥").fill("example-token");
      await click("保存配置");
      await modal.waitFor({ state: "detached" });
      await click("存储与加速");
      await modal.getByLabel("AccessKey Secret").waitFor();
      assert.equal(await modal.getByLabel("AccessKey Secret").inputValue(), "");
      assert.ok(
        !(await (await p.request.get(storage)).text()).includes("example-key"),
      );
      await p.screenshot({ path: "../.local/oss-config.png" });
      await p.setViewportSize({ width: 393, height: 852 });
      assert.ok(await modal.evaluate((el) => el.scrollWidth <= el.clientWidth));
      await p.screenshot({ path: "../.local/oss-config-mobile.png" });
      await p.setViewportSize({ width: 1340, height: 990 });
      await click("取消");
      // Intercept every cloud request. Neither the fake key nor the sample video leaves this machine.
      let upload, commit;
      await p.route("https://**/*", async (route) => {
        upload = route.request();
        await route.fulfill({
          status: 204,
          headers: { "Access-Control-Allow-Origin": new URL(base).origin },
        });
      });
      await p.route("**/episodes/*/uploads?*", async (route) => {
        commit = route.request();
        await route.fulfill({ status: 409, json: { detail: "测试直传结束" } });
      });
      await p.goto(base + "?board=" + created.episode + "&upload=new");
      await p.getByLabel("选择视频").setInputFiles(process.env.TEST_VIDEO);
      await p.waitForFunction(
        () => document.querySelector("[name=frames]")?.value === "24",
      );
      await click("创建并上传");
      await p.getByText(/测试直传结束/).waitFor();
      assert.equal(
        upload.url(),
        "https://demo-studio.oss-cn-hangzhou.aliyuncs.com/",
      );
      assert.equal(upload.method(), "POST");
      assert.ok(!upload.headers().authorization && !upload.headers().cookie);
      assert.match(upload.postData(), /name="x-oss-signature"/);
      assert.match(upload.postData(), /filename="take.webm"/);
      assert.match(commit.postData(), /name="staged"/);
      assert.doesNotMatch(commit.postData(), /filename=/);
    } finally {
      await p.request.put(storage, { data: { mode: "local" } });
    }
  },
);

test(
  "multipart resume, HLS ranges and seeking, media cleanup and regeneration",
  { skip: !process.env.TEST_LARGE, timeout: 60000 },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const p = await browser.newPage({ viewport: { width: 1320, height: 930 } });
    p.setDefaultTimeout(12000);
    const api = base + "api/v1/";
    const created = await (
      await p.request.post(api + "projects", {
        data: { title: "片场 · 雨巷", first_episode: "重逢" },
      })
    ).json();
    const url = base + "?board=" + created.episode + "&upload=new";
    const parts = [];
    const click = (name) =>
      p.getByRole("button", { name, exact: true }).click();
    let release, done;
    const hold = new Promise((r) => (release = r));
    const first = new Promise((r) => (done = r));
    await p.route("**/storage/transfers/*/parts/*", async (route) => {
      const n = Number(route.request().url().split("/").pop());
      parts.push(n);
      if (parts.length === 1) {
        const response = await route.fetch();
        done();
        await hold;
        await route.fulfill({ response });
      } else await route.continue();
    });
    async function submit() {
      await p.goto(url);
      await p.getByLabel("选择视频").setInputFiles(process.env.TEST_LARGE);
      await p.waitForFunction(
        () => document.querySelector("[name=frames]")?.value === "144",
      );
      await click("创建并上传");
    }
    await submit();
    await p.locator(".partProgress").waitFor();
    await first;
    await click("暂停上传");
    release();
    await p.getByText(/已暂停 · [34]\d%/).waitFor();
    await p.screenshot({ path: "../.local/v9-transfer.png" });
    await submit();
    await p.locator(".pendingClip").waitFor();
    assert.deepEqual(parts, [1, 2, 3]);
    await p.goto(base + "?project=" + created.id + "&view=reviews");
    await p.locator(".filmCover").first().waitFor({ timeout: 30000 });
    const manifests = [];
    const ranges = [];
    p.on("response", (r) => {
      if (r.url().endsWith(".m3u8")) manifests.push(r);
      if (r.url().includes("/assets/") && r.status() === 206)
        ranges.push(r.request().headers().range);
    });
    await p.reload();
    const quality = p.getByLabel("播放清晰度");
    await quality.waitFor();
    const video = p.locator(".monitors video");
    assert.deepEqual(await quality.locator("option").allTextContents(), [
      "自动",
      "原片",
      "480p",
      "360p",
    ]);
    const poster = await p.request.get(
      base.slice(0, -1) + (await video.getAttribute("poster")),
    );
    assert.equal(poster.headers()["content-type"], "image/jpeg");
    await p.waitForFunction(
      () => document.querySelector(".monitors video")?.readyState >= 2,
    );
    assert.equal(await quality.inputValue(), "auto");
    assert.ok(manifests.length >= 2);
    const variant = await manifests[1].text();
    assert.equal(variant.match(/#EXTINF:/g).length, 3);
    assert.match(variant, /#EXT-X-MAP/);
    assert.ok(
      ranges.some((h) => /^bytes=\d+-\d+$/.test(h)),
      ranges.join(","),
    );
    await video.evaluate(async (el) => {
      el.muted = true;
      await el.play();
    });
    await p.waitForFunction(
      () => document.querySelector(".monitors video")?.currentTime > 0.2,
    );
    await video.evaluate((el) => el.pause());
    await p.screenshot({ path: "../.local/v9-hls.png" });
    await video.evaluate((el) => {
      el.currentTime = 4.25;
    });
    await p.waitForFunction(() => {
      const el = document.querySelector(".monitors video");
      return (
        !el.seeking &&
        el.readyState >= 2 &&
        Math.abs(el.currentTime - 4.25) < 0.06
      );
    });
    assert.equal(await quality.inputValue(), "auto");
    await p.waitForFunction(
      () => document.querySelector(".monitors video")?.readyState >= 1,
    );
    await video.evaluate((el) => {
      el.currentTime = 0.72;
      el.playbackRate = 1.25;
    });
    for (const [label, height] of [
      ["360p", 360],
      ["480p", 480],
      ["原片", 540],
    ]) {
      await quality.selectOption({ label });
      await p.waitForFunction((h) => {
        const el = document.querySelector(".monitors video");
        return (
          el.videoHeight === h &&
          Math.abs(el.currentTime - 0.72) < 0.06 &&
          el.playbackRate === 1.25
        );
      }, height);
      const res = await p.request.get(await video.evaluate((el) => el.src), {
        headers: { Range: "bytes=0-31" },
      });
      assert.equal(res.status(), 206);
      assert.equal((await res.body()).length, 32);
    }
    await p.setViewportSize({ width: 393, height: 852 });
    await p.screenshot({ path: "../.local/v9-player-mobile.png" });
    assert.ok(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await click("标记当前时间");
    await p.getByText(/00:00\.720/).waitFor();
    const bad = await quality
      .locator("option", { hasText: "360p" })
      .getAttribute("value");
    await p.route("**/assets/" + bad, (r) => r.abort());
    await quality.selectOption({ label: "360p" });
    await p.getByText("播放出错，已切回原片").waitFor();
    await p.waitForFunction(
      () => document.querySelector(".monitors video")?.videoHeight === 540,
    );
    await p.unroute("**/assets/" + bad);
    await p.setViewportSize({ width: 1330, height: 855 });
    await p.getByRole("link", { name: "媒体管理" }).click();
    await p.locator(".mcJob").getByText("已完成").waitFor();
    await p.screenshot({ path: "../.local/v9-jobs.png" });
    await click("存储用量");
    await p.locator(".mcBar", { hasText: "播放文件" }).waitFor();
    await click("核对文件大小");
    await p.getByText("已核对登记文件。").waitFor();
    await p.screenshot({ path: "../.local/v9-usage.png" });
    await click("素材清理");
    await p.setViewportSize({ width: 393, height: 852 });
    await p.locator(".mcChoice", { hasText: "已保存正式文件" }).waitFor();
    await click("全选");
    await p.screenshot({ path: "../.local/v9-clean-mobile.png" });
    assert.ok(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    const startClean = () =>
      p.getByRole("button", { name: /清理所选/ }).click();
    await startClean();
    await click("取消");
    await startClean();
    await click("确认清理");
    await p.getByText(/已清理 3 个文件/).waitFor();
    await click("转码任务");
    await click("重新生成");
    await p.locator(".mcJob").getByText("已完成").waitFor({ timeout: 25000 });
    await p.getByText(/第 2 次/).waitFor();
    await p.screenshot({ path: "../.local/v9-jobs-mobile.png" });
    assert.ok(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
  },
);
