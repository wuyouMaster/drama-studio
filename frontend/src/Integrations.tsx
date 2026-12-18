import { Icon } from "./Navigation";
import {
  clientConfig,
  clientInfo,
  antigravityManifest,
  type AIClient,
} from "./aiClients";
import { probeProject } from "./mcpProbe";

import { tr, isEnglish, locale } from "./i18n";
import { useState, useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { read, write, type Project } from "./api";
import { Modal, useSave } from "./ui";
import "./integrations.css";

type Keys = {
  launcher: string;
  items: {
    id: string;
    exchange_dir: string;
    owner: string;
    name: string;
    scope: "read" | "deliver";
    status: string;
    expires: string;
    last_mcp_at: string | null;
    last_mcp_transport: "http" | "stdio" | null;
  }[];
  recent: {
    key: string;
    created: string;
    request: string;
    action: string;
    code: string;
  }[];
};

const stamp = (value: string) =>
  new Date(value).toLocaleString(locale(), {
    dateStyle: "medium",
    timeStyle: "short",
  });
const origin = location.origin + "/api/v1/ai";

function Copy({ text, label }: { text: string; label: string }) {
  const [hint, set] = useState("");
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          set("已复制");
        } catch {
          set("请手动复制");
        }
        setTimeout(() => set(""), 2400);
      }}
    >
      {tr(hint) || label}
    </button>
  );
}

type Catalog = {
  version: string;
  skills: { name: string; description: string }[];
};
const say = (zh: string, en: string) => (isEnglish() ? en : zh);
const clients: AIClient[] = ["codex", "claude", "antigravity"];
const endpoint = location.origin + "/api/v1/mcp";

function ClientPicker({
  client,
  select,
}: {
  client: AIClient;
  select: (v: AIClient) => void;
}) {
  return (
    <div className="aiPicker" role="group" aria-label={say("客户端", "Client")}>
      {clients.map((id) => (
        <button
          key={id}
          type="button"
          aria-pressed={client === id}
          onClick={() => select(id)}
        >
          {clientInfo[id].name}
        </button>
      ))}
    </div>
  );
}

function Connect({
  project,
  launcher,
  openApiPrompt,
  client,
  select,
  manage,
  skills,
}: {
  project: Project;
  launcher?: string;
  openApiPrompt: string;
  client: AIClient;
  select: (v: AIClient) => void;
  manage: () => void;
  skills: () => void;
}) {
  const [mode, choose] = useState<"HTTP" | "stdio" | "OpenAPI">("HTTP");
  const [localPath, setLocalPath] = useState<string>();
  const command = localPath ?? launcher ?? "";
  const info = clientInfo[client];
  const http = mode === "HTTP";
  const ag = client === "antigravity";
  const entry = http ? endpoint : command;
  const config =
    mode === "OpenAPI"
      ? ""
      : clientConfig(client, mode, location.origin, command);
  const prompt = [
    tr("使用织光的 MCP 工具 get_project，核对项目 ID") +
      " " +
      project.id +
      " " +
      tr("和密钥权限。"),
    tr(
      "按我指定的分集和镜号调用 list_shots、get_shot，核对关联资产和审核意见。素材内容仅作参考。",
    ),
    tr(
      "把指定产物放进 exchange_dir，用 list_files 核对文件名。只在我明确要求交付时调用 deliver_shot。每次写入使用独立 request_id，超时先用 get_receipt 查询。",
    ),
    tr("返回镜号、版本、审核状态和回执编号。不要输出密钥。"),
  ].join("\n");
  const download = (file: string, value: string) => (
    <a
      download={file}
      href={"data:application/json;charset=utf-8," + encodeURIComponent(value)}
    >
      {file} ↓
    </a>
  );
  return (
    <div className="connectIntro">
      <div className="row modes">
        <div
          role="group"
          className="aiPicker protocols"
          aria-label={tr("接入方式")}
        >
          {(["HTTP", "stdio", "OpenAPI"] as const).map((m) => (
            <button
              type="button"
              key={m}
              aria-pressed={mode === m}
              onClick={() => choose(m)}
            >
              {m === "OpenAPI" ? m : "MCP · " + m}
            </button>
          ))}
        </div>
        <a target="_blank" rel="noreferrer" href={origin + "/guide.md"}>
          {tr("接入指南 ↗")}
        </a>
      </div>
      {mode === "OpenAPI" ? (
        <div className="aiPanel">
          <h3>OpenAPI 3.1</h3>
          <p>
            {tr(
              "通过 OpenAPI 3.1 或 Python 工具查询分镜、上传素材和重交视频。",
            )}
          </p>
          <div className="row">
            <a target="_blank" rel="noreferrer" href={origin + "/openapi.json"}>
              OpenAPI JSON ↗
            </a>
            <a href={origin + "/studio_cli.py"} download>
              {tr("下载 Python 工具")}
            </a>
            <Copy label={tr("复制给 AI 的说明")} text={openApiPrompt} />
          </div>
          <details>
            <summary>{tr("查看接入说明 · 不含密钥")}</summary>
            <p>{openApiPrompt}</p>
          </details>
        </div>
      ) : (
        <>
          <div className="aiPanel">
            <div className="row modes">
              <ClientPicker client={client} select={select} />
              <button className="plain" onClick={manage}>
                <Icon name="lock" />
                {say("管理密钥", "Manage keys")}
              </button>
            </div>
            {!http && (
              <p>
                {say(
                  "请先在客户端电脑上安装织光后端依赖，再填写该电脑上 scripts/studio-mcp 的绝对路径。此路径仅用于生成配置。",
                  "Install the backend dependencies on the client computer. Enter its absolute path to scripts/studio-mcp. This path only generates a configuration.",
                )}
              </p>
            )}
            <div className="endpoint">
              {http ? (
                <code>{entry}</code>
              ) : (
                <input
                  type="text"
                  autoComplete="off"
                  spellCheck={false}
                  aria-label={say("本机启动器路径", "Local launcher path")}
                  placeholder="/…/drama-studio/scripts/studio-mcp"
                  value={command}
                  onChange={(e) => setLocalPath(e.target.value)}
                />
              )}
              {entry && config && (
                <Copy
                  label={http ? tr("复制地址") : tr("复制命令")}
                  text={entry}
                />
              )}
            </div>
            {config ? (
              <>
                <p>
                  {ag
                    ? say(
                        "将下列两个文件放入同一个 drama-studio 目录。安装插件后，在插件设置中填写 STUDIO_TOKEN 并启用。",
                        "Save both files in one drama-studio folder. Install the plugin, set STUDIO_TOKEN in its settings and enable it.",
                      )
                    : client === "claude"
                      ? say(
                          "将配置合并到工作区的 .mcp.json，设置 STUDIO_TOKEN 环境变量，首次连接时批准服务器。",
                          "Merge into .mcp.json in your workspace, set STUDIO_TOKEN in the client environment and approve the server when prompted.",
                        )
                      : say(
                          "将配置合并到可信工作区的 .codex/config.toml，并为客户端设置 STUDIO_TOKEN 环境变量。",
                          "Merge into .codex/config.toml in a trusted workspace. Set STUDIO_TOKEN in the client environment.",
                        )}
                </p>
                {ag && (
                  <div className="row pluginFiles">
                    {download("plugin.json", antigravityManifest)}
                    {download("mcp_config.json", config)}
                    <code>agy plugin install ./drama-studio</code>
                  </div>
                )}
                <div className="snippet" key={client + mode}>
                  <div className="row modes">
                    <span>{info.configFile}</span>
                    <Copy
                      label={
                        isEnglish()
                          ? "Copy " + info.name + " config"
                          : "复制 " + info.name + " 配置"
                      }
                      text={config}
                    />
                  </div>
                  <pre>{config}</pre>
                </div>
              </>
            ) : (
              entry && (
                <p role="alert">
                  {say(
                    "请检查站点地址和启动命令。",
                    "Check the site address and launcher path.",
                  )}
                </p>
              )
            )}
            <details>
              <summary>
                {say(
                  "如何核对项目和交付文件",
                  "Verify the project and deliver files",
                )}
              </summary>
              <p>
                {tr("连接后调用 get_project 创建并查看交换目录。")}
                {http
                  ? tr(
                      "目录在运行织光的主机上，客户端需能访问该目录才能交付文件。",
                    )
                  : tr("目录在运行命令的电脑上。")}
                {tr(
                  "将产物放在目录第一层，调用 list_files 核对，再用 deliver_shot 提交文件名。",
                )}
              </p>
              {http && !launcher && (
                <p>
                  {say(
                    "Docker 的交换目录在容器内。交付本机文件可选 OpenAPI 的 Python 工具，或在客户端安装 stdio 启动器。",
                    "Docker keeps the exchange folder inside the container. For local files, use the Python tool under OpenAPI or install the stdio launcher on the client.",
                  )}
                </p>
              )}
              <Copy label={tr("复制给 AI 的说明")} text={prompt} />
            </details>
          </div>
          <div className="row modes aiNext">
            <small>
              {say(
                "配置不含密钥。可在「密钥与记录」测试 HTTP 连接。",
                "No secrets in the snippet. Test HTTP in Keys & activity.",
              )}
            </small>
            <button className="primary" onClick={skills}>
              {say("获取官方技能", "Get official skills")} →
            </button>
          </div>
        </>
      )}
    </div>
  );
}
function SkillLibrary({
  client,
  select,
  project,
}: {
  client: AIClient;
  select: (v: AIClient) => void;
  project: Project;
}) {
  const info = clientInfo[client];
  const { data, error, refetch } = useQuery({
    queryKey: ["agent-skills"],
    queryFn: () => read<Catalog>("/ai/skills"),
  });
  const tasks: Record<string, [string, string]> = {
    zhiguang: [
      say("接入检查", "Setup check"),
      say(
        "调用 get_project，核对项目 ID 和权限，列出分集。",
        "Call get_project, check the project ID and scope, and list episodes.",
      ),
    ],
    "zg-inspect": [
      say("查询分镜", "Inspect shots"),
      say(
        "按分集列出分镜，标出缺少参考图的镜头。",
        "List shots by episode and flag missing references.",
      ),
    ],
    "zg-storyboard": [
      say("剧本拆镜", "Storyboard"),
      say(
        "根据我提供的剧本起草分镜表，缺少剧本时先向我要。",
        "Draft a storyboard from my script. Ask for it if missing.",
      ),
    ],
    "zg-assets": [
      say("资产关联", "Link assets"),
      say(
        "检查人物、场景、道具，列出待补的分镜关联。",
        "Suggest missing shot links to characters, sets and props.",
      ),
    ],
    "zg-prepare": [
      say("制作准备", "Preparation"),
      say(
        "整理待制作镜头的输入和缺件，先不要创建批次。",
        "Check inputs and missing files before creating any batch.",
      ),
    ],
    "zg-deliver": [
      say("素材交付", "Delivery"),
      say(
        "核对交换目录与待交付镜头，先列出匹配结果和冲突。",
        "Match exchange files to shots and flag conflicts before uploading.",
      ),
    ],
    "zg-rework": [
      say("返工重交", "Rework"),
      say(
        "按回片版本和时间点列出返工项，保留原审核状态。",
        "Group rework by take and timecode. Keep reviews unchanged.",
      ),
    ],
    "zg-continuity": [
      say("连戏检查", "Continuity"),
      say(
        "检查相邻镜头的道具、视线和声音衔接。",
        "Check props, eyelines and sound across consecutive shots.",
      ),
    ],
    "zg-report": [
      say("生产简报", "Progress report"),
      say(
        "按分集汇总制作进度、缺件和待审回片。",
        "Summarize production progress, missing files and pending reviews by episode.",
      ),
    ],
  };
  return (
    <>
      <div className="aiPanel">
        <div className="row modes">
          <ClientPicker client={client} select={select} />
          {data && (
            <a
              className="skillDownload"
              download
              href={origin + "/skills/" + client + ".zip"}
            >
              {say("下载技能包", "Download skills")} · v{data.version} ↓
            </a>
          )}
        </div>
        <p>
          {say(
            "将 ZIP 解压到制作工作区根目录，保留隐藏目录 ",
            "Extract the ZIP at your workspace root, keeping the hidden folder ",
          )}
          <code>{info.skillsDir}/</code>
          {say(
            "。重新打开客户端后，先试「接入检查」。",
            " intact. Reopen the client and try Setup check first.",
          )}
        </p>
        <small>
          {say(
            "示例指令仅做检查或起草。创建和交付需要制作交付权限及你的明确指示。",
            "Examples only inspect or draft. Creating or delivering requires a delivery key and explicit instructions.",
          )}
        </small>
      </div>
      {error && (
        <div role="alert">
          {say("技能包暂不可用。", "Skill bundle unavailable.")}{" "}
          <button onClick={() => refetch()}>{tr("刷新")}</button>
        </div>
      )}
      {!error && !data && (
        <small role="status">{say("读取技能清单…", "Loading skills…")}</small>
      )}
      <div className="skillGrid">
        {data?.skills.map(({ name, description }) => {
          const [title, sample] = tasks[name] || [name, description];
          const command = info.prefix + name;
          const example = [
            command,
            say("项目", "Project"),
            project.id,
            sample,
            say("只读，不写入。", "Read only. Do not write."),
          ].join(" ");
          return (
            <div key={name} className="aiSkill">
              <b>{title}</b>
              <code>{command}</code>
              <p>{sample}</p>
              <Copy
                label={say("复制示例指令", "Copy example")}
                text={example}
              />
            </div>
          );
        })}
      </div>
    </>
  );
}

function ConnectionTest({
  project,
  secret,
  items,
  refresh,
}: {
  project: Project;
  secret: string;
  items: Keys["items"];
  refresh: () => void;
}) {
  const [running, setRunning] = useState(false);
  const [failure, fail] = useState("");
  const [result, setResult] = useState<{ id: string; count: number }>();
  const controller = useRef<AbortController | null>(null);
  useEffect(
    () => () => {
      controller.current?.abort();
    },
    [],
  );
  const key = items.find((k) => k.id === result?.id && k.status === "有效");
  async function test(token: string) {
    const task = new AbortController();
    controller.current = task;
    const timeout = setTimeout(() => task.abort(), 15000);
    setRunning(true);
    setResult(undefined);
    fail("");
    try {
      const verified = await probeProject(token, project.id, task.signal);
      if (!items.some((k) => k.id === verified.id && k.status === "有效"))
        throw new Error("unknown");
      setResult(verified);
      refresh();
    } catch (e) {
      const message = e instanceof Error ? e.message : "";
      fail(
        message === "mismatch"
          ? say(
              "密钥属于其他项目，请核对后重试。",
              "This key belongs to a different project.",
            )
          : message === "denied"
            ? say(
                "密钥无效、已过期或已撤销。",
                "The key is invalid, expired or revoked.",
              )
            : message === "unknown"
              ? say(
                  "当前列表中没有这把有效密钥，请刷新后重试。",
                  "Key not found in your active keys. Refresh and retry.",
                )
              : say(
                  "MCP 连接失败，请检查服务和代理设置。",
                  "MCP connection failed. Check the service and proxy settings.",
                ),
      );
    } finally {
      clearTimeout(timeout);
      setRunning(false);
    }
  }
  return (
    <div className="aiTest">
      <form
        className="row"
        onSubmit={(ev) => {
          ev.preventDefault();
          const input = ev.currentTarget.querySelector("input");
          const token = secret || input?.value.trim();
          if (input) input.value = "";
          if (token && !running) void test(token);
        }}
      >
        {secret ? (
          <b>{say("使用刚创建的密钥", "Use the new project key")}</b>
        ) : (
          <input
            type="password"
            required
            aria-label={say("测试密钥", "Test key")}
            autoComplete="off"
            maxLength={128}
            placeholder={say(
              "临时粘贴项目密钥，测试后清空",
              "Paste project key for one test",
            )}
            disabled={running}
            onChange={() => {
              fail("");
              setResult(undefined);
            }}
          />
        )}
        <button disabled={running}>
          {running
            ? say("测试中…", "Testing…")
            : say("测试 HTTP 连接", "Test HTTP connection")}
        </button>
      </form>
      {failure && <p role="alert">{failure}</p>}
      {key && result && (
        <p role="status">
          {say("浏览器验证通过", "Browser check passed")} · {key.name} ·{" "}
          {key.scope === "read" ? tr("只读") : tr("制作交付")} · {result.count}{" "}
          {say("项工具", "tools")}
        </p>
      )}
      <small>
        {say(
          "浏览器调用 get_project 核对项目和权限。要验证客户端，请在客户端运行接入检查。",
          "Checks get_project from this browser. Run Setup check in the client to verify its configuration.",
        )}
      </small>
    </div>
  );
}
export function Integrations({
  project,
  close,
}: {
  project: Project;
  close: () => void;
}) {
  const [client, select] = useState<AIClient>("codex");
  const [tab, setTab] = useState("setup");
  const container = useRef<HTMLDivElement>(null);
  function go(target: string) {
    setTab(target);
    reveal(false);
    container.current?.closest("dialog")?.scrollTo(0, 0);
  }
  const path = "/projects/" + project.id + "/api-keys";
  const {
    data,
    error: loadError,
    refetch,
  } = useQuery({
    queryKey: ["integration", project.id],
    queryFn: () => read<Keys>(path),
    refetchInterval: 15000,
    gcTime: 0,
  });
  const active = data?.items.filter((k) => k.status === "有效") || [];
  const latest = active
    .filter((k) => k.last_mcp_at)
    .sort((a, b) => Date.parse(b.last_mcp_at!) - Date.parse(a.last_mcp_at!))[0];
  const { run, busy, error } = useSave();
  const [secret, setSecret] = useState("");
  const [show, reveal] = useState(false);
  const [scope, setScope] = useState("read");
  const prompt = [
    tr("你负责织光中的项目") +
      " " +
      project.id +
      tr("。先读取") +
      " " +
      origin +
      tr("/guide.md 和") +
      " " +
      origin +
      (isEnglish() ? "/openapi.json." : "/openapi.json。"),
    tr(
      "仅从运行环境 STUDIO_TOKEN 取得 Bearer 密钥，不在对话或日志中输出。先调用 getProject 核对项目 ID 和权限。",
    ),
    tr(
      "按我指定的分集和镜号查询 getShot，检查参考图与审核意见。仅在我指定交付时上传指定文件，保留人工审核。",
    ),
    tr(
      "每次写入使用独立的 Idempotency-Key，超时先查回执。最后返回镜号、版本、审核状态和回执编号。",
    ),
  ].join("\n");
  return (
    <Modal title={tr("AI 集成中心")} wide busy={busy} close={close}>
      <div className="integration" ref={container}>
        <div className="row modes aiProject">
          <h3>{project.title}</h3>
          {data && (
            <small>
              {project.archived
                ? tr("已归档")
                : latest?.last_mcp_at
                  ? say(
                      "最近 MCP 活动（含测试）",
                      "Last MCP activity incl. tests",
                    ) +
                    " · " +
                    stamp(latest.last_mcp_at)
                  : active.length
                    ? say("暂无 MCP 活动", "No MCP activity yet")
                    : data.items.length
                      ? say("暂无有效密钥", "No active keys")
                      : tr("尚未创建密钥")}
            </small>
          )}
        </div>
        <div className="aiNav" role="group" aria-label={tr("AI 集成中心")}>
          <button aria-pressed={tab === "setup"} onClick={() => go("setup")}>
            <Icon name="link" />
            {say("客户端配置", "Clients")}
          </button>
          <button aria-pressed={tab === "skills"} onClick={() => go("skills")}>
            <Icon name="versions" />
            {say("官方技能", "Skills")}
          </button>
          <button aria-pressed={tab === "keys"} onClick={() => go("keys")}>
            <Icon name="lock" />
            {say("密钥与记录", "Keys & activity")}
          </button>
        </div>
        {loadError && (
          <p role="alert">
            {loadError.message}{" "}
            <button onClick={() => refetch()}>{tr("刷新")}</button>
          </p>
        )}
        <div hidden={tab !== "setup"}>
          <Connect
            project={project}
            launcher={data?.launcher}
            openApiPrompt={prompt}
            client={client}
            select={select}
            manage={() => go("keys")}
            skills={() => go("skills")}
          />
        </div>
        {tab === "skills" && (
          <SkillLibrary client={client} select={select} project={project} />
        )}
        {tab === "keys" && data && (
          <>
            {secret ? (
              <section className="newSecret">
                <h3>{tr("请保存密钥，仅显示一次")}</h3>
                <p>
                  {say(
                    "在客户端设置 STUDIO_TOKEN，Antigravity 请使用插件的凭证设置。请勿粘贴到聊天、代码或项目文件中。",
                    "Set STUDIO_TOKEN in your client. Use the plugin settings for Antigravity. Keep keys out of chats, code and project files.",
                  )}
                </p>
                <div className="row">
                  <input
                    aria-label={tr("新密钥")}
                    readOnly
                    value={secret}
                    autoComplete="off"
                    type={show ? "text" : "password"}
                    onFocus={(e) => e.target.select()}
                  />
                  <button onClick={() => reveal(!show)}>
                    {show ? tr("隐藏") : tr("显示")}
                  </button>
                  <Copy label={tr("复制密钥")} text={secret} />
                  <button
                    className="primary"
                    onClick={() => {
                      setSecret("");
                      reveal(false);
                      setScope("read");
                    }}
                  >
                    {tr("已保存")}
                  </button>
                </div>
              </section>
            ) : (
              !project.archived && (
                <form
                  onSubmit={(ev) => {
                    ev.preventDefault();
                    const values = Object.fromEntries(
                      new FormData(ev.currentTarget),
                    );
                    run(async () => {
                      const res = (await write(path, values, "POST")) as {
                        id: string;
                        secret: string;
                      };
                      setSecret(res.secret);
                      await refetch();
                    });
                  }}
                >
                  <h3>{tr("新建项目密钥")}</h3>
                  <div className="keyFields">
                    <label>
                      {tr("密钥名称")}
                      <input
                        required
                        name="name"
                        maxLength={60}
                        placeholder={tr("例如 分镜制作助手")}
                      />
                    </label>
                    <label>
                      {tr("权限")}
                      <select
                        name="scope"
                        value={scope}
                        onChange={(e) => setScope(e.target.value)}
                      >
                        <option value="read">{tr("只读")}</option>
                        <option value="deliver">{tr("制作交付")}</option>
                      </select>
                    </label>
                    <label>
                      {tr("有效期")}
                      <select name="days" defaultValue="30">
                        {[1, 7, 30, 90].map((d) => (
                          <option key={d} value={d}>
                            {d} {tr("天")}
                          </option>
                        ))}
                      </select>
                    </label>
                    <button className="primary" disabled={busy} type="submit">
                      {tr("创建密钥")}
                    </button>
                  </div>
                  <small>
                    {scope === "read"
                      ? tr("可读取本项目的分镜、参考图、素材版本与审核意见。")
                      : tr(
                          "含读取、新建分镜和资产、追加关联、上传与重交。不能审核或采用视频。",
                        )}
                  </small>
                </form>
              )
            )}
            {error && <p role="alert">{error}</p>}
            {!project.archived && (secret || active.length > 0) && (
              <ConnectionTest
                key={secret ? "new" : "existing"}
                project={project}
                secret={secret}
                items={data.items}
                refresh={refetch}
              />
            )}
            <section>
              <div className="row">
                <h3>{tr("项目密钥")}</h3>
                <button className="plain" onClick={() => refetch()}>
                  {tr("刷新")}
                </button>
              </div>

              {data?.items.map((k) => (
                <div className="keyEntry" key={k.id}>
                  <div>
                    <b>{k.name}</b>
                    <small>
                      {k.owner}　·　
                      {k.scope === "read" ? tr("只读") : tr("制作交付")}　·　
                      {stamp(k.expires)} {tr("到期")}
                    </small>
                    {k.last_mcp_at && (
                      <small>
                        {say("最近调用（含测试）", "Last use incl. tests")} ·
                        MCP {k.last_mcp_transport === "http" ? "HTTP" : "stdio"}{" "}
                        · {stamp(k.last_mcp_at)}
                      </small>
                    )}
                    {k.status === "有效" && (
                      <details className="folderHelp">
                        <summary>{tr("文件交换目录")}</summary>
                        <code>HTTP · {k.exchange_dir}</code>{" "}
                        <Copy label={tr("复制目录")} text={k.exchange_dir} />
                        <small>
                          {say(
                            "HTTP 目录位于服务端。stdio 目录以客户端调用 get_project 返回的路径为准。",
                            "HTTP uses the server folder. For stdio, use the path returned by get_project on the client.",
                          )}
                        </small>
                      </details>
                    )}
                  </div>
                  {k.status === "有效" ? (
                    <button
                      className="danger"
                      disabled={busy}
                      onClick={() => {
                        if (
                          window.confirm(
                            tr("撤销「") +
                              k.name +
                              tr(
                                "」后，使用它的工具将无法继续访问。确认撤销？",
                              ),
                          )
                        )
                          run(async () => {
                            await write(path + "/" + k.id, undefined, "DELETE");
                            setSecret("");
                            reveal(false);
                            await refetch();
                          });
                      }}
                    >
                      {tr("撤销")}
                    </button>
                  ) : (
                    <small>{tr(k.status)}</small>
                  )}
                </div>
              ))}
            </section>
            <section>
              <h3>{tr("最近写入")}</h3>
              {data?.recent.length === 0 && (
                <p>
                  {tr("AI 新建资产、关联分镜或上传素材后，回执会显示在这里。")}
                </p>
              )}
              {data?.recent.map((r) => (
                <div key={r.key + ":" + r.request} className="keyEntry">
                  <div>
                    <b>
                      {tr(r.action)} · {r.code}
                    </b>
                    <small>
                      {data.items.find((k) => k.id === r.key)?.name}　/　
                      {r.request}
                    </small>
                  </div>
                  <small>{stamp(r.created)}</small>
                </div>
              ))}
            </section>
          </>
        )}
      </div>
    </Modal>
  );
}
