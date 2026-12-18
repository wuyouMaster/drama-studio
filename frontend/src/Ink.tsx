import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type MouseEvent,
  type PointerEvent,
  type RefObject,
} from "react";
import { tr } from "./i18n";
import "./ink.css";

type Point = [number, number];
type Tool = "ellipse" | "arrow" | "pen";
type Color = "mint" | "amber" | "red";
type Stroke = { tool: Tool; color: Color; points: Point[] };
export type Drawing = { strokes: Stroke[] };

type Props = {
  player: RefObject<HTMLVideoElement | null>;
  offset?: number;
  durationMs?: number | null;
  value?: Drawing | null;
  valueTimeMs?: number | null;
  preview?: Drawing | null;
  previewTimeMs?: number | null;
  onChange?: (drawing: Drawing | null, timeMs: number) => void;
  onStart?: () => void;
  onEditingChange?: (active: boolean) => void;
  disabled?: boolean;
  side?: "A" | "B";
};

const colors = { mint: "#7affe0", amber: "#ffd073", red: "#ff786b" };
const names = { mint: "薄荷绿", amber: "琥珀黄", red: "珊瑚红" };
const tools = { ellipse: "圈选", arrow: "箭头", pen: "画笔" };
const icons = {
  ellipse: <ellipse cx="12" cy="12" rx="9" ry="7" />,
  arrow: <path d="M4 20 20 4M7 4h13v13" />,
  pen: <path d="M4 20l1-6L17 2l5 5-12 12-6 1Zm10-15 5 5" />,
  undo: <path d="M3 9h11a7 7 0 0 1 0 14H9M9 3 3 9l6 6" />,
};

// A drag can suppress the browser's next compatibility click. Handle touch on
// release, then ignore the matching click so one tap undoes exactly one stroke.
// Keyboard and assistive activation have no preceding pointer and use detail 0.
function useToolbarAction() {
  const handledTouch = useRef(false);
  return (activate: () => void) => ({
    onPointerDown(ev: PointerEvent<HTMLButtonElement>) {
      if (ev.isPrimary) handledTouch.current = false;
    },
    onPointerUp(ev: PointerEvent<HTMLButtonElement>) {
      if (ev.pointerType !== "touch" || !ev.isPrimary || ev.button !== 0)
        return;
      handledTouch.current = true;
      const hit = document.elementFromPoint(ev.clientX, ev.clientY);
      if (!ev.currentTarget.disabled && ev.currentTarget.contains(hit))
        activate();
    },
    onClick(ev: MouseEvent<HTMLButtonElement>) {
      if (!handledTouch.current || ev.detail === 0) activate();
      handledTouch.current = false;
    },
  });
}

function Glyph({ name }: { name: keyof typeof icons }) {
  return (
    <svg
      aria-hidden="true"
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {icons[name]}
    </svg>
  );
}

const unit = (pos: number) =>
  Math.min(1, Math.max(0, Math.round(pos * 100000) / 100000));
function point(ev: PointerEvent<SVGSVGElement>): Point {
  const rect = ev.currentTarget.getBoundingClientRect();
  return [
    unit((ev.clientX - rect.left) / rect.width),
    unit((ev.clientY - rect.top) / rect.height),
  ];
}

// Project the same normalized source points to any size. Arrowheads and
// stroke widths stay legible in narrow portrait views.
function Path({ stroke, w, h }: { stroke: Stroke; w: number; h: number }) {
  const points = stroke.points.map(([x, y]) => [x * w, y * h]);
  const [[x, y], [u, v]] = points;
  const strokeColor = colors[stroke.color];
  if (stroke.tool === "ellipse")
    return (
      <ellipse
        stroke={strokeColor}
        cx={(x + u) / 2}
        cy={(y + v) / 2}
        rx={Math.abs(u - x) / 2}
        ry={Math.abs(v - y) / 2}
      />
    );
  if (stroke.tool === "pen")
    return (
      <polyline
        stroke={strokeColor}
        points={points.map((p) => p.join(",")).join(" ")}
      />
    );
  const angle = Math.atan2(v - y, u - x);
  const radius = Math.min(13, Math.hypot(u - x, v - y) * 0.5);
  const tip = (a: number) =>
    [u - radius * Math.cos(a), v - radius * Math.sin(a)].join(",");
  return (
    <path
      stroke={strokeColor}
      d={`M${x},${y} L${u},${v} M${tip(angle - 0.48)} L${u},${v} L${tip(angle + 0.48)}`}
    />
  );
}

// Fragmented MP4 may start its first visible frame after t=0. The offset
// varies with B-frames, audio and the browser's HLS/MP4 demuxer. Measure
// the actual displayed stream and store only source-relative milliseconds.
export function useProxyClock(player: Props["player"], enabled = true) {
  const [offset, setOffset] = useState(0);
  useLayoutEffect(() => {
    const video = player.current;
    if (!video || !enabled) return;
    let measured = false;
    let callback: number | undefined;
    const cancel = () => {
      if (callback !== undefined) video.cancelVideoFrameCallback(callback);
    };
    const fallback = () => {
      if (!measured && video.buffered.length) {
        const at = video.buffered.start(0);
        if (at > 0 && at < 0.5) setOffset(at);
      }
    };
    const start = () => {
      cancel();
      measured = false;
      setOffset(0);
      if (!video.requestVideoFrameCallback) return;
      callback = video.requestVideoFrameCallback((_, first) => {
        // Don't mistake a seek into the clip for the start of the stream.
        if (first.mediaTime >= 0 && first.mediaTime < 0.5) {
          measured = true;
          setOffset(first.mediaTime);
        }
      });
    };
    video.addEventListener("loadstart", start);
    video.addEventListener("loadeddata", fallback);
    start();
    return () => {
      video.removeEventListener("loadstart", start);
      video.removeEventListener("loadeddata", fallback);
      cancel();
    };
  }, [player, enabled]);
  return enabled ? offset : 0;
}

// AAC padding can outlast the original by a few milliseconds. At the
// very end of a proxy, keep the last note inside the source duration.
export function frameTime(
  video: HTMLVideoElement,
  offset: number,
  durationMs?: number | null,
) {
  const limit =
    durationMs ||
    (Number.isFinite(video.duration)
      ? Math.ceil((video.duration - offset) * 1000)
      : Infinity);
  return Math.max(
    0,
    Math.min(limit - 1, Math.round((video.currentTime - offset) * 1000)),
  );
}

export function Ink({
  player,
  offset = 0,
  durationMs,
  value,
  valueTimeMs,
  preview,
  previewTimeMs,
  onChange,
  onStart,
  onEditingChange,
  disabled,
  side,
}: Props) {
  const action = useToolbarAction();
  const [active, edit] = useState(false);
  const [tool, selectTool] = useState<Tool>("ellipse");
  const [color, selectColor] = useState<Color>("amber");
  const [draft, renderDraft] = useState<Stroke | null>(null);
  // A pencil can deliver several moves before React paints. Retain every
  // point for the final stroke even when events share an animation frame.
  const pending = useRef<Stroke | null>(null);
  function sketch(stroke: Stroke | null) {
    pending.current = stroke;
    renderDraft(stroke);
  }
  const [frame, at] = useState<number | null>(null);
  const [box, fit] = useState({
    width: 0,
    height: 0,
    left: 0,
    top: 0,
    w: 0,
    h: 0,
  });
  const anchor = useRef(valueTimeMs ?? 0);
  const pointer = useRef<number | null>(null);
  const previous = useRef(value);
  const drawing = preview ?? value;
  const target = preview ? previewTimeMs : (valueTimeMs ?? anchor.current);
  const visible =
    frame !== null && (target == null || Math.abs(frame - target) < 2);
  const painting = active && !disabled && !!onChange && !preview;
  const strokes = drawing?.strokes ?? [];
  const full = strokes.length >= 24;
  useEffect(() => onEditingChange?.(painting), [painting, onEditingChange]);

  useEffect(() => {
    if (value && valueTimeMs != null) anchor.current = valueTimeMs;
    if ((previous.current && !value) || preview || !onChange || disabled) {
      edit(false);
      sketch(null);
      pointer.current = null;
    }
    previous.current = value;
  }, [value, valueTimeMs, preview, disabled, onChange]);

  // Browsing the timeline must never relocate a partial note to another frame.
  // Re-entering the tools seeks back to the draft's original timestamp.
  useEffect(() => {
    if (value && frame != null && !visible) {
      edit(false);
      sketch(null);
      pointer.current = null;
    }
  }, [frame, value, visible]);

  // Match object-fit:contain. Letterbox and pillarbox margins are not part
  // of the interactive SVG. Offsets refer to the same positioned parent.
  useLayoutEffect(() => {
    const el = player.current;
    if (!el) return;
    const measure = () => {
      const width = el.clientWidth,
        height = el.clientHeight;
      if (!el.videoWidth || !el.videoHeight || !width || !height) return;
      const ratio = Math.min(width / el.videoWidth, height / el.videoHeight);
      fit({
        width,
        height,
        top: el.offsetTop,
        left: el.offsetLeft,
        w: el.videoWidth * ratio,
        h: el.videoHeight * ratio,
      });
    };
    const update = () => {
      if (el.paused && !el.seeking && Number.isFinite(el.duration))
        at(frameTime(el, offset, durationMs));
      else at(null);
    };
    const pauseDrawing = () => {
      edit(false);
      sketch(null);
      pointer.current = null;
      update();
    };
    const geometryEvents = ["loadedmetadata", "resize"];
    const timeEvents = [
      "loadedmetadata",
      "pause",
      "seeking",
      "seeked",
      "timeupdate",
      "emptied",
    ];
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    for (const event of geometryEvents) el.addEventListener(event, measure);
    for (const event of timeEvents) el.addEventListener(event, update);
    el.addEventListener("play", pauseDrawing);
    measure();
    update();
    return () => {
      observer.disconnect();
      for (const event of geometryEvents)
        el.removeEventListener(event, measure);
      for (const event of timeEvents) el.removeEventListener(event, update);
      el.removeEventListener("play", pauseDrawing);
    };
  }, [player, offset, durationMs]);

  function toggle() {
    const el = player.current;
    if (!el || !Number.isFinite(el.duration)) return;
    if (active) {
      edit(false);
      return;
    }
    el.pause();
    if (
      value &&
      Math.abs(frameTime(el, offset, durationMs) - anchor.current) > 1
    )
      el.currentTime = offset + anchor.current / 1000;
    else if (!value) {
      anchor.current = frameTime(el, offset, durationMs);
      // A poster may show a completely different frame until the first seek.
      if (el.poster && !el.played.length && anchor.current === 0)
        el.currentTime = offset;
    }
    at(anchor.current);
    onStart?.();
    edit(true);
  }
  function update(strokes: Stroke[]) {
    onChange?.(strokes.length ? { strokes } : null, anchor.current);
  }
  function drag(ev: PointerEvent<SVGSVGElement>, end = false) {
    const draft = pending.current;
    if (!painting || !draft || pointer.current !== ev.pointerId) return;
    const p = point(ev);
    let points = draft.points;
    if (draft.tool === "pen") {
      if (points.length >= 256) points = points.filter((_, i) => i % 2 === 0);
      points = [...points, p];
    } else points = [points[0], p];
    const next = { ...draft, points };
    if (!end) {
      sketch(next);
      return;
    }
    pointer.current = null;
    sketch(null);
    const [a, b] = points[0];
    if (draft.tool === "ellipse" && (a === p[0] || b === p[1])) return;
    if (!points.some(([x, y]) => x !== a || y !== b)) return;
    update([...strokes, next]);
  }
  return (
    <>
      {(painting || (drawing && visible)) && box.w > 0 && (
        <div
          className="inkPlane"
          style={{
            width: box.width,
            height: box.height,
            left: box.left,
            top: box.top,
          }}
        >
          <div className="inkZoom">
            <svg
              aria-label={tr("画面批注图层")}
              role="img"
              className="inkSheet"
              data-active={painting}
              style={{
                width: box.w,
                height: box.h,
                left: (box.width - box.w) / 2,
                top: (box.height - box.h) / 2,
              }}
              viewBox={`0 0 ${box.w} ${box.h}`}
              fill="none"
              strokeWidth="2.7"
              strokeLinecap="round"
              strokeLinejoin="round"
              onPointerDown={(ev) => {
                const el = player.current;
                if (
                  !painting ||
                  !el ||
                  el.seeking ||
                  !el.paused ||
                  !Number.isFinite(el.duration) ||
                  full ||
                  pointer.current !== null ||
                  ev.button !== 0 ||
                  !ev.isPrimary
                )
                  return;
                if (value && !visible) {
                  el.currentTime = offset + anchor.current / 1000;
                  return;
                }
                if (!value) anchor.current = frameTime(el, offset, durationMs);
                const p = point(ev);
                pointer.current = ev.pointerId;
                ev.currentTarget.setPointerCapture(ev.pointerId);
                sketch({ tool, color, points: [p, p] });
              }}
              onPointerMove={(ev) => drag(ev)}
              onPointerUp={(ev) => drag(ev, true)}
              onLostPointerCapture={(ev) => {
                if (
                  ev.pointerId !== pointer.current ||
                  ev.currentTarget !== ev.target
                )
                  return;
                pointer.current = null;
                sketch(null);
              }}
            >
              {visible &&
                strokes.map((s, i) => (
                  <Path key={i} stroke={s} w={box.w} h={box.h} />
                ))}
              {draft && <Path stroke={draft} w={box.w} h={box.h} />}
            </svg>
          </div>
        </div>
      )}
      {onChange && (
        <div className="inkTools" role="group" aria-label={tr("画面批注")}>
          <button
            type="button"
            aria-pressed={painting}
            {...action(toggle)}
            disabled={!box.w || disabled}
          >
            <Glyph name="pen" />
            {painting ? tr("完成绘制") : tr("画面批注")}
            {side && " · " + side}
          </button>
          {painting && (
            <>
              <div className="inkGroup">
                {(Object.keys(tools) as Tool[]).map((t) => (
                  <button
                    type="button"
                    key={t}
                    aria-pressed={tool === t}
                    aria-label={tr(tools[t])}
                    title={tr(tools[t])}
                    {...action(() => selectTool(t))}
                  >
                    <Glyph name={t} />
                  </button>
                ))}
              </div>
              <div className="inkGroup">
                {(Object.keys(names) as Color[]).map((c) => (
                  <button
                    type="button"
                    key={c}
                    aria-pressed={color === c}
                    aria-label={tr(names[c])}
                    title={tr(names[c])}
                    {...action(() => selectColor(c))}
                  >
                    <i style={{ background: colors[c] }} />
                  </button>
                ))}
              </div>
            </>
          )}
          {value && (
            <>
              <button
                type="button"
                disabled={disabled}
                {...action(() => update(value.strokes.slice(0, -1)))}
                aria-label={tr("撤销上一笔")}
                title={tr("撤销上一笔")}
              >
                <Glyph name="undo" />
              </button>
              <button
                type="button"
                disabled={disabled}
                {...action(() => update([]))}
              >
                {tr("清除画批")}
              </button>
            </>
          )}
          {painting && (
            <small>
              {tr(
                full
                  ? "已达 24 笔，请先撤销"
                  : "拖动画面添加标记，随意见一起提交",
              )}
            </small>
          )}
        </div>
      )}
    </>
  );
}
