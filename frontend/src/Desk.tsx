import { useEffect, useLayoutEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { read, write, homeUrl, reviewUrl } from "./api";
import { tr, locale, episodeLabel, notification, isEnglish } from "./i18n";
import { UserMenu, useAccess } from "./Identity";
import { Brief } from "./Brief";
import { Deliveries } from "./Deliveries";
import { Icon } from "./Navigation";
import { stageName } from "./Tasks";

export type DeskShot = {
  id: string;
  board: string;
  code: string;
  project: string;
  episode: number;
  shot_revision: number;
  ready: boolean;
  required: boolean;
  input_status: string;
};
export type DeskTask = {
  board: string | null;
  id: string;
  project: string;
  shot_id: string | null;
  title: string;
  status: string;
  stage: string;
  priority: string;
  due: string | null;
  start_date: string | null;
  mine: boolean;
  owner_name: string | null;
  needs_assignment: boolean;
  blockers: string[];
  delivery: string | null;
  rework: string | null;
  video: boolean;
  returned: boolean;
};
type Review = {
  id: string;
  shot_id: string;
  number: number;
  status: string;
  mine: boolean;
  can_review: boolean;
  input_check: boolean;
  created: string;
};
type Measure = { done: number; total: number };
type Data = {
  projects: Record<string, string>;
  episodes: {
    delivery: Measure;
    board: string;
    project: string;
    number: number;
    name: string;
  }[];
  tasks: DeskTask[];
  shots: DeskShot[];
  reviews: Review[];
  references: { shot_id: string; name: string; status: string }[];
  progress: { work: Measure; picture: Measure; delivery: Measure };
  notices: {
    id: number;
    project: string;
    body: string;
    url: string;
    seen: boolean;
    created: string;
  }[];
};
const params = new URLSearchParams(location.search);
function day(d: Date) {
  return [
    d.getFullYear(),
    String(d.getMonth() + 1).padStart(2, "0"),
    String(d.getDate()).padStart(2, "0"),
  ].join("-");
}
export const shotName = (s: DeskShot) =>
  episodeLabel(s.episode) + " · " + s.code;
const taskUrl = (t: DeskTask) =>
  homeUrl(t.project) + "&view=tasks&task=" + t.id;
const inputUrl = (s: DeskShot) =>
  homeUrl(s.project) + "&view=inputs&shot=" + s.id;
function when(iso: string) {
  return new Date(iso).toLocaleString(locale(), {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}
function Meter({
  label,
  value,
  hint,
  open,
}: {
  label: string;
  value: Measure;
  hint: string;
  open?: () => void;
}) {
  const rate = value.total
    ? Math.round((value.done * 100) / value.total)
    : null;
  return (
    <button className="deskMeter" onClick={open} disabled={!open}>
      <span>
        {tr(label)}
        <b>{rate === null ? "—" : rate + "%"}</b>
      </span>
      <span className="meterTrack">
        <i style={{ width: (rate || 0) + "%" }} />
      </span>
      <small>
        {value.total
          ? value.done + " / " + value.total + "　" + tr(hint)
          : tr("尚未定义范围")}
      </small>
    </button>
  );
}
export function Desk({ project }: { project: string }) {
  const { user, make } = useAccess(project);
  const { data, error, refetch, isFetching } = useQuery({
    queryKey: ["desk", project],
    queryFn: () => read<Data>("/desk" + (project ? "?project=" + project : "")),
    refetchInterval: 20000,
    retry: 1,
  });
  const [saved] = useState(() => {
    const state = history.state?.desk;
    return state?.account === user.id && state?.project === project
      ? (state as {
          filter: string;
          search: string;
          board: string;
          top: number;
        })
      : undefined;
  });
  const [tab, setTab] = useState(params.get("tab") || "mine");
  const [filter, setFilter] = useState(saved?.filter || "全部");
  const [board, selectBoard] = useState(saved?.board || "");
  const [brief, openBrief] = useState<DeskShot>();
  const [search, type] = useState(saved?.search || "");
  const [batch, openBatch] = useState<string | null>(params.get("batch"));
  const [failure, fail] = useState("");
  const loaded = !!data;
  useLayoutEffect(() => {
    if (loaded && saved?.top) window.scrollTo(0, saved.top);
  }, [loaded, saved]);
  useEffect(() => {
    // Only preserve navigation state in this history entry, never in shared links.
    const save = () => {
      const desk = {
        account: user.id,
        project,
        filter,
        search,
        board,
        top: window.scrollY,
      };
      history.replaceState({ desk }, "");
    };
    window.addEventListener("pagehide", save);
    return () => window.removeEventListener("pagehide", save);
  }, [user.id, project, filter, search, board]);
  if (!data)
    return (
      <main className="status">
        {error?.message || tr("载入中…")} <a href="/">{tr("返回项目空间")}</a>
      </main>
    );
  const base = project ? homeUrl(project) : "/?";
  const map = new Map(data.shots.map((s) => [s.id, s]));
  const currentDay = new Date();
  const today = day(currentDay);
  const week = new Date(currentDay);
  week.setDate(week.getDate() + 6);
  const open = data.tasks.filter((t) => t.status !== "已完成");
  const mine = open.filter((t) => t.mine);
  const blocked = (t: DeskTask) => t.blockers.length > 0;
  const late = (t: DeskTask) => !!t.due && t.due < today;
  const due = (t: DeskTask) => !!t.due && t.due >= today && t.due <= day(week);
  const pending = data.reviews.filter((r) => r.can_review);
  const submitted = data.reviews.filter((r) => r.mine);
  const review = tab === "sent" ? submitted : pending;
  const scope =
    tab === "progress" && data.episodes.some((e) => e.board === board)
      ? board
      : "";
  const production = scope
    ? data.tasks.filter((t) => t.board === scope)
    : data.tasks;
  const required = data.shots.filter(
    (s) => s.required && (!scope || s.board === scope),
  );
  const needs = required.filter((s) => !s.ready);
  const complete = production.filter((t) => t.status === "已完成");
  const work = scope
    ? { done: complete.length, total: production.length }
    : data.progress.work;
  const picture = scope
    ? { done: required.length - needs.length, total: required.length }
    : data.progress.picture;
  const menus = [
    ["mine", "我的任务", mine.length],
    ["review", "待我审核", pending.length],
    ["refs", "待补参考", data.references.length],
    ["sent", "我交的待审片", submitted.length],
    ["progress", "生产进度", open.length],
    ["notices", "通知", data.notices.filter((n) => !n.seen).length],
  ] as const;
  function change(to: string, value = "全部") {
    if (to !== "progress") selectBoard("");
    setTab(to);
    setFilter(value);
    type("");
    const url = new URL(location.href);
    url.searchParams.set("tab", to);
    history.replaceState(null, "", url);
  }
  function editBatch(id: string | null) {
    openBatch(id);
    const url = new URL(location.href);
    if (id && id !== "new") url.searchParams.set("batch", id);
    else url.searchParams.delete("batch");
    history.replaceState(null, "", url);
    if (!id) void refetch();
  }
  const showed =
    tab === "progress" ? production.filter((t) => t.status !== "已完成") : mine;
  const listFilter: Record<string, (t: DeskTask) => boolean> = {
    全部: () => true,
    可开工: (t) => t.status === "待开始" && !blocked(t) && !t.needs_assignment,
    进行中: (t) => t.status === "进行中" && !blocked(t),
    被阻塞: blocked,
    待修改: (t) => (!!t.rework && t.status !== "待验收") || t.returned,
    等待确认: (t) => t.status === "待验收",
    七日内到期: due,
    已逾期: late,
    ...(tab === "progress"
      ? { 待接手: (t: DeskTask) => t.needs_assignment }
      : {}),
  };
  const matches = (...parts: (string | undefined)[]) =>
    parts.join(" ").toLowerCase().includes(search.trim().toLowerCase());
  const rows = (filter === "已完成" ? complete : showed).filter(
    (t) =>
      (filter === "已完成" || listFilter[filter]?.(t)) &&
      matches(
        t.title,
        t.owner_name ?? "",
        t.stage,
        stageName(t.stage),
        data.projects[t.project],
        t.shot_id && map.has(t.shot_id) ? shotName(map.get(t.shot_id)!) : "",
      ),
  );
  const searchable = tab === "progress" || tab === "mine";
  const viewer = (s: DeskShot) => (
    <button className="plain" onClick={() => openBrief(s)}>
      {tr("任务包")} ↗
    </button>
  );
  const shotRows = needs.filter((s) =>
    matches(s.code, shotName(s), data.projects[s.project]),
  );
  const empty = <p className="deskEmpty">{tr("当前范围暂无记录")}</p>;
  return (
    <>
      <header className="deskHeader">
        <h1>
          {data.projects[project] || tr("织光")} <span>{tr("个人工作台")}</span>
        </h1>
        <nav>
          <a href={project ? base : "/"}>{tr("← 项目空间")}</a>
          {project && (
            <>
              <a href={base + "&view=schedule"}>{tr("团队排产")}</a>
              <a href={base + "&view=tasks"}>{tr("进度看板")}</a>
              <a href={base + "&view=releases"}>{tr("交付中心")}</a>
            </>
          )}
          <UserMenu project={project || undefined} />
        </nav>
      </header>
      <main className="teamPage deskPage">
        <div className="deskHeading">
          <div>
            <span className="deskCaption">
              {currentDay.toLocaleDateString(locale(), {
                weekday: "long",
                month: "long",
                day: "numeric",
              })}
              　/　{user.name}
            </span>
            <h2>{tr("工作概览")}</h2>
          </div>
          <nav>
            <select
              aria-label={tr("项目范围")}
              value={project}
              onChange={(e) =>
                location.assign(
                  (e.target.value ? homeUrl(e.target.value) + "&" : "/?") +
                    "view=desk&tab=" +
                    tab,
                )
              }
            >
              <option value="">{tr("全部项目")}</option>
              {Object.entries(data.projects).map(([id, title]) => (
                <option key={id} value={id}>
                  {title}
                </option>
              ))}
            </select>
            {tab === "progress" && data.episodes.length > 0 && (
              <select
                aria-label={tr("筛选分集")}
                value={scope}
                onChange={(e) => {
                  selectBoard(e.target.value);
                  setFilter("全部");
                  type("");
                }}
              >
                <option value="">{tr("全部分集")}</option>
                {data.episodes.map((e) => (
                  <option key={e.board} value={e.board}>
                    {!project && data.projects[e.project] + " · "}
                    {episodeLabel(e.number)} · {e.name}
                  </option>
                ))}
              </select>
            )}
            <button disabled={isFetching} onClick={() => void refetch()}>
              {tr("刷新")}
            </button>
            {project && make && (
              <button className="primary" onClick={() => editBatch("new")}>
                <Icon name="upload" />
                {tr("批次交付")}
              </button>
            )}
          </nav>
        </div>
        <section className="deskMetrics">
          <Meter
            label="制作进度"
            value={work}
            hint="任务完成"
            open={() => change("progress")}
          />
          <Meter
            label="画面就绪"
            value={picture}
            hint="必交镜头已采用"
            open={() => change("progress", "缺少合格画面")}
          />
          <Meter
            label="正式交付"
            value={
              data.episodes.find((e) => e.board === scope)?.delivery ??
              data.progress.delivery
            }
            hint="已签发"
            open={
              project
                ? () =>
                    location.assign(
                      base +
                        "&view=releases" +
                        (scope ? "&episode=" + encodeURIComponent(scope) : ""),
                    )
                : undefined
            }
          />
        </section>
        <div className="deskLayout">
          <aside>
            <div className="deskSwitch">
              {menus.map(([id, label, count]) => (
                <button
                  key={id}
                  aria-pressed={tab === id}
                  onClick={() => change(id)}
                >
                  {tr(label)} <b>{count}</b>
                </button>
              ))}
            </div>
            <div className="deskTodos">
              <small>{tr("我的时间表")}</small>
              {(
                [
                  ["七日内到期", due],
                  ["已逾期", late],
                  ["被阻塞", blocked],
                ] as const
              ).map(([label, fn]) => (
                <button key={label} onClick={() => change("mine", label)}>
                  {tr(label)}
                  <b>{mine.filter(fn).length}</b>
                </button>
              ))}
            </div>
          </aside>
          <section className="deskBoard">
            <div className="deskSection">
              <h3>{tr(menus.find((m) => m[0] === tab)?.[1] || "我的任务")}</h3>
              {searchable && (
                <input
                  type="search"
                  aria-label={tr("搜索成员、工序、任务或镜号")}
                  placeholder={tr("搜索成员、工序、任务或镜号")}
                  value={search}
                  onChange={(e) => type(e.target.value)}
                />
              )}
            </div>
            {(error || failure) && (
              <p role="alert">{failure || error?.message}</p>
            )}
            {searchable && (
              <>
                <nav className="deskFilters">
                  {Object.entries(listFilter).map(([name, fn]) => (
                    <button
                      key={name}
                      aria-pressed={filter === name}
                      onClick={() => setFilter(name)}
                    >
                      {tr(
                        tab === "progress" && name === "全部" ? "未完成" : name,
                      )}{" "}
                      <span>{showed.filter(fn).length}</span>
                    </button>
                  ))}
                  {tab === "progress" && (
                    <button
                      aria-pressed={filter === "已完成"}
                      onClick={() => setFilter("已完成")}
                    >
                      {tr("已完成")} <span>{complete.length}</span>
                    </button>
                  )}
                  {tab === "progress" && (
                    <button
                      aria-pressed={filter === "缺少合格画面"}
                      onClick={() => setFilter("缺少合格画面")}
                    >
                      {tr("缺少合格画面")} <span>{needs.length}</span>
                    </button>
                  )}
                </nav>
                {filter === "缺少合格画面"
                  ? shotRows.length
                    ? shotRows.map((s) => (
                        <article key={s.id} className="deskEntry">
                          <div>
                            <small>{data.projects[s.project]}</small>
                            <h4>{shotName(s)}</h4>
                          </div>
                          <a href={inputUrl(s)}>{tr(s.input_status)}</a>
                          <a href={reviewUrl(s.project, s.id)}>
                            {tr("回片审核")} ↗
                          </a>
                        </article>
                      ))
                    : empty
                  : rows.length
                    ? rows.map((t) => {
                        const s = t.shot_id ? map.get(t.shot_id) : undefined;
                        const status = t.needs_assignment
                          ? "待接手"
                          : blocked(t)
                            ? "被阻塞"
                            : t.status;
                        const title =
                          isEnglish() && t.rework
                            ? t.title.replace(/ · 视频返工$/, " · Video rework")
                            : s && t.title === s.code + " · " + t.stage
                              ? s.code + " · " + stageName(t.stage)
                              : t.title;
                        return (
                          <article key={t.id} className="deskEntry">
                            <div>
                              <small>
                                {data.projects[t.project]}
                                {s && "　/　" + shotName(s)}　·　
                                {stageName(t.stage)}
                                {tab === "progress" &&
                                  t.owner_name &&
                                  " · " + t.owner_name}
                              </small>
                              <h4>
                                <a href={taskUrl(t)}>{title}</a>
                                {t.priority === "紧急" && <em>{tr("紧急")}</em>}
                              </h4>
                              {blocked(t) && (
                                <p className="deskReason">
                                  {t.blockers.map(tr).join(" · ")}{" "}
                                  {s && (
                                    <a href={inputUrl(s)}>
                                      {tr("查看参考依赖")} ↗
                                    </a>
                                  )}
                                </p>
                              )}
                            </div>
                            <div>
                              <span
                                className={
                                  blocked(t) || t.needs_assignment
                                    ? "warn"
                                    : "deskStatus"
                                }
                              >
                                {tr(status)}
                              </span>
                              <small
                                className={
                                  t.status !== "已完成" && late(t) ? "warn" : ""
                                }
                              >
                                {t.due || tr("无截止日")}
                              </small>
                            </div>
                            <nav>
                              {s && viewer(s)}
                              {t.rework && s ? (
                                <a href={reviewUrl(t.project, s.id, t.rework)}>
                                  {tr("返工管理")} ↗
                                </a>
                              ) : (
                                <a href={taskUrl(t)}>{tr("打开任务")} ↗</a>
                              )}
                            </nav>
                          </article>
                        );
                      })
                    : empty}
              </>
            )}
            {(tab === "review" || tab === "sent") &&
              (review.length
                ? review.map((r) => {
                    const s = map.get(r.shot_id)!;
                    return (
                      <article key={r.id} className="deskEntry">
                        <div>
                          <small>
                            {data.projects[s.project]}　·　{when(r.created)}
                          </small>
                          <h4>
                            {shotName(s)}　V{r.number}
                          </h4>
                        </div>
                        <span className={r.input_check ? "warn" : "deskStatus"}>
                          {tr(r.input_check ? "旧输入待核对" : r.status)}
                        </span>
                        <nav>
                          <a href={reviewUrl(s.project, s.id, r.id)}>
                            {tr("查看回片")} ↗
                          </a>
                        </nav>
                      </article>
                    );
                  })
                : empty)}
            {tab === "refs" &&
              (data.references.length
                ? data.references.map((r, i) => {
                    const s = map.get(r.shot_id)!;
                    return (
                      <article key={i} className="deskEntry">
                        <div>
                          <small>
                            {data.projects[s.project]} · {shotName(s)}
                          </small>
                          <h4>{r.name}</h4>
                        </div>
                        <span className="warn">{tr(r.status)}</span>
                        <a href={inputUrl(s)}>{tr("查看参考依赖")} ↗</a>
                      </article>
                    );
                  })
                : empty)}
            {tab === "notices" &&
              (data.notices.length
                ? data.notices.map((n) => (
                    <button
                      key={n.id}
                      className="deskNote"
                      onClick={async () => {
                        try {
                          if (!n.seen) await write("/notices?notice=" + n.id);
                          location.assign(n.url);
                        } catch (e) {
                          fail((e as Error).message);
                        }
                      }}
                    >
                      <small>
                        {data.projects[n.project]}　·　{when(n.created)}　
                        {!n.seen && tr("未读")}
                      </small>
                      {notification(n.body, n.url)}
                    </button>
                  ))
                : empty)}
          </section>
        </div>
      </main>
      {brief && (
        <Brief
          project={brief.project}
          shot={brief.id}
          close={() => openBrief(undefined)}
        />
      )}
      {batch && project && make && (
        <Deliveries
          project={project}
          id={batch}
          shots={data.shots}
          tasks={mine}
          open={editBatch}
        />
      )}
    </>
  );
}
