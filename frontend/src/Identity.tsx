import { tr, notification, toggleLanguage, isEnglish, locale } from "./i18n";
import {
  useEffect,
  createContext,
  useContext,
  useState,
  type ReactNode,
} from "react";
import { useQuery } from "@tanstack/react-query";
import { read, write, projects, homeUrl } from "./api";
import { Flyout, Icon } from "./Navigation";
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
        placeholder={current ? tr("请输入密码") : tr("至少 10 位")}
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
export function LanguageButton() {
  const en = isEnglish();
  const label = en ? "切换到简体中文" : "Switch to English";
  return (
    <button
      className="language"
      type="button"
      lang={en ? "zh-CN" : "en"}
      title={label}
      aria-label={label}
      onClick={toggleLanguage}
    >
      <svg
        width="15"
        height="15"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        aria-hidden="true"
      >
        <circle cx="12" cy="12" r="10" />
        <ellipse cx="12" cy="12" rx="4" ry="10" />
        <path d="M2 12h20" />
      </svg>
      {en ? "中文" : "EN"}
    </button>
  );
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
    setup: tr("创建管理员并进入"),
    login: tr("登录"),
    password: tr("修改密码"),
    accounts: tr("创建账号"),
    reset: tr("重置密码"),
  }[mode];
  return (
    <form
      className="authForm"
      onSubmit={(e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        run(async () => {
          if (f.has("repeat") && f.get("password") !== f.get("repeat"))
            throw Error(tr("两次密码不一致"));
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
          {tr("初始化码")}
          <input
            type="password"
            name="setup_token"
            required
            autoComplete="off"
            placeholder={tr("部署配置中的 STUDIO_SETUP_TOKEN")}
          />
        </label>
      )}
      {name && (
        <label>
          {tr("姓名")}
          <input
            name="name"
            required
            maxLength={40}
            autoComplete="name"
            placeholder={tr("在项目中显示的名字")}
          />
        </label>
      )}
      {(login || name) && (
        <label>
          {tr("登录名")}
          <input
            name="username"
            required
            minLength={2}
            maxLength={40}
            pattern="[a-zA-Z0-9_\-]+"
            autoComplete="username"
            placeholder={tr("字母、数字、下划线或短横线")}
          />
        </label>
      )}
      {change && <Secret current name="previous" label={tr("原密码")} />}
      <Secret
        current={login}
        label={
          login
            ? tr("密码")
            : change
              ? tr("新密码")
              : mode === "setup"
                ? tr("管理员密码")
                : tr("临时密码")
        }
      />
      {!login && <Secret name="repeat" label={tr("确认密码")} />}
      {close ? (
        <Actions label={action} close={close} busy={busy} error={error} />
      ) : (
        <>
          {error && <p role="alert">{tr(error)}</p>}
          <button className="primary" disabled={busy}>
            {busy ? tr("处理中…") : action}
          </button>
          {change && (
            <button type="button" onClick={logout}>
              {tr("退出登录")}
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
      <main className="status">{error?.message || tr("正在进入织光…")}</main>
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
            <circle cx="412" cy="93" r="39" fill="#e9cca2" />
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
          <LanguageButton />
          <div className="entryBrand">
            <img src="/zhiguang.svg" width="46" height="46" alt="" />
            <h1>{tr("织光")}</h1>
          </div>
          <p className="entryDescription">{tr("AI 原生影像创作与协作平台")}</p>
        </div>
        <div className="entryBody">
          <h2>
            {data.setup
              ? tr("设置首位管理员")
              : data.user
                ? tr("更新临时密码")
                : tr("欢迎回来")}
          </h2>
          <p className="sub">
            {data.setup
              ? tr(
                  "完成设置后即可新建项目、添加分集和上传镜头。已有项目会保留。",
                )
              : data.user
                ? tr("首次登录，请先设置自己的密码。")
                : tr("使用团队分配的账号登录。")}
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
export const teamUrl = (project?: string) =>
  project ? homeUrl(project) + "&view=team" : "/?view=team";

export function UserMenu({
  project,
  home,
  onOpen,
}: {
  project?: string;
  home?: boolean;
  onOpen?: () => void;
}) {
  const { user, admin, role } = useAccess(project);
  const [password, setPassword] = useState(false);
  const initial = Array.from(
    user.name.trim() || user.username,
  )[0]?.toUpperCase();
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
  const seen = (n?: Notice) =>
    save.run(async () => {
      await write("/notices" + (n ? "?notice=" + n.id : ""));
      if (n) location.href = n.url;
      else await refetch();
    });
  return (
    <div className="userMenu">
      <LanguageButton />
      <Flyout
        className="inbox"
        label={unread ? tr("消息") + " · " + unread : tr("消息")}
        trigger={
          <>
            <Icon name="bell" />
            {unread > 0 && (
              <span className="unreadCount">
                {unread > 99 ? "99+" : unread}
              </span>
            )}
          </>
        }
        onOpen={() => {
          onOpen?.();
          refetch();
        }}
      >
        {(close) => (
          <>
            <div className="inboxTop">
              <strong>{tr("消息中心")}</strong>
              <button
                className="plain"
                disabled={!unread || save.busy}
                onClick={() => seen()}
              >
                {tr("全部已读")}
              </button>
              <button
                className="dismissInbox"
                aria-label={tr("关闭")}
                onClick={close}
              >
                ×
              </button>
            </div>
            <small className="inboxCount">
              {unread} {tr("条未读 · 最近 100 条")}
            </small>
            {(save.error || error) && (
              <p role="alert">{save.error || error?.message}</p>
            )}
            {!data.length && (
              <p className="inboxEmpty">
                <Icon name="bell" />
                {tr("暂无消息")}
              </p>
            )}
            {data.map((n) => (
              <button
                key={n.id}
                disabled={save.busy}
                onClick={() => seen(n)}
                className={"noticeItem" + (!n.seen ? " fresh" : "")}
              >
                <small>
                  <span title={n.project}>{n.project}</span>
                  <time
                    dateTime={n.created}
                    title={new Date(n.created).toLocaleString(locale())}
                  >
                    {new Date(n.created).toLocaleString(locale(), {
                      month: "short",
                      day: "numeric",
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </time>
                </small>
                {notification(n.body, n.url)}
              </button>
            ))}
          </>
        )}
      </Flyout>
      <Flyout
        className="account"
        label={tr("我的账号") + " · " + user.name}
        onOpen={onOpen}
        trigger={
          <>
            <span className="avatarMark">{initial}</span>
            <span className="accountName">{user.name}</span>
            <Icon name="down" />
          </>
        }
      >
        {(close) => (
          <>
            <div className="accountInfo">
              <strong>{user.name}</strong>
              <small>
                @{user.username}
                {role && " · " + tr(role)}
              </small>
            </div>
            {admin && !home && (
              <>
                <a href={teamUrl(project)}>
                  <Icon name="team" />
                  {tr("团队权限")}
                </a>
                <a
                  href={
                    (project ? homeUrl(project) + "&" : "/?") + "view=storage"
                  }
                >
                  <Icon name="cloud" />
                  {tr("存储与加速")}
                </a>
              </>
            )}
            <button
              onClick={() => {
                close();
                setPassword(true);
              }}
            >
              <Icon name="lock" />
              {tr("修改密码")}
            </button>
            <button onClick={logout}>
              <Icon name="logout" />
              {tr("退出登录")}
            </button>
          </>
        )}
      </Flyout>
      {password && (
        <Modal title={tr("修改密码")} close={() => setPassword(false)}>
          <Credentials mode="password" close={() => setPassword(false)} />
        </Modal>
      )}
    </div>
  );
}
type Member = Person & {
  sign_projects: string[];
  roles: Record<string, string>;
};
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
  const [pendingGrant, setGrant] = useState<{
    person: string;
    project: string;
    checked: boolean;
  }>();
  if (!admin)
    return (
      <main className="status">
        <a href="/">{tr("返回项目空间")}</a> {tr("· 需要管理员权限")}
      </main>
    );
  if (!data)
    return <main className="status">{error?.message || tr("载入团队…")}</main>;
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
        <h1>{tr("团队与权限")}</h1>
        <nav>
          <a href={project ? homeUrl(project.id) : "/"}>{tr("← 项目空间")}</a>
          <UserMenu project={project?.id} />
        </nav>
      </header>
      <main className="teamPage">
        <div className="teamHeading row">
          <h2>
            {tr("成员账号")}{" "}
            <small>
              {data.members.length} {tr("人")}
            </small>
          </h2>
          {project && (
            <label>
              {tr("项目")}　
              <select
                aria-label={tr("选择项目")}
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
            {tr("＋ 新增成员")}
          </button>
        </div>
        <div className="roleNotes">
          {[
            "制片 · 管理项目、分集、任务与验收",
            "制作 · 编辑分镜和资产、上传与返工",
            "审核 · 记录意见、退回或通过",
            "只读 · 查看项目和素材",
          ].map((x) => (
            <span key={x}>{tr(x)}</span>
          ))}
        </div>
        <p className="sub">
          {tr(
            "账号在工作室内通用，角色只对所选项目生效。新成员需要分配项目角色。停用账号会结束该成员的全部会话。",
          )}
        </p>
        {project &&
          data.members.some((m) => m.roles[project.id] === "制片") && (
            <p className="sub">
              {tr(
                "签发资格仅在当前项目有效。获授权的制片可签发或废止交付批次。",
              )}
            </p>
          )}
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
              {project && m.enabled && m.roles[project.id] === "制片" && (
                <label className="signEligibility">
                  <input
                    type="checkbox"
                    aria-label={m.username + " " + tr("签发资格")}
                    disabled={save.busy}
                    checked={
                      pendingGrant?.person === m.id &&
                      pendingGrant.project === project.id
                        ? pendingGrant.checked
                        : m.sign_projects.includes(project.id)
                    }
                    onChange={(event) => {
                      const can_sign = event.target.checked;
                      setGrant({
                        person: m.id,
                        project: project.id,
                        checked: can_sign,
                      });
                      save
                        .run(async () => {
                          await write(
                            "/projects/" + project.id + "/members/" + m.id,
                            { role: "制片", can_sign },
                          );
                          await refetch();
                        })
                        .finally(() => setGrant(undefined));
                    }}
                  />
                  {tr("签发资格")}
                </label>
              )}
            </div>
            <span className="sub">
              {!m.enabled
                ? tr("已停用")
                : m.temporary
                  ? tr("待改密")
                  : tr("已启用")}
            </span>
            {m.role === "管理员" ? (
              <span className="label">{tr("管理员 · 全部项目")}</span>
            ) : (
              <>
                {project && (
                  <select
                    aria-label={m.username + " " + tr("项目角色")}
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
                    <option value="">{tr("无访问权限")}</option>
                    {roles.map((r) => (
                      <option key={r} value={r}>
                        {tr(r)}
                      </option>
                    ))}
                  </select>
                )}
                <nav>
                  <button className="plain" onClick={() => open(m)}>
                    {tr("重置密码")}
                  </button>
                  <button
                    disabled={save.busy}
                    onClick={() => {
                      if (
                        !m.enabled ||
                        confirm(
                          isEnglish()
                            ? "Disable the account for " + m.name + "?"
                            : tr("停用") + " " + m.name + " " + tr("的账号？"),
                        )
                      )
                        change(m.id, { enabled: !m.enabled });
                    }}
                  >
                    {m.enabled ? tr("停用") : tr("启用")}
                  </button>
                </nav>
              </>
            )}
          </div>
        ))}
        {mode && (
          <Modal
            title={
              mode === "accounts"
                ? tr("新增成员")
                : tr("重置密码 ·") + " " + mode.name
            }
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
