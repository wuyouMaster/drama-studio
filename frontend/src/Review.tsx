import { tr, episodeLabel, isEnglish, quantity } from "./i18n";
import { useAccess, LanguageButton } from "./Identity";
import { Tools } from "./Editor";
import { Fragment, useEffect, useMemo, useState } from "react";
import { boardUrl, homeUrl, assetUrl, type Board, type Shot } from "./api";
import {
  filters,
  draftFilters,
  hasPair,
  selectShots,
  type Filter,
} from "./filters";
import { ShotView } from "./ShotView";

const originalLayout = new URLSearchParams(location.search).has("original");

function Header({
  board: b,
  shot,
  stop,
}: {
  board: Board;
  shot?: Shot;
  stop: () => void;
}) {
  if (b.project) return <Tools board={b} shot={shot} stop={stop} />;
  return (
    <header>
      <div>
        <h1>
          {b.title} <span>{b.subtitle}</span>
        </h1>
        <div id="count">
          {isEnglish()
            ? `${b.fps} fps  /  ${b.summary.total}  /  Scenes · ${b.scenes.length}  /  Shots · ${b.rows.length}  /  Images · ${b.summary.pics}  /  Test candidates · ${b.summary.trial}`
            : `${b.fps} fps  /  ${b.summary.total}  /  ${b.scenes.length} 场  ·  ${b.rows.length} 镜  ·  ${b.summary.pics} 张原图  ·  ${b.summary.trial} 组试拍候选`}
        </div>
      </div>
      <nav>
        {!originalLayout && <LanguageButton />}
        {!originalLayout && (
          <a href={b.sourceProject ? homeUrl(b.sourceProject) : "/"}>
            {tr("← 项目空间")}
          </a>
        )}
        {b.documents.map((d) => (
          <a key={d.asset} href={assetUrl(d.asset)}>
            {tr(d.label)}
          </a>
        ))}
        {shot?.draft && !originalLayout && (
          <a
            className="primary"
            href={boardUrl(shot.draft) + "#" + shot.draftCode}
          >
            {tr("编辑工作稿 →")}
          </a>
        )}
      </nav>
    </header>
  );
}

export function EmptyEpisode({ board }: { board: Board }) {
  const { make } = useAccess(board.project);
  return (
    <>
      <Header board={board} stop={() => {}} />
      <div className="empty">
        <h2>{tr("本集暂无分镜")}</h2>
        {make && !board.archived && (
          <>
            <p>
              {tr(
                "已有视频或图片，可以直接上传建镜。也可从「新增分镜」开始写画面和台词。",
              )}
            </p>
            <a className="primary" href={boardUrl(board.id) + "&upload=new"}>
              {tr("上传第一个镜头")}
            </a>
          </>
        )}
      </div>
    </>
  );
}

export function Review({ board }: { board: Board }) {
  const { rows, scenes } = board;
  const [selected, setSelected] = useState(
    () =>
      rows.find((x) => x.镜号 === location.hash.slice(1)) ??
      rows.find((x) => x.镜号 === board.defaultShot) ??
      rows[0],
  );
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [playing, setPlaying] = useState(false);
  const [tail, setTail] = useState(false);
  const list = useMemo(
    () => selectShots(rows, filter, query),
    [rows, filter, query],
  );
  const index = list.indexOf(selected);
  const currentScene = scenes.find((s) => s.k === selected.场)!;
  const chapters = useMemo(
    () => scenes.map((s) => rows.find((x) => x.场 === s.k)!),
    [rows, scenes],
  );
  useEffect(() => {
    document.title = board.pageTitle;
  }, [board]);
  useEffect(() => {
    history.replaceState(null, "", "#" + selected.镜号);
  }, [selected]);

  function stop() {
    setPlaying(false);
    setTail(false);
  }
  function go(shot?: Shot) {
    stop();
    if (shot) setSelected(shot);
  }
  function chooseScene(code: string) {
    setFilter("all");
    setQuery("");
    go(rows.find((x) => x.场 === code));
  }
  function changeFilter(next: Filter, search: string) {
    const matches = selectShots(rows, next, search);
    setFilter(next);
    setQuery(search);
    go(matches.includes(selected) ? selected : matches[0]);
  }
  function toggle() {
    if (playing) stop();
    else if (list.length) setPlaying(true);
  }
  useEffect(() => {
    if (!playing) return;
    const ms = selected.净秒 * 1000;
    const middle = window.setTimeout(() => setTail(true), ms / 2);
    const end = window.setTimeout(() => {
      setTail(false);
      if (index + 1 === list.length) setPlaying(false);
      else setSelected(list[index + 1]);
    }, ms);
    return () => {
      clearTimeout(middle);
      clearTimeout(end);
    };
  }, [playing, selected, list, index]);

  useEffect(() => {
    function key(event: KeyboardEvent) {
      if (
        !(event.target instanceof HTMLElement) ||
        document.querySelector("dialog[open], .flyoutPanel") ||
        event.target.closest(".studioBar") ||
        event.target.matches("input,select,textarea,video,audio") ||
        !list.length
      )
        return;
      if (event.key === "ArrowRight") go(list[index + 1]);
      if (event.key === "ArrowLeft") go(list[index - 1]);
      if (event.code === "Space" && event.target.tagName !== "SUMMARY") {
        event.preventDefault();
        if (!event.repeat) toggle();
      }
    }
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  });

  const s = currentScene;
  return (
    <>
      <Header
        board={board}
        stop={stop}
        shot={list.length ? selected : undefined}
      />
      <div className="wrap">
        <aside id="side">
          {scenes.map((scene, i) => (
            <Fragment key={scene.k}>
              {chapters[i].章 !== chapters[i - 1]?.章 && (
                <h3>
                  {isEnglish()
                    ? (board.project
                        ? episodeLabel(chapters[i].章)
                        : "Chapter " + chapters[i].章) +
                      "  " +
                      chapters[i].章名
                    : `第${chapters[i].章}${board.project ? "集" : "章"}  ${chapters[i].章名}`}
                </h3>
              )}
              <button
                id={"s" + scene.k}
                className={s === scene ? "on" : ""}
                onClick={() => chooseScene(scene.k)}
              >
                <span>{scene.k}</span>
                {scene.title}
                <em>{`${scene.ids.length}/${scene.count}`}</em>
              </button>
            </Fragment>
          ))}
        </aside>
        <main>
          <div id="top" className="row">
            <h2 id="title">{`${s.k}  ${s.title}`}</h2>
            <span className="meta" id="time">
              {`${s.first} — ${s.last}  ·  ${s.secs} ${tr("秒")}`}
            </span>
          </div>
          <p className="brief" id="brief">
            {s.aim}
          </p>
          <div
            className="controls"
            data-original={(!board.project && originalLayout) || undefined}
          >
            <select
              id="scene"
              aria-label={tr("场次")}
              value={s.k}
              onChange={(e) => chooseScene(e.target.value)}
            >
              {scenes.map((scene) => (
                <option key={scene.k} value={scene.k}>
                  {scene.k} {scene.title}
                </option>
              ))}
            </select>
            <select
              id="filter"
              aria-label={tr("筛选")}
              value={filter}
              onChange={(e) => changeFilter(e.target.value as Filter, query)}
            >
              {Object.entries(board.project ? draftFilters : filters).map(
                ([id, label]) => (
                  <option key={id} value={id}>
                    {tr(label)}
                  </option>
                ),
              )}
            </select>
            <input
              id="search"
              placeholder={
                board.project
                  ? tr("查镜号、台词或素材")
                  : tr("查镜号、人物或台词")
              }
              aria-label={tr("搜索")}
              value={query}
              onChange={(e) => changeFilter(filter, e.target.value)}
            />
            <button
              id="prev"
              disabled={index <= 0}
              onClick={() => go(list[index - 1])}
            >
              {tr("← 上镜")}
            </button>
            <button
              id="next"
              disabled={index < 0 || index >= list.length - 1}
              onClick={() => go(list[index + 1])}
            >
              {tr("下镜 →")}
            </button>
            <button id="play" disabled={!list.length} onClick={toggle}>
              {playing ? tr("暂停") : tr("连看")}
            </button>
            <span className="sub" id="pos">
              {list.length ? index + 1 + " / " + list.length : tr("0 镜")}
            </span>
          </div>
          {board.project && (
            <div className="shotScope">
              <span>
                {tr("本场")} · {s.k}　
                {quantity(list.filter((x) => x.场 === s.k).length, "镜")}
              </span>
              <a
                href={
                  homeUrl(board.project) +
                  "&view=overview&episode=" +
                  encodeURIComponent(board.id)
                }
              >
                {tr("查看整集")} ↗
              </a>
              {list.length > 0 && (
                <a
                  href={
                    homeUrl(board.project) +
                    "&view=materials&shot=" +
                    selected.id
                  }
                >
                  {tr("本镜素材")} ↗
                </a>
              )}
            </div>
          )}
          <div id="chips">
            {list
              .filter((x) => x.场 === s.k)
              .map((x) => (
                <button
                  key={x.id}
                  title={tr(x.首尾图) + " · " + x.首帧}
                  className={
                    (x.工作流 ? "yes" : hasPair(x) ? "warn" : "") +
                    (selected === x ? " on" : "")
                  }
                  onClick={() => go(x)}
                >
                  {x.镜号}
                </button>
              ))}
          </div>
          <div id="view">
            {list.length ? (
              <ShotView
                key={selected.id}
                shot={selected}
                project={board.project}
                scene={s}
                light={playing ? (tail ? "E" : "S") : null}
              />
            ) : (
              <p>
                {tr("没有符合条件的镜头。换个关键词，或用场次菜单重新选择。")}
              </p>
            )}
          </div>
          <p className="foot">
            {isEnglish()
              ? `Use ← and → to switch shots and Space to play. The first and last frames light up in sequence without interpolation. Timing uses ${board.fps} fps${board.project ? ", starting at the beginning of this episode" : ", without dubbing"}. Select an image to open the full-size file.`
              : `用 ← → 切镜，空格连看。按净秒依次标亮首图和尾图，不插帧。所有时码为 ${board.fps} 帧试排${board.project ? tr("，从本集起点计时") : tr("，未配音")}。点图打开原尺寸文件。`}
          </p>
        </main>
      </div>
    </>
  );
}
