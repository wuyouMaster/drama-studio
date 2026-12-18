import { useEffect, useRef, useState, type RefObject } from "react";
import { reviewUrl } from "./api";
import { tr } from "./i18n";
import { Ink } from "./Ink";
import { VideoPlayer } from "./VideoPlayer";
import type { Film, Take } from "./Screening";
import { Icon } from "./Navigation";

type Pair = { id: string; delay: number; at: number | null };

export function readPair(s: Take, v?: Film): Pair | null {
  const q = new URLSearchParams(location.search);
  const id = q.get("compare");
  if (!id || s.id !== q.get("shot") || !v || v.id !== q.get("version"))
    return null;
  const n = (k: string) => {
    const x = Number(q.get(k));
    return Number.isSafeInteger(x) && Math.abs(x) <= 2147483647 ? x / 1000 : 0;
  };
  return { id, delay: n("offsetMs"), at: Math.max(0, n("atMs")) };
}

const clamp = (t: number, length: number) =>
  Math.min(Math.max(0, t), Math.max(0, length - 0.001));

export function Comparison({
  project,
  shot,
  a,
  b,
  pair,
  primary,
  choose,
  wipe,
  cut,
  move,
}: {
  project: string;
  shot: Take;
  a: Film;
  b: Film;
  pair: Pair;
  primary: RefObject<HTMLVideoElement | null>;
  choose: (id: string) => void;
  wipe: boolean;
  cut: number;
  move: (p: number) => void;
}) {
  const secondary = useRef<HTMLVideoElement>(null);
  const [delay, change] = useState(String(pair.delay));
  const [times, stamp] = useState({ a: 0, b: 0, outside: false });
  const [link, show] = useState("");
  const [copied, confirm] = useState(false);
  const seconds = Number(delay) || 0;
  const [event, preview] = useState<number>();
  const notes = b.events.filter((x) => x.drawing && x.time_ms !== null);
  const selected = notes.find((x) => x.id === event);
  function showNote(id: number) {
    const note = notes.find((x) => x.id === id);
    const left = primary.current;
    if (left && note?.time_ms != null) {
      left.pause();
      const cue = note.time_ms / 1000 + seconds;
      // The note menu may render before the first metadata packet.
      left.currentTime = Number.isFinite(left.duration)
        ? clamp(cue, left.duration)
        : Math.max(0, cue);
    }
    preview(note?.id);
  }

  // A is the only clock. Keep B muted, hold at its boundaries, and seek
  // precisely on pause instead of accumulating drift from timeupdate events.
  useEffect(() => {
    const left = primary.current;
    const right = secondary.current;
    if (!left || !right) return;
    let frame = 0;
    let lastStamp = 0;
    let pending = false;
    const sync = (exact: boolean) => {
      if (!Number.isFinite(right.duration)) return;
      const t = left.currentTime - seconds;
      const target = clamp(t, right.duration);
      const outside = t < 0 || t >= right.duration;
      const play =
        !left.paused &&
        !left.seeking &&
        !left.ended &&
        left.readyState >= 3 &&
        !outside;
      if (!play) right.pause();
      if (
        Math.abs(target - right.currentTime) > (exact || !play ? 0.001 : 0.085)
      )
        right.currentTime = target;
      if (right.playbackRate !== left.playbackRate)
        right.playbackRate = left.playbackRate;
      if (play && right.paused && !pending && !right.error) {
        pending = true;
        void right
          .play()
          .catch(() => {})
          .finally(() => {
            pending = false;
          });
      }
      if (exact || performance.now() - lastStamp > 80) {
        lastStamp = performance.now();
        stamp({ a: left.currentTime, b: right.currentTime, outside });
      }
    };
    const tick = () => {
      sync(false);
      if (!left.paused) frame = requestAnimationFrame(tick);
    };
    const align = () => {
      cancelAnimationFrame(frame);
      sync(true);
      if (!left.paused) frame = requestAnimationFrame(tick);
    };
    const events = [
      "pause",
      "playing",
      "play",
      "waiting",
      "seeking",
      "seeked",
      "ratechange",
      "ended",
      "loadedmetadata",
    ];
    events.forEach((e) => left.addEventListener(e, align));
    right.addEventListener("loadedmetadata", align);
    align();
    return () => {
      cancelAnimationFrame(frame);
      events.forEach((e) => left.removeEventListener(e, align));
      right.removeEventListener("loadedmetadata", align);
      right.pause();
    };
  }, [seconds, primary]);

  useEffect(() => {
    const el = primary.current;
    const at = pair.at;
    if (!el || at === null) return;
    const seek = () => {
      if (Number.isFinite(el.duration)) {
        el.pause();
        el.currentTime = clamp(at, el.duration);
        el.removeEventListener("durationchange", seek);
      }
    };
    el.addEventListener("durationchange", seek);
    seek();
    return () => el.removeEventListener("durationchange", seek);
  }, [primary, pair.at]);

  async function share() {
    const left = primary.current;
    if (!left) return;
    left.pause();
    const url = new URL(reviewUrl(project, shot.id, a.id), location.href);
    url.searchParams.set("compare", b.id);
    url.searchParams.set("offsetMs", String(Math.round(seconds * 1000)));
    url.searchParams.set("atMs", String(Math.round(left.currentTime * 1000)));
    history.replaceState(null, "", url);
    show(url.href);
    confirm(false);
    try {
      await navigator.clipboard.writeText(url.href);
      confirm(true);
    } catch {
      // HTTP-only installations may have no clipboard API. Keep the address selectable.
    }
  }

  function adjust(value: string) {
    change(value);
    show("");
  }

  return (
    <>
      <figure className="monitorB">
        <VideoPlayer item={b} player={secondary} linked framed />
        <Ink
          player={secondary}
          preview={selected?.drawing}
          previewTimeMs={selected?.time_ms}
        />
        {wipe && <Divider cut={cut} move={move} />}
        <figcaption>
          <b className="monitorId">B · V{b.number}</b> {b.name}
          {times.outside && (
            <span className="syncHint"> · {tr("超出片长，停留在边界")}</span>
          )}
        </figcaption>
      </figure>
      <section className="pairDock">
        <div className="pairTools">
          <label>
            {tr("对比版 B")}
            <select value={b.id} onChange={(e) => choose(e.target.value)}>
              {shot.videos
                .filter((x) => x.id !== a.id)
                .map((f) => (
                  <option key={f.id} value={f.id}>
                    V{f.number} · {tr(f.review || "")}
                  </option>
                ))}
            </select>
          </label>
          <label>
            {tr("B 偏移（秒）")}
            <input
              type="number"
              step="0.001"
              min={-2147483}
              max={2147483}
              value={delay}
              onChange={(e) => adjust(e.target.value)}
            />
          </label>
          <button disabled={!seconds} onClick={() => adjust("0")}>
            {tr("归零")}
          </button>
          {notes.length > 0 && (
            <label>
              {tr("B 版画批")}
              <select
                value={event ?? ""}
                onChange={(e) => showNote(Number(e.target.value))}
              >
                <option value="">{tr("不显示")}</option>
                {notes.map((n) => (
                  <option key={n.id} value={n.id}>
                    {(n.time_ms! / 1000).toFixed(3)}s · {n.message.slice(0, 18)}
                  </option>
                ))}
              </select>
            </label>
          )}
          <button onClick={share}>
            <Icon name="link" />
            {tr("复制对比链接")}
          </button>
        </div>
        <div className="row">
          <output>
            A {times.a.toFixed(3)}s　B {times.b.toFixed(3)}s
          </output>
          <small>{tr("用 A 控制播放和标记。正值让 B 延后，B 静音。")}</small>
          {wipe && times.outside && (
            <span className="syncHint">{tr("超出片长，停留在边界")}</span>
          )}
        </div>
        {link && (
          <label className="pairLink">
            {tr(copied ? "对比链接已复制" : "请复制下方地址")}
            <input readOnly value={link} onFocus={(e) => e.target.select()} />
          </label>
        )}
      </section>
    </>
  );
}

function Divider({
  cut,
  move,
}: {
  cut: number;
  move: (percentage: number) => void;
}) {
  const set = (n: number) => move(Math.max(5, Math.min(95, Math.round(n))));
  return (
    <div
      className="wipeDivider"
      role="slider"
      aria-label={tr("划像分界线")}
      aria-valuemin={5}
      aria-valuemax={95}
      aria-valuenow={cut}
      aria-valuetext={`A ${cut}% · B ${100 - cut}%`}
      tabIndex={0}
      onPointerDown={(ev) => {
        if (ev.button !== 0 || !ev.isPrimary) return;
        ev.preventDefault();
        ev.currentTarget.focus({ preventScroll: true });
        ev.currentTarget.setPointerCapture(ev.pointerId);
      }}
      onPointerMove={(ev) => {
        if (!ev.currentTarget.hasPointerCapture(ev.pointerId)) return;
        const bounds = ev.currentTarget.parentElement!.getBoundingClientRect();
        set(((ev.clientX - bounds.left) * 100) / bounds.width);
      }}
      onKeyDown={(e) => {
        const step = e.shiftKey ? 10 : 1;
        const keys: Record<string, number> = {
          ArrowLeft: cut - step,
          ArrowRight: cut + step,
          ArrowUp: cut + step,
          ArrowDown: cut - step,
          PageUp: cut + 10,
          PageDown: cut - 10,
          Home: 5,
          End: 95,
        };
        if (Object.hasOwn(keys, e.key)) {
          e.preventDefault();
          e.stopPropagation();
          set(keys[e.key]);
        }
      }}
    >
      <span aria-hidden="true">‹ ›</span>
    </div>
  );
}

// When a clip is zoomed or wiped, native playback controls would be
// cropped with it. Keep this transport independent of the drawing layer.
export function Transport({
  player,
}: {
  player: RefObject<HTMLVideoElement | null>;
}) {
  const [time, stamp] = useState(0);
  const [paused, pause] = useState(true);
  const [duration, length] = useState(0);
  useEffect(() => {
    const el = player.current;
    if (!el) return;
    const update = () => {
      stamp(el.currentTime);
      pause(el.paused);
      length(Number.isFinite(el.duration) ? el.duration : 0);
    };
    const events = ["timeupdate", "pause", "play", "durationchange", "seeked"];
    events.forEach((event) => el.addEventListener(event, update));
    update();
    return () =>
      events.forEach((event) => el.removeEventListener(event, update));
  }, [player]);
  return (
    <div className="wipeTransport">
      <button
        type="button"
        onClick={() => {
          const el = player.current;
          if (el?.paused) void el.play().catch(() => {});
          else el?.pause();
        }}
      >
        {tr(paused ? "播放" : "暂停")}
      </button>
      <input
        aria-label={tr("当前版本进度")}
        type="range"
        min="0"
        max={duration}
        step="0.001"
        value={time}
        onChange={(e) => {
          const el = player.current;
          if (el) {
            el.pause();
            el.currentTime = Number(e.target.value);
            stamp(el.currentTime);
          }
        }}
      />
      <output>{time.toFixed(3)}s</output>
    </div>
  );
}
