import { tr, quantity, isEnglish, episodeLabel, locale } from "./i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { boardUrl, homeUrl, read, reviewUrl, write } from "./api";
import { Actions, Modal, useSave } from "./ui";
import { type Person, useAccess, UserMenu } from "./Identity";

type Episode = {
  id: string;
  number: number;
  title: string;
  archived: boolean;
  shots: { id: string; code: string }[];
};
type Task = {
  id: string;
  title: string;
  revision: number;
  status: string;
  details: string;
  stage: string;
  priority: string;
  owner_id: string | null;
  due: string | null;
  board_id: string | null;
  shot_id: string | null;
  code: string | null;
  version_id: string | null;
  history: { at: string; by: string; action: string; message: string }[];
};
type Data = {
  title: string;
  archived: boolean;
  tasks: Task[];
  members: Person[];
  episodes: Episode[];
};
const columns = ["待开始", "进行中", "待验收", "已完成"];
const stages = [
  "策划",
  "剧本",
  "分镜",
  "资产",
  "视频",
  "声音",
  "剪辑",
  "审核",
  "交付",
  "其他",
];
const taskTitle = (task: Task) =>
  isEnglish() && task.version_id
    ? task.title.replace(/ · 视频返工$/, " · Video rework")
    : task.title;
const stageName = (stage: string) =>
  isEnglish() && stage === "审核" ? "Review" : tr(stage);
const params = new URLSearchParams(location.search);
const active = (t: Task) => t.status !== "已取消" && t.status !== "已完成";
const late = (t: Task) =>
  !!t.due && active(t) && new Date(t.due + "T23:59:59").getTime() < Date.now();
const nameOf = (data: Data, t: Task) =>
  data.members.find((m) => m.id === t.owner_id)?.name ||
  (t.owner_id ? tr("成员已停用或移除") : tr("未分配"));
function scope(data: Data, t: Task) {
  const e = data.episodes.find((e) => e.id === t.board_id);
  return e
    ? episodeLabel(e.number) + (t.code ? " · " + t.code : " · " + e.title)
    : tr("整个项目");
}
function Editor({
  data,
  task,
  path,
  close,
  saved,
}: {
  data: Data;
  task?: Task;
  path: string;
  close: () => void;
  saved: (id: string) => Promise<void>;
}) {
  const [revision] = useState(task?.revision);
  const [episode, choose] = useState(
    task ? (task.board_id ?? "") : (params.get("episode") ?? ""),
  );
  const { run, busy, error } = useSave();
  const ep = data.episodes.find((x) => x.id === episode);
  return (
    <Modal
      title={task ? tr("编辑任务") : tr("分配制作任务")}
      close={close}
      busy={busy}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          const body = {
            ...Object.fromEntries(form),
            board_id: episode || null,
            shot_id: form.get("shot_id") || null,
            due: form.get("due") || null,
          };
          run(async () => {
            const r = await write(
              path + (task ? "/" + task.id + "?revision=" + revision : ""),
              body,
              task ? "PUT" : "POST",
            );
            await saved(r.id);
          });
        }}
      >
        <div className="formGrid">
          <label className="full">
            {tr("任务名称")}
            <input
              name="title"
              autoFocus
              required
              maxLength={100}
              defaultValue={task?.title}
              placeholder={tr("交付内容或需要解决的问题")}
            />
          </label>
          <label>
            {tr("制作环节")}
            <select
              name="stage"
              defaultValue={
                task?.stage || (params.get("shot") ? "分镜" : "策划")
              }
            >
              {stages.map((s) => (
                <option key={s} value={s}>
                  {stageName(s)}
                </option>
              ))}
            </select>
          </label>
          <label>
            {tr("负责人")}
            <select
              name="owner_id"
              required
              defaultValue={task?.owner_id ?? ""}
            >
              <option value="">{tr("选择项目成员")}</option>
              {data.members
                .filter((m) => m.role !== "只读")
                .map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} · {m.username}
                  </option>
                ))}
            </select>
          </label>
          <label>
            {tr("分集")}
            <select value={episode} onChange={(e) => choose(e.target.value)}>
              <option value="">{tr("整个项目")}</option>
              {data.episodes
                .filter((e) => !e.archived)
                .map((e) => (
                  <option value={e.id} key={e.id}>
                    {episodeLabel(e.number)} · {e.title}
                  </option>
                ))}
            </select>
          </label>
          <label>
            {tr("关联镜头")}
            <select
              name="shot_id"
              key={episode}
              disabled={!ep}
              defaultValue={
                task ? (task.shot_id ?? "") : (params.get("shot") ?? "")
              }
            >
              <option value="">{tr("不限定镜头")}</option>
              {ep?.shots.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.code}
                </option>
              ))}
            </select>
          </label>
          <label>
            {tr("优先级")}
            <select name="priority" defaultValue={task?.priority}>
              <option value="普通">{tr("普通")}</option>
              <option value="紧急">{tr("紧急")}</option>
            </select>
          </label>
          <label>
            {tr("截止日期")}
            <input name="due" type="date" defaultValue={task?.due ?? ""} />
          </label>
          <label className="full">
            {tr("制作要求")}
            <textarea
              rows={4}
              maxLength={4000}
              name="details"
              defaultValue={task?.details}
            />
          </label>
        </div>
        <Actions
          close={close}
          label={task ? tr("保存修改") : tr("分配任务")}
          error={error}
          busy={busy}
        />
      </form>
    </Modal>
  );
}
function Detail({
  task: t,
  data,
  project,
  path,
  close,
  edit,
  saved,
}: {
  task: Task;
  data: Data;
  project: string;
  path: string;
  close: () => void;
  edit: () => void;
  saved: (id: string) => Promise<void>;
}) {
  const { manage, user, role } = useAccess(project);
  const { busy, error, run } = useSave();
  const work = manage || (role !== "只读" && user.id === t.owner_id);
  const [message, type] = useState("");
  const actions = [];
  if (work && t.status === "待开始") actions.push("开始制作");
  if (work && t.status === "进行中") actions.push("提交验收");
  if (manage && t.status === "待验收") actions.push("验收通过", "退回修改");
  if (manage) actions.push(active(t) ? "取消任务" : "重新打开");
  const episode = data.episodes.find((e) => e.id === t.board_id);
  const valid =
    episode &&
    !episode.archived &&
    (!t.shot_id || episode.shots.some((s) => s.id === t.shot_id));
  return (
    <Modal title={taskTitle(t)} close={close} busy={busy}>
      <section className="teamBody taskDetail">
        <div className="row">
          <span className="label">
            {stageName(t.stage)}　/　{tr(t.status)}
          </span>
          <span className={late(t) ? "warn" : ""}>
            {nameOf(data, t)}　{t.due || tr("未定截止日")}
          </span>
        </div>
        <nav>
          {valid ? (
            <a href={boardUrl(episode.id) + (t.code ? "#" + t.code : "")}>
              {scope(data, t)} ↗
            </a>
          ) : (
            <small>
              {scope(data, t)}
              {episode ? " " + tr("· 已归档或移出") : ""}
            </small>
          )}
          {t.version_id && valid && (
            <a
              className="primary"
              href={reviewUrl(project, t.shot_id!, t.version_id)}
            >
              {tr("进入回片审核 →")}
            </a>
          )}
          {!data.archived && manage && !t.version_id && active(t) && (
            <button onClick={edit}>{tr("编辑任务")}</button>
          )}
        </nav>
        {t.details && <p>{t.details}</p>}
        {t.version_id ? (
          <small>
            {tr("返工状态随视频审核同步，分工和重交在回片页处理。")}
          </small>
        ) : (
          !data.archived &&
          actions.length > 0 && (
            <>
              <textarea
                aria-label={tr("处理说明")}
                value={message}
                onChange={(e) => type(e.target.value)}
                rows={3}
                maxLength={2000}
                placeholder={tr("填写交付说明或修改意见")}
              />
              {error && <p role="alert">{error}</p>}
              <nav>
                {actions.map((action, i) => (
                  <button
                    key={action}
                    className={
                      i === 0 && action !== "取消任务" ? "primary" : ""
                    }
                    disabled={busy}
                    onClick={() => {
                      if (
                        action === "取消任务" &&
                        !confirm(tr("取消此任务并保留记录？"))
                      )
                        return;
                      run(async () => {
                        await write(
                          path + "/" + t.id + "/actions?revision=" + t.revision,
                          { action, message },
                          "POST",
                        );
                        await saved(t.id);
                        type("");
                      });
                    }}
                  >
                    {tr(action)}
                  </button>
                ))}
              </nav>
            </>
          )
        )}
        <section className="history">
          <h3>{tr("任务记录")}</h3>
          {t.history.map((h, i) => (
            <article key={i}>
              <b>{tr(h.action)}</b>　
              <small>
                {h.by}　{new Date(h.at).toLocaleString(locale())}
              </small>
              <p>
                {isEnglish() && ["分配任务", "更新任务"].includes(h.action)
                  ? h.message.replace(/ · 未定截止日$/, " · No due date")
                  : h.message}
              </p>
            </article>
          ))}
        </section>
      </section>
    </Modal>
  );
}
export function Tasks({ project }: { project: string }) {
  const { user, manage, role } = useAccess(project);
  const path = "/projects/" + project + "/tasks";
  const { data, error, refetch } = useQuery({
    queryKey: ["tasks", project],
    queryFn: () => read<Data>(path),
    refetchInterval: 20000,
    retry: false,
  });
  const [person, who] = useState("");
  const [ep, filter] = useState("");
  const [stage, change] = useState("");
  const [scopeFilter, tab] = useState("全部");
  const [q, search] = useState("");
  const [id, pick] = useState(params.get("task"));
  const [editing, edit] = useState(params.has("new"));
  if (!data)
    return (
      <main className="status">
        {error?.message || tr("正在打开进度看板…")}{" "}
        <a href="/">{tr("项目空间")}</a>
      </main>
    );
  const can = manage && !data.archived;
  const chosen = data.tasks.find((t) => t.id === id);
  const list = data.tasks
    .filter(
      (t) =>
        (scopeFilter === "已取消"
          ? t.status === "已取消"
          : t.status !== "已取消") &&
        (scopeFilter !== "我的任务" || t.owner_id === user.id) &&
        (scopeFilter !== "已逾期" || late(t)) &&
        (!person || t.owner_id === person) &&
        (!ep || t.board_id === ep) &&
        (!stage || t.stage === stage) &&
        [taskTitle(t), t.details, t.code, nameOf(data, t)]
          .join(" ")
          .toLowerCase()
          .includes(q.trim().toLowerCase()),
    )
    .sort(
      (a, b) =>
        Number(late(b)) - Number(late(a)) ||
        Number(b.priority === "紧急") - Number(a.priority === "紧急") ||
        (a.due || "9999").localeCompare(b.due || "9999"),
    );
  const tasks = data.tasks.filter((t) => t.status !== "已取消");
  const done = tasks.filter((t) => t.status === "已完成").length;
  const percent = tasks.length ? Math.round((done / tasks.length) * 100) : 0;
  const show = (id: string | null) => {
    pick(id);
    edit(false);
    history.replaceState(
      null,
      "",
      homeUrl(project) + "&view=tasks" + (id ? "&task=" + id : ""),
    );
  };
  const saved = async (id: string) => {
    await refetch();
    show(id);
  };
  return (
    <>
      <header>
        <h1>
          {data.title} <span>{tr("进度看板")}</span>
        </h1>
        <nav>
          <a href={homeUrl(project)}>{tr("← 分集管理")}</a>
          <a href={reviewUrl(project)}>{tr("回片审核")}</a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="teamPage">
        <div className="row teamHeading">
          <h2>
            {tr("制作进度")}{" "}
            <small>
              {tr(role)}　/　{quantity(data.members.length, "位成员")}
            </small>
          </h2>
          {can && (
            <button
              className="primary"
              onClick={() => {
                pick(null);
                edit(true);
              }}
            >
              {tr("＋ 分配任务")}
            </button>
          )}
        </div>
        <section className="rollup">
          <div>
            <div className="row">
              <span>{tr("任务完成率")}</span>
              <b>{percent}%</b>
            </div>
            <div className="track">
              <div style={{ width: percent + "%" }} />
            </div>
            <small>
              {tr("已完成")} {done} / {quantity(tasks.length, "项")}
            </small>
          </div>
          {[
            ["制作中", tasks.filter((t) => t.status === "进行中").length],
            ["待验收", tasks.filter((t) => t.status === "待验收").length],
            [
              "待处理返工",
              tasks.filter((t) => t.version_id && active(t)).length,
            ],
            ["已逾期", tasks.filter(late).length],
          ].map(([title, count]) => (
            <div key={title}>
              <small>{tr(String(title))}</small>
              <strong>{count}</strong>
            </div>
          ))}
        </section>
        <nav className="taskFilters tabs">
          {["全部", "我的任务", "已逾期", "已取消"].map((x) => (
            <button
              key={x}
              className={scopeFilter === x ? "on" : ""}
              onClick={() => {
                tab(x);
                who("");
              }}
            >
              {tr(x)}
            </button>
          ))}
          <select
            aria-label={tr("筛选负责人")}
            value={person}
            onChange={(e) => {
              who(e.target.value);
              if (scopeFilter === "我的任务") tab("全部");
            }}
          >
            <option value="">{tr("全部成员")}</option>
            {data.members.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
          <select
            aria-label={tr("筛选分集")}
            value={ep}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">{tr("全部分集")}</option>
            {data.episodes.map((e) => (
              <option key={e.id} value={e.id}>
                {episodeLabel(e.number)}
              </option>
            ))}
          </select>
          <select
            aria-label={tr("筛选环节")}
            value={stage}
            onChange={(e) => change(e.target.value)}
          >
            <option value="">{tr("全部环节")}</option>
            {[...stages, "返工"].map((x) => (
              <option key={x} value={x}>
                {stageName(x)}
              </option>
            ))}
          </select>
          <input
            type="search"
            aria-label={tr("搜索任务")}
            value={q}
            onChange={(e) => search(e.target.value)}
            placeholder={tr("查任务、镜号、成员")}
          />
        </nav>
        <section className="kanban">
          {(scopeFilter === "已取消" ? ["已取消"] : columns).map((status) => {
            const cards = list.filter((t) => t.status === status);
            return (
              <section key={status} className="lane">
                <div className="row">
                  <h3>{tr(status)}</h3>
                  <span>{cards.length}</span>
                </div>
                {cards.map((t) => (
                  <button
                    key={t.id}
                    className="ticket"
                    onClick={() => show(t.id)}
                  >
                    <div className="row">
                      <span className="label">{stageName(t.stage)}</span>
                      {t.priority === "紧急" && (
                        <span className="warn">{tr("紧急")}</span>
                      )}
                    </div>
                    <h3>{taskTitle(t)}</h3>
                    <small>{scope(data, t)}</small>
                    <div className="row">
                      <span>{nameOf(data, t)}</span>
                      <small className={late(t) ? "warn" : ""}>
                        {late(t) ? tr("逾期 ·") + " " : ""}
                        {t.due || tr("无截止日")}
                      </small>
                    </div>
                  </button>
                ))}
                {!cards.length && (
                  <div className="vacant">
                    {status === "待开始" && can && !data.tasks.length ? (
                      <button className="plain" onClick={() => edit(true)}>
                        {tr("＋ 分配首个任务")}
                      </button>
                    ) : (
                      tr("暂无任务")
                    )}
                  </div>
                )}
              </section>
            );
          })}
        </section>
        {can && editing ? (
          <Editor
            task={chosen}
            data={data}
            path={path}
            close={() => show(null)}
            saved={saved}
          />
        ) : (
          chosen && (
            <Detail
              key={chosen.id}
              task={chosen}
              data={data}
              project={project}
              path={path}
              edit={() => edit(true)}
              close={() => show(null)}
              saved={saved}
            />
          )
        )}
      </main>
    </>
  );
}
