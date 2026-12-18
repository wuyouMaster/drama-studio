import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { base, launch } from "./browser.mjs";
import { installCommand, verifyManifest } from "../src/pluginDownloads.ts";

const digests = Object.fromEntries(
  [
    "install.zip",
    "update.zip",
    "uninstall.zip",
    "native.zip",
    "manager.pyz",
  ].map((f) => [f, "a".repeat(64)]),
);
const example = {
  origin: "https://studio.example",
  client: "codex",
  version: "1.0.0",
  skills: 9,
  sha256: digests,
};
test("installer command pins the manager and disallows command or origin substitution", () => {
  const command = installCommand(example, "update");
  assert.ok(
    command.startsWith('python3 -I -c "') &&
      command.includes(digests["manager.pyz"]),
  );
  assert.ok(
    installCommand(example, "uninstall", true).startsWith('py -3 -I -c "'),
  );
  assert.throws(() => verifyManifest(example, "claude", example.origin));
  assert.throws(() =>
    verifyManifest(example, "codex", "https://other.example"),
  );
  for (const origin of [
    "https://studio.example?arg",
    "http://external.example",
    "https://a:b@studio.example",
    "https://studio.example/;id",
    "https://x.example\n",
  ]) {
    assert.throws(() => installCommand({ ...example, origin }, "install"));
  }
  assert.throws(() =>
    installCommand(
      { ...example, sha256: { ...digests, "manager.pyz": "bad hash" } },
      "install",
    ),
  );
  assert.throws(() => installCommand(example, "remove everything"));
  assert.throws(() =>
    installCommand({ ...example, client: "../claude" }, "install"),
  );
});

test(
  "native plugins download per client, verify digests and keep user keys separate",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const b = await launch();
    t.after(() => b.close());
    const p = await b.newPage({ viewport: { width: 1440, height: 940 } });
    p.setDefaultTimeout(8000);
    const errors = [];
    p.on("pageerror", (e) => errors.push(e.message));
    const created = await p.request.post(base + "api/v1/projects", {
      data: { title: "潮声 · 插件验收", first_episode: "离港" },
    });
    assert.equal(created.status(), 201);
    const { id } = await created.json();
    const route = base + "?project=" + id + "&view=ai&tab=plugins";
    const d = p.getByRole("dialog");
    const root = d.locator(".pluginCenter");
    const click = (name) =>
      root.getByRole("button", { name, exact: true }).click();
    const fits = async () =>
      assert.ok(await d.evaluate((e) => e.scrollWidth <= e.clientWidth));
    await p.goto(route);
    await root.locator(".pluginVersion").waitFor();
    await p.screenshot({ path: "../.local/phase8-plugins.png" });
    await p.context().grantPermissions(["clipboard-read", "clipboard-write"], {
      origin: base,
    });
    for (const [client, label] of Object.entries({
      codex: "Codex",
      claude: "Claude Code",
      antigravity: "Antigravity",
    })) {
      await click(label);
      await root.locator(".pluginBrand").getByText(new RegExp(label)).waitFor();
      const response = await p.request.get(
        base + "api/v1/ai/plugins/" + client,
      );
      const catalog = await response.json();
      assert.equal(catalog.client, client);
      assert.equal(catalog.origin, new URL(base).origin);
      assert.equal(catalog.skills, 9);
      async function download(file, text) {
        const [download] = await Promise.all([
          p.waitForEvent("download"),
          click(text),
        ]);
        assert.equal(
          download.suggestedFilename(),
          ["zhiguang", client, catalog.version, file].join("-"),
        );
        const bytes = readFileSync(await download.path());
        assert.equal(
          createHash("sha256").update(bytes).digest("hex"),
          catalog.sha256[file],
        );
        assert.ok(
          bytes.includes(
            Buffer.from(
              file === "native.zip"
                ? "skills/zhiguang/SKILL.md"
                : "studio-plugin.pyz",
            ),
          ),
        );
      }
      for (const [op, name, button] of [
        ["install", "安装", "下载安装包"],
        ["update", "更新", "下载更新包"],
        ["uninstall", "卸载", "下载卸载包"],
      ]) {
        await click(name);
        await download(op + ".zip", button);
        await click("复制一行命令");
        await root.getByText("已复制", { exact: true }).waitFor();
        const snippet = await p.evaluate(() => navigator.clipboard.readText());
        assert.equal(snippet, installCommand(catalog, op));
        assert.ok(!snippet.includes(id) && !snippet.includes("STUDIO_TOKEN"));
      }
      await root.locator("summary").click();
      await click("Windows");
      assert.equal(
        await root.locator("pre").textContent(),
        installCommand(catalog, "uninstall", true),
      );
      await download("native.zip", "下载纯原生包 ↓");
      await fits();
    }
    await p.route("**/plugins/antigravity/install.zip", (route) =>
      route.fulfill({ body: "corrupted" }),
    );
    await click("安装");
    await click("下载安装包");
    await root.getByRole("alert").waitFor();
    await p.unroute("**/plugins/antigravity/install.zip");
    await click("刷新");
    await click("管理密钥");
    await d.getByLabel("密钥名称").waitFor();
    await d.getByRole("button", { name: "原生插件", exact: true }).click();
    await root.locator(".pluginVersion").waitFor();
    for (const en of [false, true]) {
      if (en) {
        await p.evaluate(() =>
          localStorage.setItem("drama-studio.locale", "en"),
        );
        await p.reload();
        await click("Antigravity");
        await click("Update");
      }
      for (const width of [390, 360, 320]) {
        await p.setViewportSize({ width, height: 860 });
        await fits();
        if (width === 390)
          await p.screenshot({
            path: "../.local/phase8-plugins-" + (en ? "en" : "zh") + ".png",
          });
      }
      await root.locator("summary").click();
      await fits();
      if (en) assert.doesNotMatch(await root.innerText(), /[\u3400-\u9fff]/u);
    }
    assert.deepEqual(errors, []);
  },
);
