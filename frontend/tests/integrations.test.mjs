import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { base, launch } from "./browser.mjs";
import {
  clientInfo,
  clientConfig,
  antigravityManifest,
} from "../src/aiClients.ts";

test(
  "AI center config, skill packs, scoped MCP checks and small screens",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const b = await launch();
    t.after(() => b.close());
    const p = await b.newPage({ viewport: { width: 1440, height: 950 } });
    const errors = [];
    p.on("pageerror", (err) => errors.push(err.message));
    p.setDefaultTimeout(8000);
    const api = base + "api/v1/";
    const create = async (title) => {
      const res = await p.request.post(api + "projects", {
        data: { title, first_episode: "海上灯火" },
      });
      assert.equal(res.status(), 201);
      return res.json();
    };
    const project = await create("海上灯火 · 制作联调");
    const keys = (id) => api + "projects/" + id + "/api-keys";
    const url = base + "?project=" + project.id + "&view=ai";
    await p.goto(url);
    const d = p.getByRole("dialog");
    const click = (name) =>
      d.getByRole("button", { name, exact: true }).click();
    const fits = async () =>
      assert.ok(await d.evaluate((e) => e.scrollWidth <= e.clientWidth));
    await d.getByText("尚未创建密钥").waitFor();
    const launcher = (await (await p.request.get(keys(project.id))).json())
      .launcher;
    const download = async (locator) => {
      const [file] = await Promise.all([
        p.waitForEvent("download"),
        locator.click(),
      ]);
      return readFileSync(await file.path());
    };
    await p.screenshot({ path: "../.local/phase7-clients.png" });
    for (const [id, info] of Object.entries(clientInfo)) {
      await click(info.name);
      const preview = d.locator("pre");
      assert.equal(
        await preview.textContent(),
        clientConfig(id, "HTTP", base, launcher),
      );
      if (id === "antigravity") {
        for (const [file, expected] of [
          ["plugin.json", antigravityManifest],
          ["mcp_config.json", await preview.textContent()],
        ])
          assert.equal(
            (
              await download(d.locator('a[download="' + file + '"]'))
            ).toString(),
            expected,
          );
      }
      await click("MCP · stdio");
      const localPath = d.getByLabel("本机启动器路径");
      await localPath.fill("../invalid");
      assert.equal(await preview.count(), 0);
      assert.equal(await d.getByText("复制命令").count(), 0);
      const command = launcher || "/opt/drama-studio/scripts/studio-mcp";
      await localPath.fill(command);
      assert.equal(
        await preview.textContent(),
        clientConfig(id, "stdio", base, command),
      );
      await click("MCP · HTTP");
      await click("官方技能");
      await d.getByText(info.prefix + "zhiguang", { exact: true }).waitFor();
      assert.equal(await d.locator(".aiSkill").count(), 9);
      const bundle = await download(d.locator(".skillDownload"));
      assert.ok(
        bundle.includes(Buffer.from(info.skillsDir + "/zhiguang/SKILL.md")),
      );
      assert.ok(
        bundle.includes(Buffer.from(info.skillsDir + "/zg-deliver/SKILL.md")),
      );
      if (id === "codex") {
        await p.screenshot({ path: "../.local/phase7-skills.png" });
        await p
          .context()
          .grantPermissions(["clipboard-read", "clipboard-write"], {
            origin: base,
          });
        await d.locator(".aiSkill").first().getByRole("button").click();
        await d.getByText("已复制").waitFor();
        const text = await p.evaluate(() => navigator.clipboard.readText());
        assert.ok(
          text.startsWith("$zhiguang ") &&
            text.includes(project.id) &&
            text.includes("get_project"),
        );
      }
      await click("客户端配置");
    }
    await click("密钥与记录");
    await d.getByLabel("密钥名称").fill("只读助手");
    await click("创建密钥");
    const token = await d.getByLabel("新密钥").inputValue();
    const methods = [];
    let sentCookies = false;
    p.on("request", (req) => {
      if (req.url() === api + "mcp") {
        methods.push(req.postDataJSON().method);
        if (req.headers().cookie) sentCookies = true;
      }
    });
    await click("测试 HTTP 连接");
    await d.getByText(/浏览器验证通过.*9 项工具/).waitFor();
    assert.deepEqual(methods, [
      "initialize",
      "notifications/initialized",
      "tools/list",
      "tools/call",
    ]);
    assert.equal(sentCookies, false);
    await d.getByText(/最近调用.*MCP HTTP/).waitFor();
    await click("已保存");
    const other = await create("隔离的其他项目");
    const otherKey = await (
      await p.request.post(keys(other.id), { data: { name: "其他项目助手" } })
    ).json();
    for (const [value, message] of [
      [otherKey.secret, "密钥属于其他项目"],
      ["ds_invalid", "密钥无效"],
      [token, "浏览器验证通过"],
    ]) {
      const entry = d.getByLabel("测试密钥");
      await entry.fill(value);
      await click("测试 HTTP 连接");
      await d.getByText(new RegExp(message)).waitFor();
      assert.equal(await entry.inputValue(), "");
    }
    await p.screenshot({ path: "../.local/phase7-keys.png" });
    p.once("dialog", (d) => d.accept());
    await click("撤销");
    await d.getByText("已撤销", { exact: true }).waitFor();
    assert.equal(await d.getByText(/浏览器验证通过/).count(), 0);
    await click("客户端配置");
    assert.ok(!(await d.innerHTML()).includes(token));
    assert.ok(
      await p.evaluate(
        (k) =>
          ![localStorage, sessionStorage].some((s) =>
            JSON.stringify(s).includes(k),
          ),
        token,
      ),
    );
    await p.setViewportSize({ width: 360, height: 800 });
    for (const en of [false, true]) {
      if (en) {
        await p.evaluate(() =>
          localStorage.setItem("drama-studio.locale", "en"),
        );
        await p.reload();
        await p
          .getByRole("dialog", { name: "AI integration center" })
          .waitFor();
      }
      await click("Antigravity");
      await fits();
      await p.screenshot({
        path: "../.local/phase7-mobile-" + (en ? "en" : "zh") + ".png",
      });
      await click(en ? "Skills" : "官方技能");
      await d.getByText("/zg-assets").waitFor();
      await fits();
      await click(en ? "Keys & activity" : "密钥与记录");
      await fits();
    }
    assert.deepEqual(errors, []);
  },
);
