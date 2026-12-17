// Used only by the isolated harness. Capture the administrator cookie for separate browser contexts.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { base, launch } from "./browser.mjs";

assert.equal(process.env.STUDIO_ISOLATED, "yes");
assert.equal(base, "http://127.0.0.1:5196/");
const browser = await launch();
try {
  const p = await browser.newPage();
  p.setDefaultTimeout(6000);
  await p.goto(base);
  await p.getByText("设置首位管理员", { exact: true }).waitFor();
  const password = randomUUID();
  const setup = process.env.TEST_SETUP_TOKEN
    ? { setup_token: process.env.TEST_SETUP_TOKEN }
    : {};
  if (setup.setup_token) {
    const rejected = await p.request.post(base + "api/v1/setup", {
      data: {
        name: "测试",
        username: "test",
        password,
        setup_token: "invalid",
      },
    });
    assert.equal(rejected.status(), 403);
  }
  for (const [key, value] of Object.entries({
    name: "美术组",
    username: "studio-admin",
    password,
    repeat: password,
    ...setup,
  })) {
    await p.locator('input[name="' + key + '"]').fill(value);
  }
  await p.getByRole("button", { name: "创建管理员并进入" }).click();
  await p.locator(".home").waitFor();
  const response = await p.request.post(base + "api/v1/setup", {
    data: { name: "第二位", username: "second-admin", password, ...setup },
  });
  assert.equal(response.status(), 409);
  const [cookie] = (await p.context().cookies(base)).filter(
    (c) => c.name === "studio_session",
  );
  assert.ok(cookie.httpOnly);
  process.stdout.write(cookie.value);
} finally {
  await browser.close();
}
