import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { isEnglish, tr } from "./i18n";
import { read } from "./api";
import { Icon } from "./Navigation";
import { ClientPicker, Copy } from "./AIControls";
import { clientInfo, type AIClient } from "./aiClients";
import {
  installCommand,
  pluginPath,
  verifiedDownload,
  verifyManifest,
  type Archive,
  type Operation,
  type PluginManifest,
} from "./pluginDownloads";
import "./plugins.css";

const say = (zh: string, en: string) => (isEnglish() ? en : zh);
const tools = { codex: "codex", claude: "claude", antigravity: "agy" };
const commands = {
  codex: "$drama-studio:zhiguang",
  claude: "/drama-studio:zhiguang",
  antigravity: "/zhiguang",
};

export function PluginCenter({
  client,
  select,
  manage,
}: {
  client: AIClient;
  select: (c: AIClient) => void;
  manage: () => void;
}) {
  const { data, error, refetch } = useQuery({
    queryKey: ["native-plugin", client],
    queryFn: async () =>
      verifyManifest(
        await read<PluginManifest>(pluginPath(client)),
        client,
        location.origin,
      ),
    retry: false,
  });
  return (
    <div className="pluginCenter">
      <div className="row modes">
        <ClientPicker client={client} select={select} />
        <button className="plain" onClick={manage}>
          <Icon name="lock" />
          {say("管理密钥", "Manage keys")}
        </button>
      </div>
      {error ? (
        <div role="alert">
          {say(
            "无法核对插件版本和站点。请使用本机地址或已配置的 HTTPS 域名。",
            "Could not verify the plugin version and site. Use localhost or the configured HTTPS domain.",
          )}{" "}
          <button onClick={() => refetch()}>{tr("刷新")}</button>
        </div>
      ) : data ? (
        <PluginActions key={client} data={data} refresh={() => refetch()} />
      ) : (
        <small role="status">
          {say("正在核对插件包…", "Checking plugin package…")}
        </small>
      )}
    </div>
  );
}

function PluginActions({
  data,
  refresh,
}: {
  data: PluginManifest;
  refresh: () => void;
}) {
  const { client, version, origin } = data;
  const [action, setAction] = useState<Operation>("install");
  const [state, status] = useState<"ready" | "busy" | "failure" | Archive>(
    "ready",
  );
  const [windows, setWindows] = useState(() =>
    navigator.userAgent.includes("Windows"),
  );
  const actions = {
    install: [
      say("安装", "Install"),
      say("下载安装包", "Download installer"),
      "download",
    ],
    update: [
      say("更新", "Update"),
      say("下载更新包", "Download updater"),
      "refresh",
    ],
    uninstall: [
      say("卸载", "Uninstall"),
      say("下载卸载包", "Download uninstaller"),
      "uninstall",
    ],
  } as const;
  const archive: Archive = (action + ".zip") as Archive;
  const command = installCommand(data, action, windows);
  const busy = state === "busy";
  const remove = action === "uninstall";
  const native = state === "native.zip";
  async function download(file: Archive) {
    status("busy");
    try {
      await verifiedDownload(data, file);
      status(file);
    } catch {
      status("failure");
    }
  }
  return (
    <>
      <div className="pluginBox">
        <div className="pluginBrand">
          <img width="42" height="42" src="/zhiguang.svg" alt="" />
          <div>
            <h3>
              {say("织光", "Drama Studio")} <span> / </span>{" "}
              {clientInfo[client].name}
            </h3>
            <small>
              {data.skills} {say("项官方技能", "official skills")} · MCP HTTP ·{" "}
              {origin}
            </small>
          </div>
          <span
            className="pluginVersion"
            title={say("站点发布版本", "Site release")}
          >
            v{version}
          </span>
        </div>
        <div
          role="group"
          className="pluginActions"
          aria-label={say("插件操作", "Plugin actions")}
        >
          {(Object.keys(actions) as Operation[]).map((op) => (
            <button
              key={op}
              type="button"
              disabled={busy}
              aria-pressed={action === op}
              onClick={() => {
                setAction(op);
                status("ready");
              }}
            >
              <Icon name={actions[op][2]} />
              {actions[op][0]}
            </button>
          ))}
        </div>
        <p>
          {remove
            ? say(
                "只移除本工具安装的织光插件和专属市场。项目、素材和密钥保留，停用密钥请前往「密钥与记录」。",
                "Removes only this managed plugin and its local marketplace. Projects, media and keys stay intact. Revoke keys in Keys & activity.",
              )
            : action === "update"
              ? say(
                  "将本机受管插件更新到此站点发布的版本。已是同版时刷新注册，检测到本地文件被修改会停止。",
                  "Refresh the managed plugin from this site. Local edits block the update, even for the same version.",
                )
              : say(
                  "在当前系统用户下安装插件与技能。安装包不含密钥。已手动配置同名服务或技能时，先检查重复项。",
                  "Install the plugin and skills for your OS user. No keys are included. Check for existing manual MCP servers or skills first.",
                )}
        </p>
        <div className="pluginDownload">
          <button
            type="button"
            disabled={busy}
            className={remove ? "pluginRemove" : "primary"}
            onClick={() => download(archive)}
          >
            <Icon name="download" />
            {busy ? say("校验中…", "Verifying…") : actions[action][1]}
          </button>
          <Copy
            key={command}
            text={command}
            label={say("复制一行命令", "Copy one-line command")}
          />
          <small>
            {say("需安装", "Requires")} Python 3.9+ · {tools[client]} CLI
          </small>
        </div>
        {state === "failure" && (
          <div role="alert">
            {say(
              "下载或校验失败，请刷新后重试。",
              "Download or verification failed. Refresh and retry.",
            )}{" "}
            <button
              onClick={() => {
                status("ready");
                refresh();
              }}
            >
              {tr("刷新")}
            </button>
          </div>
        )}
        {(state === archive || native) && (
          <p role="status">
            {native
              ? say(
                  "原生包校验通过，已发起下载。",
                  "Native archive verified. Download started.",
                )
              : say(
                  "校验通过，已发起下载。请在客户端电脑上解压运行。",
                  "Verified. Download started. Extract and run on the client computer.",
                )}
          </p>
        )}
      </div>
      <div className="pluginGuide">
        <div className="row modes">
          <h3>{say("在客户端电脑上完成", "Finish on the client computer")}</h3>
          {!remove && (
            <Copy
              label={say("复制检查指令", "Copy setup check")}
              text={
                commands[client] +
                say(
                  " 调用 get_project 核对当前项目和权限，仅查询。",
                  " Call get_project and verify project and scope. Read only.",
                )
              }
            />
          )}
        </div>
        <p>
          {say("解压后，macOS 双击 ", "After extracting, double-click ")}
          <code>{action}.command</code>
          {say("，Windows 双击 ", " on macOS or ")}
          <code>{action}.cmd</code>
          {say(
            "。也可直接在终端粘贴上方一行命令。",
            " on Windows. Alternatively, paste the one-line command into a terminal.",
          )}
        </p>
        {remove ? (
          <p>
            {say(
              "重启客户端，在插件列表确认 drama-studio 已移除。",
              "Restart the client and confirm drama-studio is no longer listed.",
            )}
          </p>
        ) : (
          <p>
            {client === "antigravity"
              ? say(
                  "在 /plugin 中填写 STUDIO_TOKEN 并启用插件。",
                  "Set STUDIO_TOKEN under /plugin and enable the plugin. ",
                )
              : say(
                  "为客户端设置 STUDIO_TOKEN 环境变量，重启后运行 ",
                  "Set STUDIO_TOKEN in the client environment. Restart and run ",
                )}
            {client === "antigravity" && say("运行 ", "Run ")}
            <code>{commands[client]}</code>
            {say(" 核对项目和权限。", " to verify your project and access.")}
          </p>
        )}
      </div>
      <details className="pluginDetails">
        <summary>
          {say(
            "查看命令、校验值与原生包",
            "Command, checksums and native archive",
          )}
        </summary>
        <div
          role="group"
          className="aiPicker"
          aria-label={say("命令平台", "Command platform")}
        >
          <button aria-pressed={!windows} onClick={() => setWindows(false)}>
            macOS / Linux
          </button>
          <button aria-pressed={windows} onClick={() => setWindows(true)}>
            Windows
          </button>
        </div>
        <pre>{command}</pre>
        <small>
          {say(
            "命令先校验管理工具，再调用本机 CLI。只运行来自可信站点的安装包和命令。",
            "The command verifies the manager before invoking the local CLI. Only run packages and commands from trusted sites.",
          )}
        </small>
        <p>
          {archive} · SHA-256 <code>{data.sha256[archive]}</code>
        </p>
        <button
          className="plain"
          disabled={busy}
          onClick={() => download("native.zip")}
        >
          {say("下载纯原生包", "Download native archive")} ↓
        </button>
        <small>
          {say(
            "仅供手动安装，手动安装的副本需自行管理。",
            "For manual installation and maintenance.",
          )}
        </small>
      </details>
    </>
  );
}
