import test from "node:test";
import assert from "node:assert/strict";
import {
  antigravityManifest,
  clientConfig,
  clientInfo,
} from "../src/aiClients.ts";

const origin = "https://studio.example:8443";
const launcher = '/opt/示例 "Studio"/scripts/studio-mcp';
const endpoint = origin + "/api/v1/mcp";

test("Codex TOML references STUDIO_TOKEN and quotes the stdio path", () => {
  assert.equal(
    clientConfig("codex", "HTTP", origin, launcher),
    `[mcp_servers.drama_studio]
url = "${endpoint}"
bearer_token_env_var = "STUDIO_TOKEN"
tool_timeout_sec = 180`,
  );
  assert.equal(
    clientConfig("codex", "stdio", origin, launcher),
    String.raw`[mcp_servers.drama_studio]
command = "/opt/示例 \"Studio\"/scripts/studio-mcp"
env_vars = ["STUDIO_TOKEN"]
env = { STUDIO_URL = "${origin}" }
tool_timeout_sec = 180`,
  );
  assert.equal(clientInfo.codex.prefix, "$");
  assert.equal(clientInfo.codex.skillsDir, ".agents/skills");
});

for (const client of ["claude", "antigravity"]) {
  test(`${client} uses its native MCP transport fields and credential source`, () => {
    const server = (mode) =>
      JSON.parse(clientConfig(client, mode, origin + "/", launcher)).mcpServers
        .drama_studio;
    const remote = server("HTTP");
    const local = server("stdio");
    assert.deepEqual(remote.headers, {
      Authorization: "Bearer ${STUDIO_TOKEN}",
    });
    assert.equal(remote.command, undefined);
    assert.equal(local.command, launcher);
    assert.deepEqual(local.args, []);
    assert.deepEqual(local.env, {
      STUDIO_TOKEN: "${STUDIO_TOKEN}",
      STUDIO_URL: origin,
    });
    assert.equal(clientInfo[client].prefix, "/");
    if (client === "claude") {
      assert.equal(remote.type, "http");
      assert.equal(remote.url, endpoint);
      assert.equal(local.type, "stdio");
      assert.equal(clientInfo.claude.configFile, ".mcp.json");
      assert.equal(clientInfo.claude.skillsDir, ".claude/skills");
    } else {
      assert.equal(remote.serverUrl, endpoint);
      for (const config of [remote, local]) {
        assert.deepEqual(
          config.variables.map((v) => v.name),
          ["STUDIO_TOKEN"],
        );
      }
      const manifest = JSON.parse(antigravityManifest);
      assert.equal(manifest.name, "drama-studio");
      assert.equal(
        clientInfo.antigravity.configFile,
        manifest.name + "/mcp_config.json",
      );
      assert.equal(clientInfo.antigravity.skillsDir, ".agents/skills");
    }
  });
}

test("configuration accepts localhost and absolute Windows paths without leaking a launcher into HTTP", () => {
  const host = "http://[::1]:8080";
  const path = String.raw`C:\Program Files\studio\launcher.exe`;
  for (const client of Object.keys(clientInfo)) {
    assert.ok(
      clientConfig(client, "stdio", host, path).includes(JSON.stringify(path)),
    );
    const http = clientConfig(client, "HTTP", host, "");
    assert.ok(http.includes(host + "/api/v1/mcp"));
    assert.equal(clientConfig(client, "HTTP", host, launcher), http);
  }
});

test("rejects embedded credentials, extra configuration and environment expansion in executable paths", () => {
  for (const client of Object.keys(clientInfo)) {
    for (const invalid of [
      "file:///tmp",
      "https://user:password@studio.example",
      origin + "/project?token=example",
      origin + "#fragment",
      origin + "\n[additional_server]",
      "https://${OTHER_TOKEN}.example",
      "https://studio.example:99999",
    ]) {
      for (const mode of ["HTTP", "stdio"]) {
        assert.equal(clientConfig(client, mode, invalid, launcher), "");
      }
    }
    assert.equal(
      clientConfig(client, "stdio", "http://studio.example", launcher),
      "",
    );
    for (const invalid of [
      "",
      "../studio-mcp",
      "/opt/studio-mcp; echo",
      "/opt/${OTHER_TOKEN}/studio-mcp",
      '/opt/studio-mcp"\n[additional_server]',
    ]) {
      assert.equal(clientConfig(client, "stdio", origin, invalid), "");
    }
  }
});
