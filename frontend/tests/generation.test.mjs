import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { base, launch } from "./browser.mjs";

test(
  "quote three takes, approve against a budget, play a reel, refine the chosen take and submit for review",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    assert.equal(process.env.STUDIO_GENERATOR_MODE, "local");
    const browser = await launch();
    t.after(() => browser.close());
    const desktop = { width: 1440, height: 920 };
    const page = await browser.newPage({ viewport: desktop });
    page.setDefaultTimeout(12000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const request = async (path, data) => {
      const response = await page.request.fetch(
        base + "api/v1/" + path,
        data ? { method: "POST", data } : {},
      );
      assert.ok(
        response.ok(),
        path + " " + (await response.text()).slice(0, 180),
      );
      return response.json();
    };
    const { id, episode } = await request("projects", {
      title: "潮港试映",
      first_episode: "归航",
    });
    const path = "projects/" + id + "/generation";
    for (const [idx, 动作] of [
      "远处的渡轮驶入港湾",
      "灯塔照亮航道",
    ].entries()) {
      await request("episodes/" + episode + "/shots?revision=" + (idx + 1), {
        镜号: "A0" + (idx + 1),
        场: "A",
        净帧: 48,
        动作,
        ...(idx === 0 ? { 场次: { title: "外港" } } : {}),
      });
    }
    const btn = (name) => page.getByRole("button", { name, exact: true });
    const click = (name) => btn(name).click();
    const dialog = page.getByRole("dialog");
    const submit = async () => {
      await dialog.locator('button[type="submit"]').click();
      await dialog.waitFor({ state: "hidden" });
    };
    const fits = async () => {
      for (const width of [375, 768, 1440]) {
        await page.setViewportSize({ width, height: desktop.height });
        assert.ok(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          page.url() + " " + width,
        );
      }
    };
    const shot = (code) =>
      page.locator(".genList button", { hasText: code }).first().click();
    const quote = async (line) => {
      await click("新建三版候选");
      await dialog.getByLabel("临时对白").fill(line);
      await dialog.getByLabel("计费单位").selectOption("USD");
      await submit();
      await btn("审批候选 · USD 15.00").waitFor();
      assert.equal(await page.locator(".genTakes button").count(), 3);
    };
    const approve = async () => {
      await click("审批候选 · USD 15.00");
      await dialog.getByText("审批总额").waitFor();
      await submit();
      await page.waitForFunction(
        () => document.querySelectorAll(".genTakes .genMint").length === 3,
        null,
        { timeout: 45000 },
      );
    };
    await page.goto(base + "?project=" + id);
    await page.getByRole("link", { name: "AI 生成" }).click();
    await btn("新建三版候选").waitFor();
    await fits();
    await quote("我们到家了。");
    await click("审批候选 · USD 15.00");
    await dialog.getByText(/可用预算不足/).waitFor();
    await dialog.locator('button[type="submit"]').click();
    await dialog.getByRole("alert").waitFor();
    assert.equal((await request(path + "/ledger")).total, 0);
    await dialog.getByRole("button", { name: "取消", exact: true }).click();

    await click("预算与对账");
    await page
      .locator(".genAccounts section", { hasText: "USD" })
      .getByRole("button", { name: "调整预算" })
      .click();
    const budget = dialog.getByLabel(/预算上限/);
    await budget.fill("50.49");
    await dialog.getByRole("button", { name: "增加数值" }).click();
    assert.equal(Number(await budget.inputValue()), 50.5);
    await dialog.getByLabel("调整原因").fill("本集预演与精制");
    await submit();
    await page.getByText("USD 50.50", { exact: true }).first().waitFor();
    await click("镜头预演");
    await approve();
    const choices = page.locator(".genTakes button");
    await choices.nth(1).click();
    await page.locator(".genCaption", { hasText: "我们到家了。" }).waitFor();
    const selected = await page
      .locator(".genMonitor video")
      .getAttribute("src");
    const parent = (await request(path)).jobs.find((j) =>
      selected.includes(j.id),
    );
    assert.equal(parent.index, 2);

    await shot("A02");
    await quote("灯塔亮了。");
    await approve();
    await click("逐镜连看 · 2");
    await page.waitForFunction((src) => {
      const video = document.querySelector(".genMonitor video");
      return (
        video?.getAttribute("src") === src &&
        video.currentTime > 0 &&
        !video.paused
      );
    }, selected);
    await page.screenshot({ path: "../.local/generation-preview.png" });
    await page.locator(".genCaption", { hasText: "灯塔亮了。" }).waitFor();
    await btn("逐镜连看 · 2").waitFor();
    await shot("A01");
    assert.equal(
      await page.locator(".genMonitor video").getAttribute("src"),
      selected,
    );
    await click("选为精制");
    await dialog.getByText(/沿用选中候选/).waitFor();
    await fits();
    await submit();
    await btn("批准并执行").waitFor();
    const finalId = new URL(page.url()).searchParams.get("job");
    assert.ok(finalId);
    const final = (await request(path)).jobs.find((j) => j.id === finalId);
    assert.equal(final.stage, "final");
    assert.equal(final.parent_id, parent.id);
    assert.equal(final.seed, parent.seed);
    assert.equal(final.quote, 1000);
    assert.equal(final.state, "待审批");
    await page.reload();
    await click("批准并执行");
    await dialog.getByText("USD 10.00", { exact: true }).first().waitFor();
    await submit();
    await btn("提交回片审核").waitFor({ timeout: 45000 });
    await fits();
    await page.waitForFunction(
      () => document.querySelector(".genMonitor video")?.readyState >= 2,
    );
    await page.screenshot({ path: "../.local/generation-job.png" });
    await click("提交回片审核");
    await submit();
    const link = page.getByRole("link", { name: /查看回片/ });
    await link.waitFor();
    const delivered = (await request(path)).jobs.find((j) => j.id === finalId);
    assert.ok(delivered.version_id);
    assert.ok((await link.getAttribute("href")).includes(delivered.version_id));

    await click("预算与对账");
    await page.getByText("USD 10.50", { exact: true }).waitFor();
    await page.getByLabel("账单状态").selectOption({ label: "已结算" });
    await page.locator(".genEntry").nth(6).waitFor();
    const { accounts, entries } = await request(path + "/ledger");
    assert.equal(entries.length, 7);
    assert.equal(accounts.find((a) => a.unit === "USD").spent, 4000);
    assert.equal(accounts.find((a) => a.unit === "POINTS").spent, 0);
    const [csv] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("link", { name: /CSV/ }).click(),
    ]);
    assert.equal(await csv.failure(), null);
    assert.ok(readFileSync(await csv.path(), "utf8").includes(finalId));
    await page.screenshot({ path: "../.local/generation-budget.png" });
    await click("Switch to English");
    await btn("Budget & ledger").waitFor();
    await fits();
    await click("Jobs");
    await page.getByLabel("Job status").waitFor();
    await fits();
    await click("Previews");
    await btn("Create three drafts").waitFor();
    await fits();
    await click("切换到简体中文");
    assert.equal(await btn("选为精制").count(), 0);
    await quote("第二轮预演");
    await page.getByRole("button", { name: /任务详情/ }).click();
    await click("重新报价");
    await submit();
    await click("驳回申请");
    await dialog.getByLabel("处理原因").fill("镜头运动需要调整");
    await submit();
    await page
      .locator(".genQueue h2 + .genBadge", { hasText: "已驳回" })
      .waitFor();
    await page
      .locator(".genList button", { hasText: "低清候选 B" })
      .first()
      .click();
    await click("取消任务");
    await submit();
    await page
      .locator(".genQueue h2 + .genBadge", { hasText: "已取消" })
      .waitFor();
    assert.equal((await request(path + "/ledger")).total, 7);
    await click("镜头预演");
    await page.getByLabel("候选批次").selectOption({ label: "批次 1" });
    await page.locator(".genMonitor video").waitFor();
    assert.equal(await page.locator(".genTakes .genMint").count(), 3);
    assert.deepEqual(errors, []);
  },
);
