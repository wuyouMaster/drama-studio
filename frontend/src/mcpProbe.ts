// Use the same stateless JSON transport as external HTTP clients. No session
// fallback and no raw server errors, tool output or credentials in the UI.
export async function probeProject(
  token: string,
  project: string,
  signal: AbortSignal,
) {
  let version = "2025-06-18";
  async function send(method: string, params: object, id?: number) {
    const response = await fetch("/api/v1/mcp", {
      method: "POST",
      credentials: "omit",
      cache: "no-store",
      redirect: "error",
      signal,
      headers: {
        Authorization: "Bearer " + token,
        Accept: "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": version,
      },
      body: JSON.stringify({ jsonrpc: "2.0", method, params, id }),
    });
    if ([401, 403].includes(response.status)) throw new Error("denied");
    if (!response.ok) throw new Error("http");
    if (id === undefined) return;
    const data = await response.json();
    if (
      data.jsonrpc !== "2.0" ||
      data.id !== id ||
      data.error ||
      !data.result ||
      data.result.isError
    )
      throw new Error("rpc");
    return data.result;
  }
  const init = await send(
    "initialize",
    {
      protocolVersion: version,
      capabilities: {},
      clientInfo: { name: "drama-studio-check", version: "1.0.0" },
    },
    1,
  );
  if (
    !init.capabilities?.tools ||
    !/^\d{4}-\d{2}-\d{2}$/.test(init.protocolVersion)
  )
    throw new Error("rpc");
  version = init.protocolVersion;
  await send("notifications/initialized", {});
  const { tools } = await send("tools/list", {}, 2);
  if (!Array.isArray(tools) || !tools.some((t) => t.name === "get_project"))
    throw new Error("rpc");
  const { structuredContent: workspace } = await send(
    "tools/call",
    { name: "get_project", arguments: {} },
    3,
  );
  if (
    !workspace?.key_id ||
    !["read", "deliver"].includes(workspace.scope) ||
    (workspace.scope === "deliver") !==
      tools.some((t) => t.name === "deliver_shot")
  )
    throw new Error("rpc");
  if (workspace.id !== project) throw new Error("mismatch");
  return { id: workspace.key_id as string, count: tools.length };
}
