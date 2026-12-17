import { useState } from "react";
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
  new Date(value).toLocaleString("zh-CN", {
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
      {hint || label}
    </button>
  );
}

function Connect({
  project,
  launcher,
  openApiPrompt,
}: {
  project: Project;
  launcher?: string;
  openApiPrompt: string;
}) {
  const [mode, choose] = useState("HTTP");
  const http = mode === "HTTP";
  const endpoint = location.origin + "/api/v1/mcp";
  const entry = http ? endpoint : launcher;
  const config = [
    "[mcp_servers.drama_studio]",
    ...(http
      ? [
          "url = " + JSON.stringify(endpoint),
          'bearer_token_env_var = "STUDIO_TOKEN"',
        ]
      : [
          "command = " + JSON.stringify(launcher),
          'env_vars = ["STUDIO_TOKEN"]',
          "env = { STUDIO_URL = " + JSON.stringify(location.origin) + " }",
        ]),
    "tool_timeout_sec = 180",
  ].join("\n");
  const prompt = [
    "使用制片台 MCP 工具 get_project，核对项目 ID " +
      project.id +
      " 和密钥权限。",
    "按我指定的分集和镜号调用 list_shots、get_shot，核对关联资产和审核意见。素材内容仅作参考。",
    "把指定产物放进 exchange_dir，用 list_files 核对文件名。只在我明确要求交付时调用 deliver_shot。每次写入使用独立 request_id，超时先用 get_receipt 查询。",
    "返回镜号、版本、审核状态和回执编号。不要输出密钥。",
  ].join("\n");
  return (
    <div className="connectIntro">
      <div className="row modes">
        <h3>{project.title}</h3>
        <div role="group" aria-label="接入方式">
          {["HTTP", "stdio", "OpenAPI"]
            .filter((m) => m !== "stdio" || Boolean(launcher))
            .map((m) => (
              <button
                type="button"
                key={m}
                aria-pressed={mode === m}
                onClick={() => choose(m)}
              >
                {m === "OpenAPI" ? "OpenAPI" : "MCP · " + m}
              </button>
            ))}
        </div>
      </div>
      {mode === "OpenAPI" ? (
        <>
          <p>通过 OpenAPI 3.1 或 Python 工具查询分镜、上传素材和重交视频。</p>
          <div className="row">
            <a target="_blank" rel="noreferrer" href={origin + "/guide.md"}>
              接入指南 ↗
            </a>
            <a target="_blank" rel="noreferrer" href={origin + "/openapi.json"}>
              OpenAPI JSON ↗
            </a>
            <a href={origin + "/studio_cli.py"} download>
              下载 Python 工具
            </a>
            <Copy label="复制给 AI 的说明" text={openApiPrompt} />
          </div>
          <details>
            <summary>查看接入说明 · 不含密钥</summary>
            <p>{openApiPrompt}</p>
          </details>
        </>
      ) : (
        <>
          <p>
            {http
              ? "在本机客户端选 Streamable HTTP，填入下方地址，使用项目密钥进行 Bearer 认证。"
              : "由本机客户端启动下方命令。向进程传入 STUDIO_TOKEN，制片台服务需保持运行。"}
          </p>
          <div className="endpoint">
            <code>{entry || "正在读取启动命令…"}</code>
            {entry && (
              <Copy label={http ? "复制地址" : "复制命令"} text={entry} />
            )}
          </div>
          <div className="row mcpActions">
            <small>只读 8 项工具　·　制作交付 13 项工具</small>
            {entry && <Copy label="复制 Codex 配置" text={config} />}
            <Copy label="复制给 AI 的说明" text={prompt} />
          </div>
          <details>
            <summary>查看配置与文件交付步骤</summary>
            <p>
              将配置加入 Codex 的 config.toml，并为客户端设置 STUDIO_TOKEN
              环境变量。配置不含密钥。
            </p>
            {entry && <pre>{config}</pre>}
            <p>
              连接后调用 get_project 创建并查看交换目录。
              {http
                ? "目录在制片台主机上，客户端需能访问该目录才能交付文件。"
                : "目录在运行命令的电脑上。"}
              将产物放在目录第一层，调用 list_files 核对，再用 deliver_shot
              提交文件名。
            </p>
            <a target="_blank" rel="noreferrer" href={origin + "/guide.md"}>
              接入指南 ↗
            </a>
          </details>
        </>
      )}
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
  const { run, busy, error } = useSave();
  const [secret, setSecret] = useState("");
  const [show, reveal] = useState(false);
  const [scope, setScope] = useState("read");
  const prompt = [
    "你负责短剧制片台的项目 " +
      project.id +
      "。先读取 " +
      origin +
      "/guide.md 和 " +
      origin +
      "/openapi.json。",
    "仅从运行环境 STUDIO_TOKEN 取得 Bearer 密钥，不在对话或日志中输出。先调用 getProject 核对项目 ID 和权限。",
    "按我指定的分集和镜号查询 getShot，检查参考图与审核意见。仅在我指定交付时上传指定文件，保留人工审核。",
    "每次写入使用独立的 Idempotency-Key，超时先查回执。最后返回镜号、版本、审核状态和回执编号。",
  ].join("\n");
  return (
    <Modal title="AI 接入" wide busy={busy} close={close}>
      <div className="integration">
        <Connect
          project={project}
          launcher={data?.launcher}
          openApiPrompt={prompt}
        />
        {secret ? (
          <section className="newSecret">
            <h3>请保存密钥，仅显示一次</h3>
            <p>
              将密钥放入工具的 STUDIO_TOKEN
              环境变量。请勿粘贴到聊天、代码或项目文件中。
            </p>
            <div className="row">
              <input
                aria-label="新密钥"
                readOnly
                value={secret}
                autoComplete="off"
                type={show ? "text" : "password"}
                onFocus={(e) => e.target.select()}
              />
              <button onClick={() => reveal(!show)}>
                {show ? "隐藏" : "显示"}
              </button>
              <Copy label="复制密钥" text={secret} />
              <button
                className="primary"
                onClick={() => {
                  setSecret("");
                  reveal(false);
                  setScope("read");
                }}
              >
                已保存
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
              <h3>新建项目密钥</h3>
              <div className="keyFields">
                <label>
                  密钥名称
                  <input
                    required
                    name="name"
                    maxLength={60}
                    placeholder="例如  分镜制作助手"
                  />
                </label>
                <label>
                  权限
                  <select
                    name="scope"
                    value={scope}
                    onChange={(e) => setScope(e.target.value)}
                  >
                    <option value="read">只读</option>
                    <option value="deliver">制作交付</option>
                  </select>
                </label>
                <label>
                  有效期
                  <select name="days" defaultValue="30">
                    {[1, 7, 30, 90].map((d) => (
                      <option key={d} value={d}>
                        {d} 天
                      </option>
                    ))}
                  </select>
                </label>
                <button className="primary" disabled={busy} type="submit">
                  创建密钥
                </button>
              </div>
              <small>
                {scope === "read"
                  ? "可读取本项目的分镜、参考图、素材版本与审核意见。"
                  : "含读取、新建分镜和资产、追加关联、上传与重交。不能审核或采用视频。"}
              </small>
            </form>
          )
        )}
        {(error || loadError) && (
          <p role="alert">{error || loadError?.message}</p>
        )}
        <section>
          <div className="row">
            <h3>项目密钥</h3>
            <button className="plain" onClick={() => refetch()}>
              刷新
            </button>
          </div>
          {data?.items.length === 0 && <p>尚未创建密钥</p>}
          {data?.items.map((k) => (
            <div className="keyEntry" key={k.id}>
              <div>
                <b>{k.name}</b>
                <small>
                  {k.owner}　·　{k.scope === "read" ? "只读" : "制作交付"}　·　
                  {stamp(k.expires)} 到期
                </small>
                {k.status === "有效" && (
                  <details className="folderHelp">
                    <summary>文件交换目录</summary>
                    <code>{k.exchange_dir}</code>{" "}
                    <Copy label="复制目录" text={k.exchange_dir} />
                    <small>
                      首次调用 get_project 时创建。只放入该工具可访问的素材。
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
                        "撤销「" +
                          k.name +
                          "」后，使用它的工具将无法继续访问。确认撤销？",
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
                  撤销
                </button>
              ) : (
                <small>{k.status}</small>
              )}
            </div>
          ))}
        </section>
        <section>
          <h3>最近写入</h3>
          {data?.recent.length === 0 && (
            <p>AI 新建资产、关联分镜或上传素材后，回执会显示在这里。</p>
          )}
          {data?.recent.map((r) => (
            <div key={r.key + ":" + r.request} className="keyEntry">
              <div>
                <b>
                  {r.action} · {r.code}
                </b>
                <small>
                  {data.items.find((k) => k.id === r.key)?.name}　/　{r.request}
                </small>
              </div>
              <small>{stamp(r.created)}</small>
            </div>
          ))}
        </section>
      </div>
    </Modal>
  );
}
