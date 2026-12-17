import { tr, episodeLabel, isEnglish, locale } from "./i18n";
import { VideoPlayer, pending } from "./VideoPlayer";
import { useAccess, UserMenu, type Person } from "./Identity";
import { useState, useRef, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  assetUrl,
  homeUrl,
  boardUrl,
  libraryUrl,
  read,
  write,
  reviewUrl,
  type Reference,
  type Version,
} from "./api";
import { LinkedAssets } from "./Catalog";
import { useSave } from "./ui";

type EventEntry = {
  id: number;
  action: string;
  message: string;
  owner: string;
  priority: string;
  category: string;
  reviewer: string;
  created: string;
  time_ms: number | null;
};
type Film = Version & { events: EventEntry[]; owner_id: string | null };
type Take = {
  id: string;
  board: string;
  code: string;
  number: number;
  title: string;
  scene: string;
  action: string;
  check: string;
  revision: number;
  dialogue: string;
  resources: Reference[];
  videos: Film[];
  poster?: string;
};
type Data = {
  members: Person[];
  title: string;
  archived: boolean;
  shots: Take[];
};
const params = new URLSearchParams(location.search);
const isTask = (film: Film) =>
  film.review === "待返工" || film.review === "返工中";
const assignment = (film: Film) =>
  film.events.find((e) =>
    ["退回返工", "更新返工", "开始返工"].includes(e.action),
  );
const time = (ms: number) =>
  String(Math.floor(ms / 60000)).padStart(2, "0") +
  ":" +
  ((ms % 60000) / 1000).toFixed(3).padStart(6, "0");
const statuses = [
  "待审核",
  "待复审",
  "待返工",
  "返工中",
  "已通过",
  "已重交",
  "未回片",
];
const statusLabel = (v?: Film) => v?.review || "未回片";

export function Screening({ project }: { project: string }) {
  const { data, error, refetch } = useQuery({
    queryKey: ["review", project],
    queryFn: () => read<Data>("/projects/" + project + "/reviews"),
    staleTime: Infinity,
    refetchInterval: (q) =>
      q.state.data?.shots.some((s) => s.videos.some(pending)) ? 5000 : false,
  });
  const [filter, setFilter] = useState(params.get("filter") ?? "all");
  const [episode, setEpisode] = useState("");
  const [query, search] = useState("");
  const [shotId, setShot] = useState(params.get("shot"));
  const [version, setVersion] = useState(params.get("version"));
  if (!data)
    return (
      <main className="status">{error?.message || tr("正在打开审片室…")}</main>
    );
  const rows = data.shots.flatMap((s) =>
    (s.videos.length ? s.videos : [undefined]).map((v) => ({ s, v })),
  );
  const matching = rows.filter(
    ({ s, v }) =>
      (!episode || s.board === episode) &&
      [
        s.code,
        s.action,
        s.dialogue,
        ...s.resources.flatMap((r) => [r.name, r.code]),
        v?.name,
        v?.note,
        ...(v?.events.flatMap((e) => [
          e.message,
          e.owner,
          e.reviewer,
          e.category,
          e.priority,
          tr(e.category),
          tr(e.priority),
        ]) ?? []),
      ]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  function fits(v: Film | undefined, k: string) {
    if (k === "all") return true;
    if (k === "rework") return !!v && isTask(v);
    return statusLabel(v) === k;
  }
  const visible = matching
    .filter(({ v }) => fits(v, filter))
    .sort((a, b) => {
      function rank(v?: Film) {
        return !v
          ? 9
          : isTask(v) && assignment(v)?.priority === "紧急"
            ? -1
            : statuses.indexOf(statusLabel(v));
      }
      return rank(a.v) - rank(b.v);
    });
  const current =
    visible.find(
      ({ s, v }) => s.id === shotId && (!version || version === v?.id),
    ) ??
    (visible[0]?.v
      ? visible[0]
      : (visible.find(({ s }) => s.poster) ?? visible[0]));
  const select = (s: Take, v?: Film, reset = false) => {
    if (reset) {
      search("");
      setFilter("all");
    }
    setShot(s.id);
    setVersion(v?.id ?? null);
    const scope =
      reset || filter === "all" ? "" : "&filter=" + encodeURIComponent(filter);
    history.replaceState(null, "", reviewUrl(project, s.id, v?.id) + scope);
  };
  const reload = async (s: Take, id?: string) => {
    const next = (await refetch()).data?.shots.find((row) => row.id === s.id);
    if (next) {
      const film = next.videos.find((v) => v.id === id);
      select(next, film, !fits(film, filter) || film?.id !== current.v?.id);
    }
  };
  return (
    <>
      <header>
        <h1>
          {data.title} <span>{tr("回片审核与返工")}</span>
        </h1>
        <nav>
          <a href={homeUrl(project)}>{tr("← 分集管理")}</a>
          <a href={libraryUrl(project)}>{tr("资产库")}</a>
          <a href={homeUrl(project) + "&view=media"}>{tr("媒体管理")}</a>
          <a href={homeUrl(project) + "&view=tasks"}>{tr("进度看板")}</a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="screening">
        <div className="tabs workTabs">
          {[
            ["all", "全部"],
            ["待审核", "待审核"],
            ["rework", "返工管理"],
            ["待复审", "待复审"],
            ["已通过", "已通过"],
            ["未回片", "未回片"],
          ].map(([k, name]) => (
            <button
              key={k}
              className={filter === k ? "on" : ""}
              onClick={() => setFilter(k)}
            >
              {tr(name)} {matching.filter((x) => fits(x.v, k)).length}
            </button>
          ))}
        </div>
        <div className="reviewLayout">
          <section className="queue">
            <div className="queueControls">
              <select
                aria-label={tr("分集")}
                value={episode}
                onChange={(e) => setEpisode(e.target.value)}
              >
                <option value="">{tr("全部分集")}</option>
                {[...new Map(data.shots.map((s) => [s.board, s])).values()].map(
                  (s) => (
                    <option key={s.board} value={s.board}>
                      {episodeLabel(s.number)} · {s.title}
                    </option>
                  ),
                )}
              </select>
              <select
                aria-label={tr("审核状态")}
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              >
                <option value="all">{tr("全部状态")}</option>
                <option value="rework">{tr("返工管理")}</option>
                {statuses.map((x) => (
                  <option key={x} value={x}>
                    {tr(x)}
                  </option>
                ))}
              </select>
              <input
                value={query}
                onChange={(e) => search(e.target.value)}
                aria-label={tr("查回片")}
                placeholder={tr("查镜号、资产、意见、负责人或优先级")}
              />
            </div>
            <div className="queueItems">
              {visible.map(({ s, v }) => {
                const task = v && isTask(v) && assignment(v);
                return (
                  <button
                    key={v?.id || s.id}
                    className={current.s === s && current.v === v ? "on" : ""}
                    onClick={() => select(s, v)}
                  >
                    {v?.poster && (
                      <img
                        className="filmCover"
                        alt=""
                        src={assetUrl(v.poster)}
                        loading="lazy"
                      />
                    )}
                    <div className="row">
                      <b>
                        {isEnglish()
                          ? episodeLabel(s.number)
                          : s.number + " 集"}{" "}
                        · {s.code} {v && " / V" + v.number}
                      </b>
                      <span
                        className={v?.review === "已通过" ? "label" : "badge"}
                      >
                        {tr(statusLabel(v))}
                      </span>
                    </div>
                    <small>
                      {task && task.priority === "紧急"
                        ? tr("紧急 ·") + " "
                        : ""}
                      {task && task.owner ? task.owner + "　" : ""}
                      {v?.name || s.action || tr("待上传视频")}
                    </small>
                  </button>
                );
              })}
            </div>
          </section>
          {current ? (
            <Screen
              key={current.v?.id || current.s.id}
              project={project}
              s={current.s}
              film={current.v}
              members={data.members}
              readonly={data.archived}
              reload={reload}
              switchTo={(v) => select(current.s, v, true)}
            />
          ) : (
            <div className="empty">
              {data.shots.length
                ? tr("没有符合条件的回片。")
                : tr("请先在项目中创建分集和镜头。")}
            </div>
          )}
        </div>
      </main>
    </>
  );
}

function Screen({
  project,
  s,
  film: v,
  readonly,
  members,
  reload,
  switchTo,
}: {
  project: string;
  s: Take;
  film?: Film;
  readonly: boolean;
  members: Person[];
  reload: (s: Take, id?: string) => Promise<void>;
  switchTo: (v: Film) => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [marker, mark] = useState<number | null>(null);
  const [controls, setControls] = useState(false);
  const [failed, fail] = useState(false);
  const { run, busy, error } = useSave();
  const route = "/episodes/" + s.board + "/shots/" + s.id + "/versions";
  const task = v && isTask(v);
  const assigned = v && assignment(v);
  const old = s.videos.find((f) => f.id === v?.replaces);
  const replacement = s.videos.find((f) => f.replaces === v?.id);
  const [compare, toggle] = useState(false);
  const { user, make, check, manage } = useAccess(project);
  const reviewer = user.name + " · " + user.username;
  const canReturn =
    make && (!task || manage || !v?.owner_id || v.owner_id === user.id);
  useEffect(() => {
    const active = document.querySelector<HTMLElement>(".queueItems .on");
    if (active?.parentElement) {
      const pane = active.parentElement;
      const delta =
        active.getBoundingClientRect().top - pane.getBoundingClientRect().top;
      if (delta < 0 || delta + active.offsetHeight > pane.clientHeight)
        pane.scrollTop += delta - (pane.clientHeight - active.offsetHeight) / 2;
    }
  }, [s.id, v?.id, v?.review]);
  function jump(ms: number) {
    const el = video.current;
    if (el) {
      el.pause();
      el.currentTime = ms / 1000;
      mark(ms);
    }
  }
  return (
    <section className="screen">
      <div className="row">
        <h2>
          {s.code}　{s.title}
        </h2>
        <a href={boardUrl(s.board) + "#" + s.code}>{tr("查看分镜 ↗")}</a>
      </div>
      <p className="brief">
        {s.action} {s.dialogue && "　「" + s.dialogue + "」"}
      </p>
      <div className="tabs versionTabs">
        {s.videos.map((x) => (
          <button
            key={x.id}
            className={x === v ? "on" : ""}
            onClick={() => switchTo(x)}
          >
            V{x.number} · {tr(x.review ?? "")}
            {x.active ? " " + tr("· 采用") : ""}
          </button>
        ))}
        {!readonly && make && v && !task && (
          <button className="plain" onClick={() => setControls(!controls)}>
            {controls ? tr("收起上传") : tr("＋ 上传回片")}
          </button>
        )}
      </div>
      <div className={"monitors" + (compare && old ? " twin" : "")}>
        {v ? (
          <figure>
            <VideoPlayer item={v} player={video} onFailure={fail} />
            <figcaption>
              {v.name}　{v.note}{" "}
              <a href={assetUrl(v.asset)} download={v.name}>
                {tr("下载")}
              </a>
            </figcaption>
          </figure>
        ) : (
          <div className="noFilm">
            {s.poster && <img alt={tr("分镜首帧")} src={assetUrl(s.poster)} />}
            <span>
              {s.poster ? tr("首帧参考 ·") + " " : ""}
              {tr("尚未上传回片")}
            </span>
          </div>
        )}
        {compare && old && (
          <figure>
            <VideoPlayer key={old.id} item={old} />
            <figcaption>
              {tr("返工前 · V")}
              {old.number}　{old.name}
            </figcaption>
          </figure>
        )}
      </div>
      {!!s.resources.length && <LinkedAssets project={project} shot={s} />}
      {s.check && (
        <p className="notice">
          {tr("核对")}　{s.check}
        </p>
      )}
      {old && (
        <div className="block">
          <div className="row">
            <b>
              {tr("返工来源 · V")}
              {old.number}
            </b>
            <nav>
              <button onClick={() => toggle(!compare)}>
                {compare ? tr("关闭对比") : tr("与旧版对比")}
              </button>
              <button onClick={() => switchTo(old)}>{tr("查看原意见")}</button>
            </nav>
          </div>
          <p>{old.events.find((e) => e.action === "退回返工")?.message}</p>
        </div>
      )}
      {replacement && (
        <button onClick={() => switchTo(replacement)}>
          {tr("查看重交版 V")}
          {replacement.number} →
        </button>
      )}
      {(!v || controls || task) && !readonly && canReturn && (
        <form
          className="upload returnUpload"
          onSubmit={(e) => {
            e.preventDefault();
            const body = new FormData(e.currentTarget);
            run(async () => {
              const next = await write(
                route +
                  "?revision=" +
                  s.revision +
                  "&slot=video" +
                  (task ? "&replaces=" + v!.id : ""),
                body,
                "POST",
              );
              setControls(false);
              await reload(s, next.version);
            });
          }}
        >
          <label>
            {task ? tr("重交返工版") : tr("上传回片")}{" "}
            {tr("· MP4 / WebM，最大 1024 MB")}
            <input type="file" required name="file" accept=".mp4,.webm" />
          </label>
          <label>
            {task ? tr("修改说明") : tr("版本备注")}
            <input name="note" maxLength={500} required={!!task} />
          </label>
          <button className="primary" disabled={busy}>
            {task ? tr("重交复审") : tr("提交审核")}
          </button>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
      {v && (
        <>
          {task && (
            <p className="notice">
              {tr(v.review ?? "")}　{tr(assigned?.priority || "")} ·{" "}
              {assigned?.owner || tr("未分配")}　
              {v.events.find((e) => e.action === "退回返工")?.message}
            </p>
          )}
          {!readonly && (make || check) && (
            <form
              key={v.events.length}
              className="decision"
              onSubmit={(e) => {
                e.preventDefault();
                const button = (e.nativeEvent as SubmitEvent)
                  .submitter as HTMLButtonElement;
                const action = button?.value || "意见";
                const body = {
                  ...Object.fromEntries(new FormData(e.currentTarget)),
                  action,
                  time_ms: marker,
                  owner_id:
                    new FormData(e.currentTarget).get("owner_id") || null,
                };
                run(async () => {
                  await write(
                    route + "/" + v.id + "/reviews?revision=" + s.revision,
                    body,
                    "POST",
                  );

                  await reload(s, v.id);
                  mark(null);
                });
              }}
            >
              <div className="row">
                <h3>{tr("审核意见")}</h3>
                <nav>
                  {marker !== null && (
                    <button type="button" onClick={() => mark(null)}>
                      {time(marker)} ×
                    </button>
                  )}
                  <button
                    type="button"
                    className="plain"
                    disabled={failed}
                    onClick={() => {
                      video.current?.pause();
                      mark(
                        Math.round((video.current?.currentTime || 0) * 1000),
                      );
                    }}
                  >
                    {tr("标记当前时间")}
                  </button>
                </nav>
              </div>
              <textarea
                aria-label={tr("审核意见")}
                name="message"
                rows={3}
                maxLength={4000}
                placeholder={tr(
                  "记录问题位置、修改要求或通过理由。退回和撤回时需填写原因。",
                )}
              />
              <div className="decisionFields">
                <label>
                  {tr("问题分类")}
                  <select
                    name="category"
                    defaultValue={task ? assigned?.category : "综合"}
                  >
                    {[
                      "综合",
                      "人物",
                      "道具",
                      "动作",
                      "连戏",
                      "口型",
                      "声音",
                      "画面",
                    ].map((x) => (
                      <option key={x} value={x}>
                        {tr(x)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {tr("记录人")}
                  <input value={reviewer} readOnly />
                </label>
                {!replacement && check && (
                  <>
                    <label>
                      {tr("返工负责人")}
                      <select
                        name="owner_id"
                        defaultValue={task ? v.owner_id || "" : ""}
                      >
                        <option value="">{tr("暂不分配")}</option>
                        {members
                          .filter((m) =>
                            ["管理员", "制片", "制作"].includes(m.role || ""),
                          )
                          .map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.name} · {m.username}
                            </option>
                          ))}
                      </select>
                    </label>
                    <label>
                      {tr("优先级")}
                      <select
                        name="priority"
                        defaultValue={task ? assigned?.priority : "普通"}
                      >
                        <option value="普通">{tr("普通")}</option>
                        <option value="紧急">{tr("紧急")}</option>
                      </select>
                    </label>
                  </>
                )}
              </div>
              <fieldset disabled={busy}>
                <button value="意见">{tr("添加意见")}</button>
                {!replacement &&
                  (task ? (
                    <>
                      {check && (
                        <button value="撤回返工">{tr("撤回返工")}</button>
                      )}
                      {v.review === "待返工" && (check || canReturn) && (
                        <button value="开始返工" className="primary">
                          {tr("开始返工")}
                        </button>
                      )}
                      {check && (
                        <button value="更新返工">{tr("更新返工")}</button>
                      )}
                    </>
                  ) : (
                    check && (
                      <>
                        <button className="reject" value="退回返工">
                          {tr("退回返工")}
                        </button>
                        {v.review !== "已通过" && (
                          <button value="通过">{tr("通过")}</button>
                        )}
                        {!v.active && (
                          <button className="primary" value="通过并采用">
                            {tr("通过并采用")}
                          </button>
                        )}
                      </>
                    )
                  ))}
              </fieldset>
            </form>
          )}
          <section className="history">
            <h3>
              {tr("审核与返工记录 ·")} {v.events.length}
            </h3>
            {v.events.map((ev) => (
              <article key={ev.id}>
                <div className="row">
                  <b>
                    {tr(ev.action)} · {tr(ev.category)}
                  </b>
                  {ev.time_ms !== null && (
                    <button onClick={() => jump(ev.time_ms!)}>
                      ▶ {time(ev.time_ms)}
                    </button>
                  )}
                  <small>
                    {ev.reviewer || tr("本机")}　
                    {new Date(ev.created).toLocaleString(locale())}
                  </small>
                </div>
                {ev.message && <p>{ev.message}</p>}
                {["开始返工", "退回返工", "更新返工"].includes(ev.action) && (
                  <small>
                    {tr(ev.priority)} · {ev.owner || tr("未分配")}
                  </small>
                )}
              </article>
            ))}
          </section>
        </>
      )}
    </section>
  );
}
