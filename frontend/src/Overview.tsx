import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { boardUrl, homeUrl, read, reviewUrl } from "./api";
import { UserMenu, useAccess } from "./Identity";
import { episodeLabel, isEnglish, quantity, tr } from "./i18n";
import { Icon } from "./Navigation";
import { ProjectHeading } from "./ProjectHeading";
import type { EpisodeInfo, OverviewData, OverviewShot } from "./projectIndex";
import "./overview.css";

const pageSize = 24;
const label = (zh: string, en: string) => (isEnglish() ? en : zh);
const sceneId = (s: OverviewShot) =>
  encodeURIComponent(s.board) + ":" + s.scene;
const hasPair = (s: OverviewShot) => !!s.start && !!s.end;

const statuses = [
  ["pair", "首尾帧齐全", "Both frames", hasPair],
  ["incomplete", "缺首帧或尾帧", "Missing either frame", (s) => !hasPair(s)],
  ["start", "缺首帧", "Missing first frame", (s) => !s.start],
  ["end", "缺尾帧", "Missing last frame", (s) => !s.end],
  ["video", "有视频回片", "With video", (s) => s.videos > 0],
  ["missingVideo", "无视频回片", "No video", (s) => !s.videos],
  [
    "pending",
    "最新回片待审",
    "Latest video needs review",
    (s) => s.review === "待审核" || s.review === "待复审",
  ],
  [
    "rework",
    "最新回片需返工",
    "Latest video needs rework",
    (s) => s.review === "待返工" || s.review === "返工中",
  ],
  ["selected", "已采用视频", "Video selected", (s) => s.adopted],
  [
    "unselected",
    "有回片未采用",
    "Video without selection",
    (s) => !!s.videos && !s.adopted,
  ],
  ["audio", "有音频", "With audio", (s) => s.audios > 0],
  ["missingAudio", "缺音频", "No audio", (s) => !s.audios],
  ["extras", "有制作附件", "With attachments", (s) => s.extras > 0],
] satisfies [string, string, string, (s: OverviewShot) => boolean][];

function Totals({ data, scenes }: { data: OverviewData; scenes: number }) {
  const { episodes, shots } = data;
  const metrics = [
    [label("首尾帧齐全", "Both frames"), shots.filter(hasPair).length],
    [label("有视频回片", "With video"), shots.filter((s) => s.videos).length],
    [tr("已采用视频"), shots.filter((s) => s.adopted).length],
    [label("有音频", "With audio"), shots.filter((s) => s.audios).length],
  ] as const;
  return (
    <section
      className="ovTotals"
      aria-label={label("全项目统计", "Project totals")}
    >
      <div>
        <small>
          {label("全项目", "Project")} · {quantity(episodes.length, "集")} ·{" "}
          {quantity(scenes, "场")}
        </small>
        <strong>{quantity(shots.length, "镜")}</strong>
      </div>
      {metrics.map(([text, n]) => (
        <div key={text}>
          <span>
            {text}
            <b>{n}</b>
          </span>
          <div className="ovTrack">
            <i
              style={{
                width: (shots.length ? (n / shots.length) * 100 : 0) + "%",
              }}
            />
          </div>
        </div>
      ))}
    </section>
  );
}

function Still({ src, alt }: { src: string | null; alt: string }) {
  const [broken, setBroken] = useState("");
  const visible = !!src && src !== broken;
  return (
    <span className="ovStill">
      {visible ? (
        <img
          alt={alt}
          src={src}
          loading="lazy"
          onError={() => setBroken(src)}
        />
      ) : (
        <span>{src ? label("预览不可用", "No preview") : alt}</span>
      )}
      {visible && <small>{alt}</small>}
    </span>
  );
}

function Preview({ shot: s }: { shot: OverviewShot }) {
  const hasFrame = s.start || s.end;
  return (
    <div className="ovPreview">
      {hasFrame ? (
        <>
          <Still
            src={s.start}
            alt={s.start ? tr("首帧") : label("缺首帧", "No first frame")}
          />
          <Still
            src={s.end}
            alt={s.end ? tr("尾帧") : label("缺尾帧", "No last frame")}
          />
        </>
      ) : s.poster ? (
        <Still src={s.poster} alt={label("视频封面", "Poster")} />
      ) : (
        <span className="ovPending">
          <Icon name="shot" />
          {s.videos ? label("暂无封面", "No poster") : tr("待出图")}
        </span>
      )}
      <span className="ovDuration">
        {+(s.frames / 24).toFixed(2)}
        {label(" 秒", "s")}
      </span>
    </div>
  );
}

function ShotCard({
  shot: s,
  episode,
  project,
}: {
  shot: OverviewShot;
  episode: EpisodeInfo;
  project: string;
}) {
  const episodeName = episodeLabel(episode.number);
  const scene = [s.scene, s.sceneTitle].filter(Boolean).join(" ");
  const name = episodeName + " · " + s.code;
  const url = boardUrl(s.board) + "#" + encodeURIComponent(s.code);
  const take = s.review ? tr(s.review) : "";
  return (
    <article className="ovShot">
      <a
        className="ovOpen"
        aria-label={tr("进入分镜") + " · " + name}
        href={url}
      >
        <Preview shot={s} />
        <div className="ovDetails">
          <div className="ovHeading">
            <h3>{s.code}</h3>
            <span title={episodeName + " · " + episode.title + " · " + scene}>
              {episodeName} · {scene}
            </span>
            <span aria-hidden="true">↗</span>
          </div>
          <p title={s.action || s.dialogue}>
            {s.action || s.dialogue || label("暂无动作描述", "No action notes")}
          </p>
        </div>
      </a>
      <div className="ovMedia">
        <span>
          {tr("视频")} {s.videos}
        </span>
        <span>
          {tr("音频")} {s.audios}
        </span>
        {s.extras > 0 && (
          <span>
            {label("附件", "Files")} {s.extras}
          </span>
        )}
        {s.adopted && <span className="ovSelected">✓ {tr("已采用")}</span>}
      </div>
      <div className="ovLinks">
        <a
          href={homeUrl(project) + "&view=materials&shot=" + s.id}
          aria-label={label("查看素材", "View media") + " · " + name}
        >
          <Icon name="versions" />
          {label("查看素材", "View media")}
        </a>
        <a
          href={reviewUrl(project, s.id)}
          className={take && s.review !== "已通过" ? "ovAttention" : ""}
          aria-label={[tr("回片审核"), name, take].filter(Boolean).join(" · ")}
          title={
            take
              ? label("最新回片", "Latest video") + " · " + take
              : tr("回片审核")
          }
        >
          <Icon name="review" />
          {take || tr("回片审核")}
        </a>
      </div>
    </article>
  );
}

function Pages({
  page,
  count,
  turn,
}: {
  page: number;
  count: number;
  turn: (page: number) => void;
}) {
  if (count <= 1) return null;
  return (
    <nav className="ovPages" aria-label={label("分镜翻页", "Shot pages")}>
      <button
        aria-label={tr("上一页")}
        disabled={!page}
        onClick={() => turn(page - 1)}
      >
        <Icon name="back" />
      </button>
      <select
        value={page}
        aria-label={label("跳至页码", "Go to page")}
        onChange={(e) => turn(Number(e.target.value))}
      >
        {Array.from({ length: count }, (_, i) => (
          <option key={i} value={i}>
            {i + 1} / {count}
          </option>
        ))}
      </select>
      <button
        aria-label={tr("下一页")}
        disabled={page + 1 >= count}
        onClick={() => turn(page + 1)}
      >
        <Icon name="back" />
      </button>
    </nav>
  );
}

type Criteria = {
  episode: string;
  scene: string;
  status: string;
  search: string;
};
const all: Criteria = { episode: "", scene: "", status: "", search: "" };

export function Overview({ project }: { project: string }) {
  const { user } = useAccess(project);
  const base = homeUrl(project);
  const { data, error, refetch, isFetching } = useQuery({
    queryKey: ["shotOverview", project],
    queryFn: () =>
      read<OverviewData>(
        "/projects/" + encodeURIComponent(project) + "/overview",
      ),
    retry: 1,
  });
  const [saved] = useState(() => {
    const entry = history.state?.overview;
    return entry?.account === user.id && entry?.project === project
      ? (entry as {
          criteria: Criteria;
          page: number;
          list: boolean;
          top: number;
        })
      : undefined;
  });
  const [criteria, change] = useState<Criteria>(
    () =>
      saved?.criteria || {
        ...all,
        episode: new URLSearchParams(location.search).get("episode") || "",
      },
  );
  const [list, setList] = useState(saved?.list || false);
  const [index, setPage] = useState(saved?.page || 0);
  const top = useRef<HTMLDivElement>(null);
  const title = tr("分镜总览");
  const loaded = !!data;
  useLayoutEffect(() => {
    if (loaded && saved?.top) window.scrollTo(0, saved.top);
  }, [loaded, saved]);
  useEffect(() => {
    // Search terms can include dialogue. Preserve them only on this history entry.
    const save = () =>
      history.replaceState(
        {
          overview: {
            account: user.id,
            project,
            criteria,
            list,
            page: index,
            top: scrollY,
          },
        },
        "",
      );
    window.addEventListener("pagehide", save);
    return () => window.removeEventListener("pagehide", save);
  }, [criteria, list, index, project, user.id]);
  useEffect(() => {
    if (data) document.title = data.title + " · " + title;
  }, [data, title]);
  if (error || !data)
    return (
      <main className="status">
        {error ? (
          <>
            <p role="alert">{error.message}</p>
            <button disabled={isFetching} onClick={() => void refetch()}>
              {tr("重新加载")}
            </button>
            　<a href={base}>{tr("返回项目空间")}</a>
          </>
        ) : (
          tr("载入中…")
        )}
      </main>
    );

  const { shots, episodes } = data;
  const episodeMap = new Map(episodes.map((e) => [e.id, e]));
  const scenes = new Map<string, OverviewShot>();
  for (const s of shots) scenes.set(sceneId(s), s);
  const { episode, scene, status, search } = criteria;
  const check = statuses.find(([key]) => key === status)?.[3];
  const term = search.trim().toLowerCase();
  const results = shots.filter(
    (s) =>
      (!episode || episode === s.board) &&
      (!scene || scene === sceneId(s)) &&
      (!check || check(s)) &&
      (!term ||
        [
          s.code,
          s.scene,
          s.sceneTitle,
          s.action,
          s.dialogue,
          s.role,
          episodeMap.get(s.board)?.title,
        ]
          .join(" ")
          .toLowerCase()
          .includes(term)),
  );
  const pages = Math.ceil(results.length / pageSize);
  const page = Math.min(index, Math.max(0, pages - 1));
  const first = page * pageSize;
  const visible = results.slice(first, first + pageSize);
  const filtered = !!(episode || scene || status || search);
  function refine(next: Partial<Criteria>) {
    if (next.episode !== undefined) {
      const url = new URL(location.href);
      if (next.episode) url.searchParams.set("episode", next.episode);
      else url.searchParams.delete("episode");
      history.replaceState(null, "", url);
    }
    change({ ...criteria, ...next });
    setPage(0);
  }
  function turn(next: number) {
    setPage(next);
    if (top.current && top.current.getBoundingClientRect().top < 0)
      top.current.scrollIntoView({ block: "start" });
  }
  const empty = shots.length === 0;
  const placeholder = label(
    "搜索镜号、场次、角色、动作或台词摘要",
    "Search shots, scenes, roles & excerpts",
  );
  return (
    <>
      <header className="deskHeader ovHeader">
        <ProjectHeading
          project={project}
          data={data}
          view="overview"
          title={title}
        />
        <nav>
          <a href={base}>{tr("← 项目空间")}</a>
          <a href={base + "&view=materials"}>{tr("素材中心")}</a>
          <a href={reviewUrl(project)}>{tr("回片审核")}</a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="ovPage">
        <Totals data={data} scenes={scenes.size} />
        {!empty && (
          <>
            <div className="ovFilters">
              <input
                type="search"
                aria-label={label("搜索分镜", "Search shots")}
                placeholder={placeholder}
                value={search}
                onChange={(e) => refine({ search: e.target.value })}
              />
              <select
                aria-label={tr("筛选分集")}
                value={episode}
                onChange={(e) => refine({ episode: e.target.value, scene: "" })}
              >
                <option value="">{tr("全部分集")}</option>
                {episode && !episodeMap.has(episode) && (
                  <option value={episode}>
                    {label("该分集已不可用", "Episode unavailable")}
                  </option>
                )}
                {episodes.map((e) => (
                  <option key={e.id} value={e.id}>
                    {episodeLabel(e.number)} · {e.title}
                  </option>
                ))}
              </select>
              <select
                aria-label={tr("筛选场次")}
                value={scene}
                onChange={(e) => refine({ scene: e.target.value })}
              >
                <option value="">{tr("全部场次")}</option>
                {scene && !scenes.has(scene) && (
                  <option value={scene}>
                    {label("该场次已不可用", "Scene unavailable")}
                  </option>
                )}
                {[...scenes].map(
                  ([id, s]) =>
                    (!episode || episode === s.board) && (
                      <option key={id} value={id}>
                        {!episode &&
                          episodeLabel(episodeMap.get(s.board)!.number) + " · "}
                        {s.scene} {s.sceneTitle}
                      </option>
                    ),
                )}
              </select>
              <select
                aria-label={label("素材状态", "Media status")}
                value={status}
                onChange={(e) => refine({ status: e.target.value })}
              >
                <option value="">{tr("全部状态")}</option>
                {statuses.map(([key, zh, en]) => (
                  <option key={key} value={key}>
                    {label(zh, en)}
                  </option>
                ))}
              </select>
              <button disabled={!filtered} onClick={() => refine(all)}>
                {tr("重置筛选")}
              </button>
            </div>
            <div className="ovTools" ref={top}>
              <div role="status">
                <strong>
                  {filtered ? label("筛选结果", "Matches") : tr("全部镜头")}
                </strong>
                {visible.length > 0 &&
                  first + 1 + "–" + (first + visible.length) + " / "}
                {quantity(results.length, "镜")}
              </div>
              <button
                className="ovRefresh"
                title={tr("刷新")}
                aria-label={tr("刷新")}
                disabled={isFetching}
                onClick={() => void refetch()}
              >
                <svg
                  width="17"
                  height="17"
                  viewBox="0 0 20 20"
                  aria-hidden="true"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.7"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M17 4v5h-5m5 0a7 7 0 1 0-1 4.8" />
                </svg>
              </button>
              <div className="ovModes">
                {[false, true].map((rows) => {
                  const name = rows
                    ? label("列表视图", "List view")
                    : label("网格视图", "Grid view");
                  return (
                    <button
                      key={String(rows)}
                      title={name}
                      aria-label={name}
                      aria-pressed={list === rows}
                      onClick={() => setList(rows)}
                    >
                      <svg
                        viewBox="0 0 20 20"
                        width="17"
                        height="17"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.6"
                        aria-hidden="true"
                      >
                        <path
                          d={
                            rows
                              ? "M2 4H5M7 4H18M2 10H5M7 10H18M2 16H5M7 16H18"
                              : "M2 2h6v6H2zM12 2h6v6h-6zM2 12h6v6H2zM12 12h6v6h-6z"
                          }
                        />
                      </svg>
                    </button>
                  );
                })}
              </div>
              <Pages page={page} count={pages} turn={turn} />
            </div>
          </>
        )}
        {visible.length ? (
          <>
            <div className={list ? "ovList" : "ovGrid"}>
              {visible.map((s) => (
                <ShotCard
                  key={s.id}
                  shot={s}
                  episode={episodeMap.get(s.board)!}
                  project={project}
                />
              ))}
            </div>
            <Pages page={page} count={pages} turn={turn} />
          </>
        ) : (
          <section className="ovEmpty">
            <Icon name="shot" />
            <h2>
              {empty
                ? label("项目暂无分镜", "No shots in this project yet")
                : label("没有匹配的分镜", "No matching shots")}
            </h2>
            {empty ? (
              <a href={base}>{tr("← 分集管理")}</a>
            ) : (
              <button onClick={() => refine(all)}>
                {label("查看全部镜头", "Show all shots")}
              </button>
            )}
          </section>
        )}
      </main>
    </>
  );
}
