import type { AIClient } from "./aiClients";

export type Operation = "install" | "update" | "uninstall";
export type Archive =
  "native.zip" | "manager.pyz" | "install.zip" | "update.zip" | "uninstall.zip";
export type PluginManifest = {
  origin: string;
  client: AIClient;
  version: string;
  skills: number;
  sha256: Record<Archive, string>;
};

export const pluginPath = (client: AIClient) => "/ai/plugins/" + client;

export function verifyManifest(
  data: PluginManifest,
  client: AIClient,
  origin: string,
) {
  const site = new URL(origin);
  if (
    site.origin !== origin ||
    data.origin !== origin ||
    data.client !== client ||
    !/^https?:\/\/(?:[\w.-]+|\[::1\])(?::\d+)?$/.test(origin) ||
    (site.protocol !== "https:" &&
      !["localhost", "127.0.0.1", "[::1]"].includes(site.hostname)) ||
    !["codex", "claude", "antigravity"].includes(client) ||
    !/^\d+\.\d+\.\d+$/.test(data.version) ||
    !Number.isInteger(data.skills) ||
    !(
      [
        "install.zip",
        "update.zip",
        "uninstall.zip",
        "native.zip",
        "manager.pyz",
      ] as const
    ).every((file) => /^[0-9a-f]{64}$/.test(data.sha256?.[file]))
  )
    throw new Error("Invalid plugin manifest");
  return data;
}

// Only a validated origin, a known operation and a fixed-length content hash
// enter the command. It never includes a project name, workspace path or key.
export function installCommand(
  data: PluginManifest,
  action: Operation,
  windows = false,
) {
  verifyManifest(data, data.client, data.origin);
  if (!["install", "update", "uninstall"].includes(action))
    throw new Error("Unknown operation");
  const url =
    data.origin + "/api/v1" + pluginPath(data.client) + "/manager.pyz";
  return (
    (windows ? "py -3" : "python3") +
    ' -I -c "' +
    [
      "import hashlib,pathlib,subprocess,sys,tempfile,urllib.request",
      "b=urllib.request.urlopen('" + url + "',timeout=30).read(4194304)",
      "hashlib.sha256(b).hexdigest()=='" +
        data.sha256["manager.pyz"] +
        "' or sys.exit('Checksum mismatch')",
      "t=tempfile.TemporaryDirectory()",
      "p=pathlib.Path(t.name)/'studio-plugin.pyz'",
      "p.write_bytes(b)",
      "sys.exit(subprocess.call([sys.executable,'-I',str(p),'" +
        action +
        "']))",
    ].join("; ") +
    '"'
  );
}

export async function verifiedDownload(
  data: PluginManifest,
  filename: Archive,
) {
  const response = await fetch(
    "/api/v1" + pluginPath(data.client) + "/" + filename,
    { cache: "no-store", redirect: "error", credentials: "omit" },
  );
  if (!response.ok) throw Error("Download failed");
  const bytes = await response.arrayBuffer();
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  const hex = Array.from(new Uint8Array(hash), (x) =>
    x.toString(16).padStart(2, "0"),
  ).join("");
  if (hex !== data.sha256[filename]) throw Error("Checksum mismatch");
  const url = URL.createObjectURL(
    new Blob([bytes], { type: "application/zip" }),
  );
  const link = document.createElement("a");
  link.download = ["zhiguang", data.client, data.version, filename].join("-");
  link.href = url;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
