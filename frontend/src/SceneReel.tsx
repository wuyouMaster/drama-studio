import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { requestId, write, assetUrl, read } from "./api";
import { tr, episodeLabel, quantity } from "./i18n";
import { Modal, useSave } from "./ui";
import { VideoPlayer } from "./VideoPlayer";
import type { Take, Film } from "./Screening";

type Clip = { shot: Take; film?: Film; start: number; length: number };
type Note = { id: number; ms: number; message: string };
type Draft = {
  shot: Take;
  film: Film;
  ms: number;
  message: string;
  id: string;
};
type Scene = Pick<Take, "board" | "scene" | "number"> & { count: number };
const group = (s: Pick<Take, "board" | "scene">) =>
  JSON.stringify([s.board, s.scene]);
function clock(ms: number) {
  const whole = Math.floor(ms / 1000);
  return (
    String(Math.floor(whole / 60)).padStart(2, "0") +
    ":" +
    String(whole % 60).padStart(2, "0") +
    "." +
    String(Math.floor(ms % 1000)).padStart(3, "0")
  );
}

type Props = {
  canNote: boolean;
  close: () => void;
  refresh: () => Promise<unknown>;
};
export function SceneReel({
  project,
  initial,
  ...props
}: Props & { project: string; initial: Take }) {
  const [scene, selectScene] = useState(group(initial));
  const [board, code] = JSON.parse(scene);
  const { data, error } = useQuery({
    queryKey: ["reviewScene", project, scene],
    queryFn: () =>
      read<{ shots: Take[]; scenes: Scene[] }>(
        "/projects/" +
          project +
          "/reviews?" +
          new URLSearchParams({ board, scene: code }),
      ),
    gcTime: 0,
    staleTime: Infinity,
  });
  if (!data?.shots.length)
    return (
      <Modal title={tr("按场连看")} close={props.close}>
        <p>
          {error?.message ??
            tr(data ? "没有符合条件的回片。" : "正在打开审片室…")}
        </p>
      </Modal>
    );
  return (
    <Projection
      key={scene}
      {...props}
      scene={scene}
      selectScene={selectScene}
      scenes={data.scenes}
      shots={data.shots}
    />
  );
}
function Projection({
  shots,
  scene,
  scenes,
  selectScene,
  canNote,
  close,
  refresh,
}: Props & {
  shots: Take[];
  scene: string;
  scenes: Scene[];
  selectScene: (scene: string) => void;
}) {
  // Freeze the order and versions while marking this scene.
  const [members] = useState(shots);
  const [adopted, onlyAdopted] = useState(false);
  const [muted, mute] = useState(false);
  const [playing, play] = useState(false);
  const [local, track] = useState(0);
  const [seek, move] = useState({ index: 0, ms: 0 });
  const [lengths, measure] = useState<Record<string, number>>({});
  const [draft, edit] = useState<Draft>();
  const [added, append] = useState<Record<string, Note[]>>({});
  const [warning, warn] = useState("");
  const { run, busy, error } = useSave();
  const player = useRef<HTMLVideoElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const failure = useCallback((failed: boolean) => {
    if (failed) {
      play(false);
      warn("连看已暂停，请检查播放来源或点击继续。");
    }
  }, []);
  let total = 0;
  const clips: Clip[] = members.map((shot) => {
    const film =
      shot.videos.find((v) => v.active) ??
      (adopted ? undefined : shot.videos[0]);
    const start = total;
    const length =
      (film && (film.duration_ms || lengths[film.id])) ||
      Math.max(1, Math.round((shot.frames * 1000) / (shot.fps || 24)));
    total += length;
    return { shot, film, start, length };
  });
  const { index } = seek;
  const { film, shot, start, length } = clips[index];
  const last = index === clips.length - 1;
  const notes = film
    ? [
        ...(added[film.id] || []),
        ...film.events.flatMap((e) =>
          e.message && e.time_ms !== null
            ? [{ id: e.id, ms: e.time_ms, message: e.message }]
            : [],
        ),
      ]
    : [];

  function go(to: number, ms = 0, resume = false) {
    warn("");
    track(ms);
    move({ index: to, ms });
    play(resume);
  }
  function pauseAtCursor() {
    const el = player.current;
    el?.pause();
    // Immediately after a cross-shot seek the new decoder may still report
    // zero. Preserve the chosen time until it has loaded the source timeline.
    return el && el.readyState >= 1 ? Math.round(el.currentTime * 1000) : local;
  }
  function startStop() {
    if (playing) go(index, pauseAtCursor());
    else if (last && local >= length - 1) go(0, 0, true);
    else {
      // Restart the gap timer or the decoder from this exact local time.
      go(index, local, true);
    }
  }
  function scrub(ms: number) {
    const target = clips.findIndex((c) => c.start + c.length > ms);
    if (target < 0) go(clips.length - 1, clips.at(-1)!.length);
    else go(target, ms - clips[target].start);
  }
  useEffect(() => {
    const box = list.current;
    const active = box?.querySelector<HTMLElement>("[aria-current=true]");
    if (box && active) {
      box.scrollTop =
        active.offsetTop - (box.clientHeight - active.offsetHeight) / 2;
      box.scrollLeft =
        active.offsetLeft - (box.clientWidth - active.offsetWidth) / 2;
    }
  }, [scene, index]);

  useEffect(() => {
    const el = player.current;
    let cancelled = false;
    let raf = 0;
    const advance = () => {
      if (cancelled || !playing) return;
      if (last) go(index, length);
      else go(index + 1, 0, true);
    };
    if (!film || !el) {
      if (!playing) return;
      const origin = performance.now() - seek.ms;
      const tick = () => {
        const elapsed = Math.round(performance.now() - origin);
        if (elapsed >= length) advance();
        else {
          track(elapsed);
          raf = requestAnimationFrame(tick);
        }
      };
      raf = requestAnimationFrame(tick);
      return () => cancelAnimationFrame(raf);
    }
    function tick() {
      if (cancelled || !el) return;
      track(Math.min(length, Math.round(el.currentTime * 1000)));
      if (playing && !el.ended) raf = requestAnimationFrame(tick);
    }
    const begin = () => {
      if (cancelled) return;
      if (!film.duration_ms && Number.isFinite(el.duration)) {
        const actual = Math.max(1, Math.round(el.duration * 1000));
        if (length !== actual)
          measure((prev) => ({ ...prev, [film.id]: actual }));
      }
      const target = Math.min(el.duration, seek.ms / 1000);
      if (Number.isFinite(target)) el.currentTime = target;
      if (!playing) return;
      void el
        .play()
        .then(() => {
          if (!cancelled) raf = requestAnimationFrame(tick);
        })
        .catch(() => {
          if (!cancelled) {
            warn("连看已暂停，请检查播放来源或点击继续。");
            play(false);
          }
        });
    };
    if (el.readyState >= 1) begin();
    else el.addEventListener("loadedmetadata", begin, { once: true });
    el.addEventListener("ended", advance);
    return () => {
      cancelled = true;
      cancelAnimationFrame(raf);
      el.removeEventListener("loadedmetadata", begin);
      el.removeEventListener("ended", advance);
      el.pause();
    };
  }, [seek, playing, film, length, index, last]);

  useEffect(() => {
    if (draft) input.current?.focus();
  }, [!!draft]);

  function capture() {
    if (!film) return;
    const ms = Math.min(length - 1, pauseAtCursor());
    go(index, ms);
    edit({ shot, film, ms, message: "", id: requestId() });
  }

  function submit(d: Draft) {
    run(async () => {
      const { shot: s, film: v, ms, message } = d;
      const data = await write(
        "/episodes/" +
          s.board +
          "/shots/" +
          s.id +
          "/versions/" +
          v.id +
          "/reviews?revision=" +
          s.revision +
          "&shot_revision=" +
          s.shot_revision,
        { action: "意见", time_ms: ms, message, request_id: d.id },
        "POST",
      );
      append((prev) => ({
        ...prev,
        [v.id]: [{ id: data.event_id!, ms, message }, ...(prev[v.id] || [])],
      }));
      edit(undefined);
      void refresh().catch(() => warn("意见已保存，稍后请刷新审核页。"));
    });
  }

  return (
    <Modal wide title={tr("按场连看")} close={close} busy={busy}>
      <section className="sceneReel">
        <div className="reelOptions">
          <select
            aria-label={tr("连看场次")}
            value={scene}
            disabled={!!draft}
            onChange={(e) => {
              selectScene(e.target.value);
            }}
          >
            {scenes.map((option) => (
              <option key={group(option)} value={group(option)}>
                {episodeLabel(option.number)} · {option.scene} ·{" "}
                {quantity(option.count, "镜")}
              </option>
            ))}
          </select>
          <select
            aria-label={tr("连看版本")}
            value={adopted ? "active" : "any"}
            disabled={!!draft}
            onChange={(e) => {
              onlyAdopted(e.target.value === "active");
              go(index);
            }}
          >
            <option value="any">{tr("优先采用，其次最新")}</option>
            <option value="active">{tr("仅看采用版")}</option>
          </select>
          <small>{tr("按打开时的镜序和版本播放")}</small>
        </div>
        <div className="reelBody">
          <div className="reelStage">
            <div className="reelMedia">
              {film ? (
                <VideoPlayer
                  key={film.id}
                  item={film}
                  player={player}
                  linked
                  onFailure={failure}
                  muted={muted}
                />
              ) : (
                <div className="noFilm">
                  {shot.poster && <img src={assetUrl(shot.poster)} alt="" />}
                  <span>
                    {tr("缺片占位")} · {shot.code}　{clock(length)}
                  </span>
                </div>
              )}
            </div>
            <div className="reelTitle">
              <b>
                {shot.code} · {film ? "V" + film.number : tr("缺片占位")}
              </b>
              {film && (
                <span>
                  {tr(film.review || "")}
                  {film.active && " · " + tr("采用")}
                </span>
              )}
              <small>
                {index + 1} / {clips.length}
              </small>
            </div>
            <div className="reelClock">
              <span>
                {tr("单镜")} <output>{clock(local)}</output> / {clock(length)}
              </span>
              <span>
                {tr("整场")} <output>{clock(start + local)}</output> /{" "}
                {clock(total)}
              </span>
            </div>
            <div className="reelTrack">
              <input
                type="range"
                min={0}
                max={total}
                value={start + local}
                aria-label={tr("整场进度")}
                onChange={(e) => scrub(Number(e.target.value))}
              />
              <div aria-hidden="true">
                {clips.map((c, i) => (
                  <i
                    key={c.shot.id}
                    style={{ flexGrow: c.length }}
                    data-gap={!c.film}
                    data-on={i === index}
                  />
                ))}
              </div>
            </div>
            <nav className="reelTransport">
              <button
                aria-label={tr("上一镜")}
                disabled={!index}
                onClick={() => go(index - 1)}
              >
                ‹
              </button>
              <button className="primary" onClick={startStop}>
                {tr(playing ? "暂停" : "播放")}
              </button>
              <button
                aria-label={tr("下一镜")}
                disabled={last}
                onClick={() => go(index + 1)}
              >
                ›
              </button>
              <button aria-pressed={!muted} onClick={() => mute(!muted)}>
                {tr(muted ? "静音" : "原声")}
              </button>
              {canNote && (
                <button disabled={!film || !!draft} onClick={capture}>
                  {tr("标注意见")}
                </button>
              )}
            </nav>
            {warning && <p className="notice">{tr(warning)}</p>}
          </div>
          <div ref={list} className="reelStrip">
            {clips.map((c, i) => (
              <button
                key={c.shot.id}
                aria-current={i === index}
                onClick={() => go(i)}
              >
                <b>{c.shot.code}</b>
                <span className={!c.film ? "syncHint" : ""}>
                  {c.film ? "V" + c.film.number : tr("缺片占位")}
                </span>
                <small>{clock(c.start)}</small>
              </button>
            ))}
          </div>
        </div>
        {draft && (
          <form
            className="reelNote"
            onSubmit={(e) => {
              e.preventDefault();
              submit(draft);
            }}
          >
            <div className="row">
              <b>
                {draft.shot.code} · V{draft.film.number}　{clock(draft.ms)}
              </b>
              <button
                type="button"
                className="plain"
                onClick={() =>
                  go(
                    members.findIndex((s) => s.id === draft.shot.id),
                    draft.ms,
                  )
                }
              >
                {tr("回到标记")}
              </button>
            </div>
            <textarea
              rows={2}
              aria-label={tr("连看意见")}
              disabled={busy}
              required
              maxLength={4000}
              value={draft.message}
              onChange={(e) =>
                edit({ ...draft, message: e.target.value, id: requestId() })
              }
            />
            <nav>
              <button
                type="button"
                disabled={busy}
                onClick={() => edit(undefined)}
              >
                {tr("取消")}
              </button>
              <button
                className="primary"
                disabled={busy || !draft.message.trim()}
              >
                {tr("保存意见")}
              </button>
            </nav>
            {error && <p role="alert">{error}</p>}
          </form>
        )}
        <p className="reelLine">
          {shot.action} {shot.dialogue && "「" + shot.dialogue + "」"}
        </p>
        {notes.map((n) => (
          <button
            className="reelMarker"
            key={n.id}
            onClick={() => go(index, n.ms)}
          >
            <b>{clock(n.ms)}</b> {n.message}
          </button>
        ))}
      </section>
    </Modal>
  );
}
