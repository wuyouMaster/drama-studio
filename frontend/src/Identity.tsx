import {
  useEffect,
  createContext,
  useContext,
  useState,
  type ReactNode,
} from "react";
import { useQuery } from "@tanstack/react-query";
import { read, write, projects, homeUrl } from "./api";
import { Modal, Actions, useSave } from "./ui";

export type Person = {
  id: string;
  username: string;
  name: string;
  role: string | null;
  enabled: boolean;
  temporary: boolean;
};
type Identity = { user: Person; roles: Record<string, string> };
const Who = createContext<Identity | null>(null);
export function useAccess(project = "") {
  const { user, roles } = useContext(Who)!;
  const admin = user.role === "管理员";
  const role = admin ? "管理员" : roles[project];
  const manage = admin || role === "制片";
  return {
    user,
    roles,
    role,
    admin,
    manage,
    make: manage || role === "制作",
    check: manage || role === "审核",
  };
}
function Secret({
  name = "password",
  label,
  current = false,
}: {
  name?: string;
  label: string;
  current?: boolean;
}) {
  return (
    <label>
      {label}
      <input
        type="password"
        name={name}
        required
        minLength={current ? 1 : 10}
        maxLength={128}
        placeholder={current ? "请输入密码" : "至少 10 位"}
        autoComplete={current ? "current-password" : "new-password"}
      />
    </label>
  );
}
async function logout() {
  await write("/logout", {}, "POST");
  new BroadcastChannel("studio-auth").postMessage("logout");
  location.replace("/");
}
function Credentials({
  mode,
  needsToken = false,
  close,
  done,
}: {
  needsToken?: boolean;
  mode: "setup" | "login" | "password" | "accounts" | "reset";
  close?: () => void;
  done?: (id: string) => void;
}) {
  const { run, error, busy } = useSave();
  const change = mode === "password";
  const name = mode === "setup" || mode === "accounts";
  const login = mode === "login";
  const action = {
    setup: "创建管理员并进入",
    login: "登录",
    password: "修改密码",
    accounts: "创建账号",
    reset: "重置密码",
  }[mode];
  return (
    <form
      className="authForm"
      onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        run(async () => {
          if (f.has("repeat") && f.get("password") !== f.get("repeat"))
            throw Error("两次密码不一致");
          f.delete("repeat");
          if (mode === "reset") {
            done?.(String(f.get("password")));
            return;
          }
          const result = await write("/" + mode, Object.fromEntries(f), "POST");
          if (done) done(result.id);
          else {
            new BroadcastChannel("studio-auth").postMessage("signin");
            location.reload();
          }
        });
      }}
    >
      {mode === "setup" && needsToken && (
        <label>
          初始化码
          <input
            type="password"
            name="setup_token"
            required
            autoComplete="off"
            placeholder="部署配置中的 STUDIO_SETUP_TOKEN"
          />
        </label>
      )}
      {name && (
        <label>
          姓名
          <input
            name="name"
            required
            maxLength={40}
            autoComplete="name"
            placeholder="在项目中显示的名字"
          />
        </label>
      )}
      {(login || name) && (
        <label>
          登录名
          <input
            name="username"
            required
            minLength={2}
            maxLength={40}
            pattern="[a-zA-Z0-9_\-]+"
            autoComplete="username"
            placeholder="字母、数字、下划线或短横线"
          />
        </label>
      )}
      {change && <Secret current name="previous" label="原密码" />}
      <Secret
        current={login}
        label={
          login
            ? "密码"
            : change
              ? "新密码"
              : mode === "setup"
                ? "管理员密码"
                : "临时密码"
        }
      />
      {!login && <Secret name="repeat" label="确认密码" />}
      {close ? (
        <Actions label={action} close={close} busy={busy} error={error} />
      ) : (
        <>
          {error && <p role="alert">{error}</p>}
          <button className="primary" disabled={busy}>
            {busy ? "处理中…" : action}
          </button>
          {change && (
            <button type="button" onClick={logout}>
              退出登录
            </button>
          )}
        </>
      )}
    </form>
  );
}
export function Gate({ children }: { children: ReactNode }) {
  const { data, error, refetch } = useQuery({
    queryKey: ["session"],
    queryFn: () =>
      read<Identity & { setup?: boolean; requires_setup_token?: boolean }>(
        "/session",
      ),
    retry: 1,
    refetchInterval: 30000,
  });
  useEffect(() => {
    const channel = new BroadcastChannel("studio-auth");
    channel.onmessage = () => refetch();
    return () => channel.close();
  }, [refetch]);
  if (!data)
    return (
      <main className="status">{error?.message || "正在进入制片台…"}</main>
    );
  if (data.user && !data.user.temporary)
    return (
      <Who.Provider
        key={data.user.id + JSON.stringify(Object.entries(data.roles).sort())}
        value={data}
      >
        {children}
      </Who.Provider>
    );
  const mode = data.setup ? "setup" : data.user ? "password" : "login";
  return (
    <main className="entrance">
      <section className="gate">
        <div className="landscape">
          <svg
            viewBox="0 0 520 240"
            aria-hidden="true"
            preserveAspectRatio="xMidYMax slice"
          >
            <defs>
              <linearGradient id="haze" x2="0" y2="1">
                <stop stopColor="#101e1a" />
                <stop offset="1" stopColor="#6a8775" />
              </linearGradient>
            </defs>
            <path fill="url(#haze)" d="M0 0H520V240H0Z" />
            <circle cx="378" cy="93" r="44" fill="#e9cca2" />
            <path
              fill="#415c50"
              d="M0 164 95 84 140 127 215 93 250 132 303 110 328 129 390 158 474 81 520 98V240H0Z"
            />
            <path
              fill="#2b4439"
              d="M0 113 62 156 103 146 154 171 258 196 311 166 335 171 424 122 440 136 520 101V240H0Z"
            />
            <path
              fill="#182822"
              d="M0 140Q75 161 135 199L230 208 311 221 378 190 398 183 439 164 474 158 520 123V240H0Z"
            />
            <path
              fill="#101b17"
              d="M0 183 45 185 92 209 250 238 405 219 520 185V240H0Z"
            />
            <path
              d="M277 80q7 -2 12 4q4 -7 12 -7M309 64q5 0 8 3q3 -6 9 -6"
              fill="none"
              stroke="#17241f"
              strokeWidth="2"
            />
          </svg>
          <div>
            <small>DRAMA STUDIO</small>
            <h1>短剧制片台</h1>
          </div>
        </div>
        <div className="entryBody">
          <h2>
            {data.setup
              ? "设置首位管理员"
              : data.user
                ? "更新临时密码"
                : "欢迎回来"}
          </h2>
          <p className="sub">
            {data.setup
              ? "完成设置后即可新建项目、添加分集和上传镜头。已有项目会保留。"
              : data.user
                ? "首次登录，请先设置自己的密码。"
                : "使用制片团队分配的账号登录。"}
          </p>
          <Credentials
            key={mode}
            mode={mode}
            needsToken={data.requires_setup_token}
          />
        </div>
      </section>
    </main>
  );
}
type Notice = {
  id: number;
  project: string;
  body: string;
  url: string;
  created: string;
  seen: boolean;
};
export function UserMenu({ project }: { project?: string }) {
  const { user, admin } = useAccess(project);
  const [panel, show] = useState("");
  const {
    data = [],
    refetch,
    error,
  } = useQuery({
    queryKey: ["inbox", user.id],
    queryFn: () => read<Notice[]>("/notices"),
    refetchInterval: 15000,
    retry: false,
  });
  const unread = data.filter((n) => !n.seen).length;
  const save = useSave();
  const close = () => show("");
  const seen = (n?: Notice) =>
    save.run(async () => {
      await write("/notices" + (n ? "?notice=" + n.id : ""));
      if (n) location.href = n.url;
      else await refetch();
    });
  return (
    <nav className="userMenu">
      {admin && (
        <a href={(project ? homeUrl(project) : "/?") + "&view=team"}>
          团队权限
        </a>
      )}
      <button
        className="plain"
        onClick={() => {
          show("消息中心");
          refetch();
        }}
      >
        消息 {unread > 0 && <b>{unread >= 100 ? "99+" : unread}</b>}
      </button>
      <button className="identity" onClick={() => show("我的账号")}>
        {user.name}
      </button>
      {panel && (
        <Modal title={panel} close={close} busy={save.busy}>
          {panel === "消息中心" ? (
            <div className="teamBody">
              <div className="row">
                <small>{unread} 条未读 · 最近 100 条</small>
                <button disabled={!unread || save.busy} onClick={() => seen()}>
                  全部已读
                </button>
              </div>
              {(save.error || error) && (
                <p role="alert">{save.error || error?.message}</p>
              )}
              {!data.length && <p className="empty">暂无消息</p>}
              {data.map((n) => (
                <button
                  key={n.id}
                  disabled={save.busy}
                  onClick={() => seen(n)}
                  className={"noticeItem" + (!n.seen ? " fresh" : "")}
                >
                  <small>
                    {n.project}　{new Date(n.created).toLocaleString("zh-CN")}
                  </small>
                  {n.body}
                </button>
              ))}
            </div>
          ) : panel === "修改密码" ? (
            <Credentials mode="password" close={close} />
          ) : (
            <div className="teamBody">
              <p>
                {user.name}　@{user.username}
              </p>
              <nav>
                <button onClick={() => show("修改密码")}>修改密码</button>
                <button onClick={logout}>退出登录</button>
              </nav>
            </div>
          )}
        </Modal>
      )}
    </nav>
  );
}
type Member = Person & { roles: Record<string, string> };
const roles = ["制片", "制作", "审核", "只读"];
export function Team({ initial }: { initial: string | null }) {
  const { admin } = useAccess();
  const [pid, set] = useState(initial || "");
  const [mode, open] = useState<"accounts" | Member>();
  const { data, error, refetch } = useQuery({
    queryKey: ["team"],
    queryFn: async () => ({
      members: await read<Member[]>("/accounts"),
      projects: await projects(),
    }),
    enabled: admin,
  });
  const save = useSave();
  const [highlight, pick] = useState("");
  if (!admin)
    return (
      <main className="status">
        <a href="/">返回项目空间</a> · 需要管理员权限
      </main>
    );
  if (!data)
    return <main className="status">{error?.message || "载入团队…"}</main>;
  const project = data.projects.find((p) => p.id === pid) ?? data.projects[0];
  const close = () => open(undefined);
  const change = (id: string, body: object) =>
    save.run(async () => {
      await write("/accounts/" + id, body);
      close();
      await refetch();
    });
  return (
    <>
      <header>
        <h1>团队与权限</h1>
        <nav>
          <a href={project ? homeUrl(project.id) : "/"}>← 项目空间</a>
          <UserMenu project={project?.id} />
        </nav>
      </header>
      <main className="teamPage">
        <div className="teamHeading row">
          <h2>
            成员账号 <small>{data.members.length} 人</small>
          </h2>
          {project && (
            <label>
              项目　
              <select
                aria-label="选择项目"
                value={project.id}
                onChange={(e) => set(e.target.value)}
              >
                {data.projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title}
                  </option>
                ))}
              </select>
            </label>
          )}
          <button className="primary" onClick={() => open("accounts")}>
            ＋ 新增成员
          </button>
        </div>
        <div className="roleNotes">
          {[
            "制片 · 管理项目、分集、任务与验收",
            "制作 · 编辑分镜和资产、上传与返工",
            "审核 · 记录意见、退回或通过",
            "只读 · 查看项目和素材",
          ].map((x) => (
            <span key={x}>{x}</span>
          ))}
        </div>
        <p className="sub">
          账号在工作室内通用，角色只对所选项目生效。新成员需要分配项目角色。停用账号会结束该成员的全部会话。
        </p>
        {save.error && <p role="alert">{save.error}</p>}
        {data.members.map((m) => (
          <div
            key={m.id}
            className={"personRow" + (highlight === m.id ? " fresh" : "")}
          >
            <span className="avatar">{m.name.slice(0, 1)}</span>
            <div>
              <h3>{m.name}</h3>
              <small>@{m.username}</small>
            </div>
            <span className="sub">
              {!m.enabled ? "已停用" : m.temporary ? "待改密" : "已启用"}
            </span>
            {m.role === "管理员" ? (
              <span className="label">管理员 · 全部项目</span>
            ) : (
              <>
                {project && (
                  <select
                    aria-label={m.username + " 项目角色"}
                    disabled={save.busy}
                    value={m.roles[project.id] || ""}
                    onChange={(e) => {
                      const role = e.target.value || null;
                      save.run(async () => {
                        await write(
                          "/projects/" + project.id + "/members/" + m.id,
                          { role },
                        );
                        await refetch();
                        pick(m.id);
                      });
                    }}
                  >
                    <option value="">无访问权限</option>
                    {roles.map((r) => (
                      <option key={r}>{r}</option>
                    ))}
                  </select>
                )}
                <nav>
                  <button className="plain" onClick={() => open(m)}>
                    重置密码
                  </button>
                  <button
                    disabled={save.busy}
                    onClick={() => {
                      if (!m.enabled || confirm("停用 " + m.name + " 的账号？"))
                        change(m.id, { enabled: !m.enabled });
                    }}
                  >
                    {m.enabled ? "停用" : "启用"}
                  </button>
                </nav>
              </>
            )}
          </div>
        ))}
        {mode && (
          <Modal
            title={mode === "accounts" ? "新增成员" : "重置密码 · " + mode.name}
            busy={save.busy}
            close={close}
          >
            {mode === "accounts" ? (
              <Credentials
                mode="accounts"
                close={close}
                done={(id) => {
                  close();
                  pick(id);
                  refetch();
                }}
              />
            ) : (
              <>
                <Credentials
                  mode="reset"
                  close={close}
                  done={(password) => change(mode.id, { password })}
                />
                {save.error && <p role="alert">{save.error}</p>}
              </>
            )}
          </Modal>
        )}
      </main>
    </>
  );
}
