export type AIClient = "codex" | "claude" | "antigravity";

export const clientInfo: Record<
  AIClient,
  { name: string; configFile: string; skillsDir: string; prefix: string }
> = {
  codex: {
    name: "Codex",
    configFile: ".codex/config.toml",
    skillsDir: ".agents/skills",
    prefix: "$",
  },
  claude: {
    name: "Claude Code",
    configFile: ".mcp.json",
    skillsDir: ".claude/skills",
    prefix: "/",
  },
  antigravity: {
    name: "Antigravity",
    configFile: "drama-studio/mcp_config.json",
    skillsDir: ".agents/skills",
    prefix: "/",
  },
};

// Antigravity resolves declared plugin variables through its setup dialog.
export const antigravityManifest = JSON.stringify(
  {
    name: "drama-studio",
    displayName: "Drama Studio",
    description: "Connect to Drama Studio to inspect shots and deliver media.",
    version: "1.0.0",
  },
  null,
  2,
);

export function clientConfig(
  client: AIClient,
  mode: "HTTP" | "stdio",
  origin: string,
  launcher: string,
): string {
  // Accept only a browser origin, never credentials, paths or header templates.
  if (!/^https?:\/\/(?:[\w.-]+|\[[a-f\d:]+\])(?::\d+)?\/?$/i.test(origin))
    return "";
  let site: URL;
  try {
    site = new URL(origin);
  } catch {
    return "";
  }
  const base = site.origin;
  const http = mode === "HTTP";
  // Match the launcher policy in backend/app/mcp_stdio.py.
  if (
    !http &&
    site.protocol === "http:" &&
    !["127.0.0.1", "localhost", "[::1]"].includes(site.hostname)
  )
    return "";
  if (
    !http &&
    (!/^(?:\/|[a-z]:[\\/])[^\\/]/i.test(launcher) ||
      /[\x00-\x1f\x7f$`|;&<>]/.test(launcher))
  )
    return "";

  const endpoint = base + "/api/v1/mcp";
  if (client === "codex") {
    return [
      "[mcp_servers.drama_studio]",
      ...(http
        ? [
            "url = " + JSON.stringify(endpoint),
            'bearer_token_env_var = "STUDIO_TOKEN"',
          ]
        : [
            "command = " + JSON.stringify(launcher),
            'env_vars = ["STUDIO_TOKEN"]',
            "env = { STUDIO_URL = " + JSON.stringify(base) + " }",
          ]),
      "tool_timeout_sec = 180",
    ].join("\n");
  }

  const token = "${STUDIO_TOKEN}";
  const server = {
    ...(client === "claude"
      ? { type: http ? "http" : "stdio" }
      : {
          variables: [
            { name: "STUDIO_TOKEN", title: "Drama Studio API token" },
          ],
        }),
    ...(http
      ? {
          [client === "claude" ? "url" : "serverUrl"]: endpoint,
          headers: { Authorization: "Bearer " + token },
        }
      : {
          command: launcher,
          args: [],
          env: { STUDIO_URL: base, STUDIO_TOKEN: token },
        }),
  };
  return JSON.stringify({ mcpServers: { drama_studio: server } }, null, 2);
}
