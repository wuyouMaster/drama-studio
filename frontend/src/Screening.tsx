import { shotFieldLabel, tr, episodeLabel, isEnglish, locale } from "./i18n";
import { VideoPlayer, pending } from "./VideoPlayer";
import { useAccess, UserMenu, type Person } from "./Identity";
import { useState, useRef, useEffect, type CSSProperties } from "react";
import {
  keepPreviousData,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  assetUrl,
  requestId,
  homeUrl,
  boardUrl,
  libraryUrl,
  read,
  write,
  reviewUrl,
  type Reference,
  type Version,
} from "./api";
import { ReviewIssues, type Issue } from "./ReviewIssues";
import { Ink, type Drawing } from "./Ink";
import { MarkerExport } from "./MarkerExport";
import { Comparison, Transport, readPair } from "./Comparison";
import { SceneReel } from "./SceneReel";
import { Icon } from "./Navigation";
import "./screening.css";
import { Brief } from "./Brief";
import { LinkedAssets } from "./Catalog";
import { useSave } from "./ui";

type EventEntry = {
  drawing?: Drawing | null;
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
export type Film = Version & {
  events: EventEntry[];
  owner_id: string | null;
  duration_ms: number | null;
  self_review_blocked: boolean;
  input_check: boolean;
  has_origin: boolean;
};
export type Take = {
  frames: number;
  fps: number;
  issues: Issue[];
  id: string;
  board: string;
  code: string;
  number: number;
  title: string;
  scene: string;
  action: string;
  check: string;
  revision: number;
  shot_revision: number;
  last_change: { by: string; action: string; created: string } | null;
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
  page: number;
  entries: [string, string | null][];
  counts: Record<string, number>;
  episodes: { board: string; number: number; title: string }[];
};
const pageSize = 20;
const categories = [
  "综合",
  "人物",
  "道具",
  "动作",
  "连戏",
  "口型",
  "声音",
  "画面",
];
const validId = (id: string | null) =>
  id && /^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(id) ? id : null;
const params = new URLSearchParams(location.search);
const isTask = (film: Film) =>
  film.review === "待返工" || film.review === "返工中";
const assignment = (film: Film) =>
  film.events.find((e) =>
    ["退回返工", "更新返工", "开始返工"].includes(e.action),
  );
// An event describes a past assignment. The live task can have changed owners.
function ownerLabel(film: Film, members: Person[]) {
  const owner = members.find((m) => m.id === film.owner_id);
  return owner ? owner.name + " · " + owner.username : tr("待接手");
}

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
  const client = useQueryClient();
  const [filter, setFilter] = useState(params.get("filter") ?? "all");
  const [episode, setEpisode] = useState("");
  const [query, search] = useState("");
  const [term, setTerm] = useState("");
  const [page, setPage] = useState(0);
  const [shotId, setShot] = useState(validId(params.get("shot")));
  const [version, setVersion] = useState(validId(params.get("version")));
  const [pinned, pin] = useState<string | null>(null);
  const endpoint = "/projects/" + project + "/reviews?";
  function options(focus: string | null, take: string | null) {
    const args = new URLSearchParams({
      size: String(pageSize),
      page: String(page),
      q: term,
      state: filter,
      board: episode,
    });
    // Preserve substring search on localized review labels across all pages.
    if (term) {
      const labels = [...categories, "紧急", "普通", "待接手"].filter((key) =>
        tr(key).toLowerCase().includes(term.toLowerCase()),
      );
      if (labels.length) args.set("labels", labels.join(","));
    }
    if (focus) args.set("focus", focus);
    if (take) args.set("version", take);
    const path = endpoint + args;
    return {
      queryKey: ["review", project, path],
      queryFn: () => read<Data>(path),
    };
  }
  const { data, error, isPlaceholderData } = useQuery({
    ...options(shotId, version),
    placeholderData: keepPreviousData,
    refetchInterval: (q) =>
      q.state.data?.shots.some((s) => s.videos.some(pending)) ? 5000 : false,
  });
  useEffect(() => {
    if (term === query.trim()) return;
    const timer = window.setTimeout(() => {
      resetSelection();
      setTerm(query.trim());
    }, 200);
    return () => window.clearTimeout(timer);
  }, [query, term]);
  function resetSelection(to = 0) {
    pin(null);
    setShot(null);
    setVersion(null);
    setPage(to);
    history.replaceState(null, "", reviewUrl(project));
  }
  if (!data)
    return (
      <main className="status">{error?.message || tr("正在打开审片室…")}</main>
    );
  const rows = data.shots.flatMap((s) =>
    (s.videos.length ? s.videos : [undefined]).map((v) => ({ s, v })),
  );
  const byId = new Map(rows.map((row) => [row.v?.id ?? row.s.id, row]));
  const visible = data.entries.flatMap(
    ([sid, vid]) => byId.get(vid ?? sid) ?? [],
  );
  const pageCount = Math.ceil((data.counts[filter] ?? 0) / pageSize);
  const missingVersion =
    new URLSearchParams(location.search).has("compare") &&
    !rows.some((row) => row.s.id === shotId && row.v?.id === version);
  const current = missingVersion
    ? undefined
    : (rows.find(({ v }) => v?.id === pinned) ??
      visible.find(
        ({ s, v }) => s.id === shotId && (!version || version === v?.id),
      ) ??
      // A decision can move the selected take out of this filter while
      // its editor is dirty. The server still includes that focused shot.
      rows.find(({ s, v }) => s.id === shotId && v?.id === version) ??
      (visible[0]?.v
        ? visible[0]
        : (visible.find(({ s }) => s.poster) ?? visible[0])));
  const select = (s: Take, v?: Film, reset = false) => {
    pin(null);
    if (reset) {
      search("");
      setTerm("");
      setPage(0);
      setEpisode((ep) => (ep === s.board ? ep : ""));
      setFilter("all");
    }
    setShot(s.id);
    setVersion(v?.id ?? null);
    const scope =
      reset || filter === "all" ? "" : "&filter=" + encodeURIComponent(filter);
    history.replaceState(null, "", reviewUrl(project, s.id, v?.id) + scope);
  };
  const reload = async (s: Take, id?: string) => {
    // Focus can move out of the page or filter during an approval. Include the
    // precise take in the refresh, keeping a conflict draft mounted throughout.
    const target = options(s.id, id ?? null);
    await client.cancelQueries({ queryKey: target.queryKey, exact: true });
    const result = await client.fetchQuery({
      ...target,
      staleTime: 0,
    });
    const next = result.shots.find((row) => row.id === s.id);
    if (next) {
      const film = next.videos.find((v) => v.id === id);
      select(
        next,
        film,
        film?.id !== current?.v?.id ||
          !result.entries.some(
            ([shot, take]) => shot === s.id && take === (film?.id ?? null),
          ),
      );
    }
    return next;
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
          <a href={homeUrl(project) + "&view=releases"}>{tr("交付中心")}</a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="screening">
        <div className="tabs workTabs">
          {[
            ["all", "全部"],
            ["待审核", "待审核"],
            ["rework", "返工管理"],
            ["blocked", "有阻塞"],
            ["待复审", "待复审"],
            ["已通过", "已通过"],
            ["未回片", "未回片"],
          ].map(([k, name]) => (
            <button
              key={k}
              className={filter === k ? "on" : ""}
              onClick={() => {
                resetSelection();
                setFilter(k);
              }}
            >
              {tr(name)} {data.counts[k] ?? 0}
            </button>
          ))}
        </div>
        <div className="reviewLayout">
          <section className="queue">
            <div className="queueControls" onChangeCapture={() => pin(null)}>
              <select
                aria-label={tr("分集")}
                value={episode}
                onChange={(e) => {
                  resetSelection();
                  setEpisode(e.target.value);
                }}
              >
                <option value="">{tr("全部分集")}</option>
                {data.episodes.map((s) => (
                  <option key={s.board} value={s.board}>
                    {episodeLabel(s.number)} · {s.title}
                  </option>
                ))}
              </select>
              <select
                aria-label={tr("审核状态")}
                value={filter}
                onChange={(e) => {
                  resetSelection();
                  setFilter(e.target.value);
                }}
              >
                <option value="all">{tr("全部状态")}</option>
                <option value="rework">{tr("返工管理")}</option>
                <option value="blocked">{tr("有阻塞")}</option>
                {statuses.map((x) => (
                  <option key={x} value={x}>
                    {tr(x)}
                  </option>
                ))}
              </select>
              <input
                maxLength={200}
                value={query}
                onChange={(e) => search(e.target.value)}
                aria-label={tr("查回片")}
                placeholder={tr("查镜号、资产、意见、负责人或优先级")}
              />
            </div>
            {error && <p role="alert">{error.message}</p>}
            <div className="queueItems" aria-busy={isPlaceholderData}>
              {visible.map(({ s, v }) => {
                const task = v && isTask(v) && assignment(v);
                return (
                  <button
                    key={v?.id || s.id}
                    className={current?.s === s && current.v === v ? "on" : ""}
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
                      {v && isTask(v) ? ownerLabel(v, data.members) + "　" : ""}
                      {v?.name || s.action || tr("待上传视频")}
                    </small>
                  </button>
                );
              })}
            </div>
            {pageCount > 1 && (
              <nav className="reviewPages">
                <button
                  disabled={isPlaceholderData || !data.page}
                  onClick={() => resetSelection(data.page - 1)}
                >
                  {tr("上一页")}
                </button>
                <output>
                  {data.page + 1} / {pageCount}
                </output>
                <button
                  disabled={isPlaceholderData || data.page + 1 >= pageCount}
                  onClick={() => resetSelection(data.page + 1)}
                >
                  {tr("下一页")}
                </button>
              </nav>
            )}
          </section>
          {current ? (
            <Screen
              key={current.v?.id || current.s.id}
              project={project}
              s={current.s}
              film={current.v}
              members={data.members}
              readonly={data.archived}
              pin={() => {
                setShot(current.s.id);
                setVersion(current.v?.id ?? null);
                pin(current.v?.id ?? null);
              }}
              reload={reload}
              switchTo={(v) => select(current.s, v, true)}
            />
          ) : (
            <div className="empty">
              {missingVersion
                ? tr("对比版本不可用，请重新选取。")
                : data.episodes.length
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
  pin,
  members,
  reload,
  switchTo,
}: {
  project: string;
  s: Take;
  film?: Film;
  readonly: boolean;
  members: Person[];
  pin: () => void;
  reload: (s: Take, id?: string) => Promise<Take | undefined>;
  switchTo: (v: Film) => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const conflict = useRef<HTMLDivElement>(null);
  const [marker, mark] = useState<number | null>(null);
  const [offset, setOffset] = useState(0);
  const [drawing, draw] = useState<Drawing | null>(null);
  const [previewId, preview] = useState<number | undefined>(() => {
    const current = new URLSearchParams(location.search);
    if (current.get("version") === v?.id && current.has("ink"))
      return Number(current.get("ink"));
  });
  const annotated = v?.events.find((ev) => ev.id === previewId && ev.drawing);
  const [editing, setEditing] = useState(false);
  const [zoom, magnify] = useState(1);
  const [mode, layout] = useState<"pair" | "wipe">("pair");
  const [cut, move] = useState(50);
  const [checkedRevision, confirmRevision] = useState(s.shot_revision);
  const changed = s.shot_revision !== checkedRevision;
  const request = useRef<{ content: string; id: string } | null>(null);
  // Old versions may predate duration metadata. The API always verifies the source file.
  const [playbackLength, setLength] = useState<number>();
  useEffect(() => {
    const player = video.current;
    if (!player || v?.duration_ms) return;
    const readLength = () =>
      setLength(
        Number.isFinite(player.duration) && player.duration > 0
          ? Math.ceil(player.duration * 1000)
          : undefined,
      );
    readLength();
    player.addEventListener("durationchange", readLength);
    return () => player.removeEventListener("durationchange", readLength);
  }, [v?.duration_ms]);
  const length = v?.duration_ms || playbackLength;
  const invalidTime =
    marker !== null && (!length || marker < 0 || marker >= length);
  const [controls, setControls] = useState(false);
  const [failed, fail] = useState(false);
  const { run, busy, error } = useSave();
  const route = "/episodes/" + s.board + "/shots/" + s.id + "/versions";
  const revision =
    "?revision=" + s.revision + "&shot_revision=" + checkedRevision;
  const task = v && isTask(v);
  const assigned = v && assignment(v);
  const old = s.videos.find((f) => f.id === v?.replaces);
  const replacement = s.videos.find((f) => f.replaces === v?.id);
  const [pair, setPair] = useState(() => readPair(s, v));
  const second = s.videos.find((x) => x.id === pair?.id && x !== v);
  const wipe = !!second && mode === "wipe";
  const transport = wipe || zoom > 1 || editing || !!drawing || !!annotated;
  const alternative = old ?? s.videos.find((x) => x !== v);
  const [reel, showReel] = useState(false);
  useEffect(() => {
    const player = video.current;
    const url = new URLSearchParams(location.search);
    if (
      !player ||
      !v ||
      url.has("compare") ||
      url.get("shot") !== s.id ||
      url.get("version") !== v.id ||
      !url.has("atMs")
    )
      return;
    const ms = Number(url.get("atMs"));
    if (!Number.isSafeInteger(ms) || ms < 0) return;
    const seek = () => {
      if (Number.isFinite(player.duration)) {
        player.pause();
        player.currentTime = Math.min(ms / 1000, player.duration);
        player.removeEventListener("durationchange", seek);
      }
    };
    player.addEventListener("durationchange", seek);
    seek();
    return () => player.removeEventListener("durationchange", seek);
  }, [s.id, v?.id]);
  function compare(id?: string) {
    if (!id) layout("pair");
    move(50);
    setPair(id ? { id, delay: 0, at: null } : null);
    if (new URLSearchParams(location.search).has("compare"))
      history.replaceState(null, "", reviewUrl(project, s.id, v?.id));
  }
  const { user, make, check, manage } = useAccess(project);
  const reviewer = user.name + " · " + user.username;
  const canReturn = make && (!task || manage || v?.owner_id === user.id);
  const canStart = make && (canReturn || !v?.owner_id);
  const [brief, showBrief] = useState(false);
  const canApprove = check && !v?.self_review_blocked;
  function save(action: () => Promise<void>) {
    pin();
    void run(async () => {
      try {
        await action();
      } catch (e) {
        if (e instanceof Error && "status" in e && e.status === 409) {
          const latest = await reload(s, v?.id);
          if (latest && latest.shot_revision !== checkedRevision) return;
        }
        throw e;
      }
    });
  }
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
  useEffect(() => {
    if (changed && !busy)
      conflict.current?.scrollIntoView({ block: "nearest" });
  }, [changed, busy]);
  function jump(ms: number, event?: EventEntry) {
    const el = video.current;
    if (el) {
      el.pause();
      el.currentTime = offset + ms / 1000;
      pin();
      preview(event?.drawing ? event.id : undefined);
      if (event?.drawing) {
        el.scrollIntoView({ block: "center" });
      }
      if (!drawing) mark(ms);
    }
  }
  return (
    <section className="screen">
      <div className="row">
        <h2>
          {s.code}　{s.title}
        </h2>
        <nav className="reviewMode">
          <a href={boardUrl(s.board) + "#" + s.code}>{tr("查看分镜 ↗")}</a>
          {v && alternative && (
            <button
              aria-pressed={!!second}
              onClick={() => compare(second ? undefined : alternative.id)}
            >
              <Icon name="versions" />
              {tr(second ? "关闭对比" : old ? "与旧版对比" : "版本对比")}
            </button>
          )}
          <button
            onClick={() => {
              video.current?.pause();
              pin();
              showReel(true);
            }}
          >
            <Icon name="review" />
            {tr("按场连看")}
          </button>
        </nav>
        {reel && (
          <SceneReel
            initial={s}
            project={project}
            canNote={!readonly && (make || check)}
            close={() => showReel(false)}
            refresh={() => reload(s, v?.id)}
          />
        )}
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
      {pair && !second && (
        <p role="alert">{tr("对比版本不可用，请重新选取。")}</p>
      )}
      {v && (
        <div className="monitorSettings">
          {second && (
            <div
              className="layoutToggle"
              role="group"
              aria-label={tr("对比方式")}
            >
              <button aria-pressed={!wipe} onClick={() => layout("pair")}>
                {tr("并排")}
              </button>
              <button aria-pressed={wipe} onClick={() => layout("wipe")}>
                {tr("划像")}
              </button>
            </div>
          )}
          <label>
            {tr("缩放")}
            <select
              value={zoom}
              onChange={(e) => magnify(Number(e.target.value))}
            >
              {[1, 1.5, 2, 3].map((n) => (
                <option key={n} value={n}>
                  {n * 100}%
                </option>
              ))}
            </select>
          </label>
          {wipe && (
            <small>
              <b>A · V{v.number}</b> {cut}%　/　<b>B · V{second.number}</b>{" "}
              {100 - cut}%
            </small>
          )}
          {!readonly && (make || check) && (
            <MarkerExport versionId={v.id} code={s.code} number={v.number} />
          )}
        </div>
      )}
      <div
        className={"monitors" + (second ? " twin" : "") + (wipe ? " wipe" : "")}
        style={{ "--zoom": zoom, "--cut": cut + "%" } as CSSProperties}
      >
        {v ? (
          <figure className="monitorA">
            <VideoPlayer
              item={v}
              player={video}
              onFailure={fail}
              onOffset={setOffset}
              framed
              transport={transport}
              precise={
                editing ||
                !!drawing ||
                !!annotated ||
                !!second ||
                new URLSearchParams(location.search).has("atMs")
              }
            />
            <Ink
              player={video}
              offset={offset}
              durationMs={v.duration_ms}
              side={second ? "A" : undefined}
              value={drawing}
              valueTimeMs={marker}
              preview={annotated?.drawing}
              previewTimeMs={annotated?.time_ms}
              onStart={() => {
                pin();
                setEditing(true);
                preview(undefined);
              }}
              onEditingChange={setEditing}
              disabled={busy || failed || !length}
              onChange={
                !readonly && (make || check)
                  ? (ink, ms) => {
                      draw(ink);
                      mark(ink ? ms : null);
                      preview(undefined);
                    }
                  : undefined
              }
            />
            {transport && <Transport player={video} />}
            {annotated && (
              <button
                className="plain inkClose"
                onClick={() => preview(undefined)}
              >
                {tr("收起画批")} · {time(annotated.time_ms!)} ×
              </button>
            )}
            <figcaption>
              {second && <b className="monitorId">A · V{v.number} </b>}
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
        {v && second && pair && (
          <Comparison
            key={second.id}
            pair={pair}
            primary={video}
            a={v}
            b={second}
            project={project}
            shot={s}
            wipe={wipe}
            cut={cut}
            move={move}
            choose={compare}
          />
        )}
      </div>
      {!!s.resources.length && <LinkedAssets project={project} shot={s} />}
      {s.check && (
        <p className="notice">
          {shotFieldLabel("核对")}　{s.check}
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
              <button onClick={() => switchTo(old)}>{tr("查看原意见")}</button>
            </nav>
          </div>
          <p>{old.events.find((e) => e.action === "退回返工")?.message}</p>
        </div>
      )}
      {v && (
        <div className="versionSource">
          <button
            type="button"
            className="plain"
            onClick={() => showBrief(true)}
          >
            {tr("交付依据")} ↗
          </button>
          {!v.has_origin && <small>{tr("来源未记录")}</small>}
          {v.input_check && (
            <span className="warn">
              {tr("旧输入待核对，批准前请说明核对结果。")}
            </span>
          )}
          {brief && (
            <Brief
              project={project}
              shot={s.id}
              version={v.id}
              close={() => showBrief(false)}
            />
          )}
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
          onChange={pin}
          onSubmit={(e) => {
            e.preventDefault();
            if (changed) return;
            const body = new FormData(e.currentTarget);
            save(async () => {
              const next = await write(
                route +
                  revision +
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
          <button className="primary" disabled={busy || changed}>
            {task ? tr("重交复审") : tr("提交审核")}
          </button>
        </form>
      )}
      {error && <p role="alert">{error}</p>}
      {!busy && changed && !readonly && (make || check) && (
        <div className="reviewConflict row" role="alert" ref={conflict}>
          <div>
            <b>{tr("镜头已更新，请重新核对")}</b>
            {s.last_change && (
              <p>
                {s.last_change.by} · {tr(s.last_change.action)} ·{" "}
                {new Date(s.last_change.created).toLocaleString(locale())}
              </p>
            )}
            {v && (
              <p>
                V{v.number} · {tr(statusLabel(v))}
                {v.active && " " + tr("· 采用")}
                {task && " · " + ownerLabel(v, members)}
              </p>
            )}
            <small>
              {tr("已保留本页意见草稿。核对当前版本与分工后，再决定是否提交。")}
            </small>
          </div>
          <button
            type="button"
            onClick={() => confirmRevision(s.shot_revision)}
          >
            {tr("已核对，继续")}
          </button>
        </div>
      )}
      {v && (
        <>
          {task && (
            <p className="notice">
              {tr(v.review ?? "")}　{tr(assigned?.priority || "")} ·{" "}
              {ownerLabel(v, members)}　
              {v.events.find((e) => e.action === "退回返工")?.message}
            </p>
          )}
          <ReviewIssues
            project={project}
            shot={s}
            film={v}
            readonly={readonly}
            disabled={busy || changed}
            jump={jump}
            pin={pin}
            updated={async (rev) => {
              const next = await reload(s, v.id);
              if (next && rev === next.shot_revision) confirmRevision(rev);
            }}
          />
          {!readonly && (make || check) && (
            <form
              className="decision"
              onChange={pin}
              onSubmit={(e) => {
                e.preventDefault();
                const button = (e.nativeEvent as SubmitEvent)
                  .submitter as HTMLButtonElement;
                const action = button?.value || "意见";
                const comment = action === "意见";
                if (invalidTime || (changed && !comment) || busy) return;
                const form = e.currentTarget;
                const fields = new FormData(form);
                const body = {
                  message: fields.get("message"),
                  category: fields.get("category"),
                  action,
                  time_ms: marker,
                  drawing,
                  blocking: comment && fields.has("blocking"),
                };
                save(async () => {
                  // A connection can fail after the note is committed. Retry
                  // the same content with the same ID until a receipt arrives.
                  if (comment) {
                    const content = JSON.stringify(body);
                    if (content !== request.current?.content)
                      request.current = { content, id: requestId() };
                  }
                  const result = await write(
                    route + "/" + v.id + "/reviews" + revision,
                    comment
                      ? { ...body, request_id: request.current!.id }
                      : {
                          ...body,
                          owner_id: fields.get("owner_id") || null,
                          priority: fields.get("priority") || "普通",
                        },
                    "POST",
                  );
                  request.current = null;
                  form.reset();
                  draw(null);
                  preview(undefined);
                  mark(null);
                  const next = await reload(s, v.id);
                  if (
                    (!comment || body.blocking) &&
                    next &&
                    result.shot_revision === next.shot_revision
                  )
                    confirmRevision(result.shot_revision);
                });
              }}
            >
              <div className="row">
                <h3>{tr("审核意见")}</h3>
                <nav>
                  {marker !== null && (
                    <button
                      type="button"
                      onClick={() => {
                        draw(null);
                        mark(null);
                        preview(undefined);
                      }}
                      disabled={busy}
                    >
                      {drawing && tr("含画批") + " · "}
                      {time(marker)} ×
                    </button>
                  )}
                  <button
                    type="button"
                    className="plain"
                    disabled={busy || failed || !length || !!drawing}
                    onClick={() => {
                      pin();
                      video.current?.pause();
                      preview(undefined);
                      mark(
                        Math.max(
                          0,
                          Math.round(
                            ((video.current?.currentTime || 0) - offset) * 1000,
                          ),
                        ),
                      );
                    }}
                  >
                    {tr("标记当前时间")}
                  </button>
                </nav>
              </div>
              {!length && (
                <small>{tr("原片时长待确认，暂时只能添加全片意见。")}</small>
              )}
              {invalidTime && (
                <p role="alert">
                  {tr("标记超出片长，请重新定位或清除时间标记。")}
                </p>
              )}
              <textarea
                disabled={busy}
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
                    disabled={busy}
                    defaultValue={task ? assigned?.category : "综合"}
                  >
                    {categories.map((x) => (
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
                        key={checkedRevision}
                        name="owner_id"
                        disabled={busy || changed}
                        defaultValue={task ? v.owner_id || "" : ""}
                      >
                        <option value="">{tr("交制片接手")}</option>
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
                        key={checkedRevision}
                        name="priority"
                        disabled={busy || changed}
                        defaultValue={task ? assigned?.priority : "普通"}
                      >
                        <option value="普通">{tr("普通")}</option>
                        <option value="紧急">{tr("紧急")}</option>
                      </select>
                    </label>
                  </>
                )}
              </div>
              {check && !replacement && (
                <label className="issueToggle">
                  <input
                    type="checkbox"
                    name="blocking"
                    disabled={busy || changed}
                  />
                  {tr("将意见列为阻塞问题")}
                </label>
              )}
              {check && v.self_review_blocked && !replacement && (
                <p className="notice">
                  {tr("这是你交付的版本，请由另一位审核人通过或撤回返工。")}
                </p>
              )}
              <fieldset disabled={busy || invalidTime}>
                <button value="意见">{tr("添加意见")}</button>
                {!replacement &&
                  (task ? (
                    <>
                      {canApprove && (
                        <button value="撤回返工" disabled={changed}>
                          {tr("撤回返工")}
                        </button>
                      )}
                      {(v.review === "待返工" || !v.owner_id) && canStart && (
                        <button
                          value="开始返工"
                          className="primary"
                          disabled={changed}
                        >
                          {v.owner_id ? tr("开始返工") : tr("领取并开始返工")}
                        </button>
                      )}
                      {check && (
                        <button value="更新返工" disabled={changed}>
                          {tr("更新返工")}
                        </button>
                      )}
                    </>
                  ) : (
                    check && (
                      <>
                        <button
                          className="reject"
                          value="退回返工"
                          disabled={changed}
                        >
                          {tr("退回返工")}
                        </button>
                        {canApprove && v.input_check && (
                          <button value="核对输入" disabled={changed}>
                            {tr("核对输入")}
                          </button>
                        )}
                        {canApprove &&
                          !v.input_check &&
                          v.review !== "已通过" && (
                            <button
                              value="通过"
                              disabled={changed || s.issues.some((i) => i.open)}
                            >
                              {tr("通过")}
                            </button>
                          )}
                        {canApprove && !v.input_check && make && !v.active && (
                          <button
                            className="primary"
                            value="通过并采用"
                            disabled={changed || s.issues.some((i) => i.open)}
                          >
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
                    <button onClick={() => jump(ev.time_ms!, ev)}>
                      {ev.drawing ? tr("查看画批") + " · " : "▶ "}
                      {time(ev.time_ms)}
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
