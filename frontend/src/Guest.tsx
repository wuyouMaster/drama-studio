import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { requestId } from "./api";
import { episodeLabel, locale, tr } from "./i18n";
import { LanguageButton } from "./Identity";
import { Icon } from "./Navigation";
import { Ink, frameTime, useProxyClock, type Drawing } from "./Ink";
import { useSave } from "./ui";
import "./collaboration.css";

export type Item = {
  id: string;
  code: string;
  episode: number;
  number?: number;
  duration_ms?: number | null;
  title?: string;
  due?: string | null;
  delivered?: number | null;
  refs?: { id: string; name: string }[];
  shot_id?: string;
  version_id?: string | null;
};
export type Note = {
  id: string;
  item: string;
  message: string;
  time_ms: number | null;
  drawing: Drawing | null;
  created: string;
  event_id?: number | null;
};
export type Invitation = {
  id: string;
  kind: "client" | "vendor";
  title: string;
  recipient: string;
  expires: string;
  comment: boolean;
  download: boolean;
  brief: string;
  items: Item[];
  notes: Note[];
};

const when = (time: string) =>
  new Date(time).toLocaleString(locale(), {
    dateStyle: "medium",
    timeStyle: "short",
  });
const stamp = (ms: number) =>
  Math.floor(ms / 60000) +
  ":" +
  ((ms % 60000) / 1000).toFixed(3).padStart(6, "0");
const closed = (code: number) => [401, 403, 404, 410].includes(code);
const itemPath = (path: string, id: string) =>
  path + "/items/" + encodeURIComponent(id);
const content = (value: object) => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(value),
});
type Panel = {
  path: string;
  item: Item;
  refresh: () => Promise<unknown>;
  lock: () => void;
};
type Draft = {
  message: string;
  time: number | null;
  drawing: Drawing | null;
  request: string;
};
const blank = (): Draft => ({
  message: "",
  time: null,
  drawing: null,
  request: requestId(),
});

async function guestRequest<T>(
  path: string,
  lock: () => void,
  init?: RequestInit,
): Promise<T> {
  const r = await fetch(path, {
    ...init,
    cache: "no-store",
    redirect: "error",
  });
  if (closed(r.status)) lock();
  if (!r.ok) {
    const reply = await r.json().catch(() => ({}));
    throw Error(
      typeof reply.detail === "string"
        ? reply.detail
        : "访问暂时中断，请重试。",
    );
  }
  return r.json();
}

// The capability is never included in request URLs, React Query keys or web storage.
function useInvitation(id: string) {
  const valid = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id);
  const [locked, deny] = useState(!valid);
  const token = useRef(location.hash.slice(1));
  useEffect(() => {
    if (location.hash)
      history.replaceState(null, "", location.pathname + location.search);
  }, []);
  const lock = () => deny(true);
  const path = "/api/v1/guest/" + encodeURIComponent(id);

  const query = useQuery({
    queryKey: ["guest", id],
    queryFn: async ({ signal }) => {
      if (token.current) {
        await guestRequest(
          path + "/open",
          lock,
          content({ token: token.current }),
        );
        token.current = "";
      }
      return guestRequest<Invitation>(path, lock, { signal });
    },
    retry: false,
    enabled: !locked,
    gcTime: 0,
    refetchInterval: 15000,
    refetchOnWindowFocus: "always",
    refetchIntervalInBackground: true,
  });
  const expires = query.data?.expires;
  useEffect(() => {
    if (!expires) return;
    const check = () => {
      if (Date.parse(expires) <= Date.now()) deny(true);
    };
    check();
    const timer = window.setInterval(check, 1000);
    return () => clearInterval(timer);
  }, [expires]);
  useEffect(() => {
    const restore = (event: PageTransitionEvent) => {
      if (event.persisted) location.reload();
    };
    window.addEventListener("pageshow", restore);
    return () => window.removeEventListener("pageshow", restore);
  }, []);
  return { path, locked, lock, ...query };
}

export function Guest({ id }: { id: string }) {
  const { path, locked, lock, data, error, refetch } = useInvitation(id);
  const [chosen, select] = useState("");
  const [drafts, change] = useState<Record<string, Draft>>({});
  const [sending, setSending] = useState(false);
  const row = data?.items.find((i) => i.id === chosen) ?? data?.items[0];
  const client = data?.kind === "client";
  const title =
    tr("织光") +
    " · " +
    tr(locked || !data ? "访客访问" : client ? "客户审片单" : "外包任务包");
  useEffect(() => {
    document.title = title;
  }, [title]);
  const top = (
    <header className="guestHeader">
      <h1>
        <img width={32} height={32} alt="" src="/zhiguang.svg" />
        {tr("织光")}
      </h1>
      <nav>
        {!locked && data && (
          <span>
            <Icon name="lock" />
            {data.recipient}
          </span>
        )}
        <LanguageButton />
      </nav>
    </header>
  );
  if (locked || !data || !row)
    return (
      <>
        {top}
        <main className="guestClosed">
          <Icon name="lock" />
          <h2>
            {tr(
              locked
                ? "分享已失效"
                : error
                  ? "访问暂时中断，请重试。"
                  : "载入中…",
            )}
          </h2>
          {locked && (
            <p>
              {tr("链接可能已撤销、过期或不完整。请联系分享人获取新链接。")}
            </p>
          )}
          {error && !locked && (
            <button onClick={() => void refetch()}>{tr("重试")}</button>
          )}
        </main>
      </>
    );
  const panel = {
    item: row,
    path: itemPath(path, row.id),
    lock,
    refresh: () => refetch(),
  };
  return (
    <>
      {top}
      <main className="guestPage">
        <div className="guestIntro">
          <div>
            <small className="shareMint">
              {tr(client ? "客户审片单" : "外包任务包")}
              {"　/　"}
              {tr(client ? (data.comment ? "可评论" : "仅观看") : "可交片")}
            </small>
            <h2>{data.title}</h2>
          </div>
          <small>
            {tr("到期时间")}　{when(data.expires)}
          </small>
        </div>
        {data.brief && <p className="guestBrief shareText">{data.brief}</p>}
        <div className="guestLayout">
          <section
            className="guestQueue"
            aria-label={tr(client ? "已发布版本" : "已发放任务")}
          >
            {data.items.map((item) => (
              <button
                type="button"
                key={item.id}
                disabled={sending}
                aria-pressed={row.id === item.id}
                onClick={() => select(item.id)}
              >
                {client ? (
                  <img
                    loading="lazy"
                    alt=""
                    src={itemPath(path, item.id) + "/poster"}
                  />
                ) : (
                  <Icon name="tasks" />
                )}
                <span>
                  <b>
                    {item.code}
                    {item.number ? " · V" + item.number : ""}
                  </b>
                  <small>
                    {episodeLabel(item.episode)}
                    {!client &&
                      " · " + tr(item.delivered ? "已交片" : "待交片")}
                  </small>
                  {drafts[item.id] && (
                    <small className="shareMint">{tr("草稿")}</small>
                  )}
                </span>
              </button>
            ))}
          </section>
          {client ? (
            <Screen
              key={row.id}
              {...panel}
              comment={data.comment}
              notes={data.notes.filter((n) => n.item === row.id)}
              draft={drafts[row.id]}
              setDraft={(draft) =>
                change((prev) => {
                  const next = { ...prev };
                  if (draft) next[row.id] = draft;
                  else delete next[row.id];
                  return next;
                })
              }
            />
          ) : (
            <Vendor
              key={row.id}
              {...panel}
              download={data.download}
              setSending={setSending}
            />
          )}
        </div>
      </main>
    </>
  );
}

function Screen({
  path,
  item,
  comment,
  notes,
  refresh,
  lock,
  draft,
  setDraft,
}: Panel & {
  comment: boolean;
  notes: Note[];
  draft?: Draft;
  setDraft: (draft?: Draft) => void;
}) {
  const player = useRef<HTMLVideoElement>(null);
  const offset = useProxyClock(player);
  const [preview, view] = useState<{ drawing: Drawing; time: number } | null>(
    null,
  );
  const [painting, setPainting] = useState(false);
  const [posted, done] = useState(false);
  const [failed, fail] = useState(false);
  const [attempt, retry] = useState(0);
  const { busy, error, run } = useSave();
  const monitor = useRef<HTMLDivElement>(null);
  const refreshRef = useRef(refresh);
  refreshRef.current = refresh;
  useEffect(() => {
    const video = player.current!;
    let active = true;
    let detach = () => {};
    let fallback = false;
    function unavailable() {
      if (!active) return;
      if (fallback) {
        fail(true);
        void refreshRef.current();
        return;
      }
      fallback = true;
      detach();
      video.src = path + "/preview.mp4";
    }
    video.addEventListener("error", unavailable);
    const master = path + "/master.m3u8";
    if (video.canPlayType("application/vnd.apple.mpegurl")) video.src = master;
    else
      import("hls.js/light")
        .then(({ default: Hls }) => {
          if (!active) return;
          if (!Hls.isSupported()) {
            unavailable();
            return;
          }
          const hls = new Hls({
            capLevelToPlayerSize: true,
            maxBufferLength: 15,
          });
          detach = () => hls.destroy();
          hls.on(Hls.Events.ERROR, (_, event) => {
            if (!active || fallback) return;
            if (event.response && closed(event.response.code ?? 0))
              void refreshRef.current();
            if (event.fatal) unavailable();
          });
          hls.attachMedia(video);
          hls.loadSource(master);
        })
        .catch(unavailable);
    return () => {
      active = false;
      video.removeEventListener("error", unavailable);
      detach();
      video.pause();
      video.removeAttribute("src");
      video.load();
    };
  }, [path, attempt]);
  function update(part: Partial<Draft>) {
    done(false);
    view(null);
    const next = { ...blank(), ...draft, ...part, request: requestId() };
    setDraft(
      next.message || next.drawing || next.time != null ? next : undefined,
    );
  }
  function seek(ms: number, drawing: Drawing | null) {
    const el = player.current!;
    el.pause();
    el.currentTime = offset + ms / 1000;
    view(drawing ? { drawing, time: ms } : null);
    monitor.current?.scrollIntoView({ block: "nearest" });
  }
  function mark() {
    const el = player.current!;
    el.pause();
    update({ time: frameTime(el, offset, item.duration_ms) });
  }
  async function post() {
    if (!draft?.message.trim()) return;
    await guestRequest(
      path + "/notes",
      lock,
      content({
        request_id: draft.request,
        message: draft.message.trim(),
        drawing: draft.drawing,
        time_ms: draft.time,
      }),
    );
    setDraft();
    view(null);
    done(true);
    await refresh();
  }
  return (
    <section className="guestWork">
      <h3>
        {item.code} · V{item.number} <small>{episodeLabel(item.episode)}</small>
      </h3>
      <div ref={monitor} className="guestMonitor">
        <video
          ref={player}
          controls={!painting}
          playsInline
          controlsList="nodownload"
          disablePictureInPicture
          onPlay={() => view(null)}
          poster={path + "/poster"}
          preload="metadata"
        />
        {comment && (
          <Ink
            player={player}
            offset={offset}
            durationMs={item.duration_ms}
            preview={preview?.drawing}
            previewTimeMs={preview?.time}
            value={draft?.drawing ?? null}
            valueTimeMs={draft?.time}
            disabled={busy || failed}
            onEditingChange={setPainting}
            onStart={() => view(null)}
            onChange={(drawing, timeMs) =>
              update({
                drawing,
                time: drawing ? timeMs : (draft?.time ?? null),
              })
            }
          />
        )}
      </div>
      {failed && (
        <p role="alert">
          {tr("播放副本暂不可用。")}{" "}
          <button
            type="button"
            onClick={() => {
              fail(false);
              retry(attempt + 1);
            }}
          >
            {tr("重试")}
          </button>
        </p>
      )}
      {comment && (
        <>
          <form
            className="guestFeedback"
            onSubmit={(e) => {
              e.preventDefault();
              void run(post);
            }}
          >
            <div className="row">
              <label htmlFor="guest-comment">{tr("审片留言")}</label>
              <div className="shareActions">
                {draft?.time != null && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => seek(draft.time!, null)}
                  >
                    {stamp(draft.time)}
                  </button>
                )}
                {!draft?.drawing && (
                  <button
                    type="button"
                    disabled={busy || failed}
                    className="plain"
                    onClick={mark}
                  >
                    {tr("标记当前时间")}
                  </button>
                )}
                {draft?.time != null && (
                  <button
                    type="button"
                    disabled={busy}
                    className="plain"
                    onClick={() => update({ time: null, drawing: null })}
                  >
                    {tr("清除标记")}
                  </button>
                )}
              </div>
            </div>
            <textarea
              id="guest-comment"
              rows={3}
              maxLength={2000}
              value={draft?.message ?? ""}
              disabled={busy}
              placeholder={tr("描述需要调整的画面或声音")}
              onChange={(e) => update({ message: e.target.value })}
            />
            <div className="row">
              {error ? (
                <p role="alert">{tr(error)}</p>
              ) : (
                <small role="status">
                  {tr(
                    posted
                      ? "留言已发送"
                      : draft?.drawing
                        ? "已附画批"
                        : "留言仅在此分享中可见。",
                  )}
                </small>
              )}
              <button
                className="primary"
                disabled={busy || !draft?.message.trim()}
              >
                {tr(busy ? "发送中…" : "发送留言")}
              </button>
            </div>
          </form>
          {notes.map((n) => (
            <article key={n.id} className="shareNote">
              <div className="row">
                <small>{when(n.created)}</small>
                {n.time_ms != null && (
                  <button
                    disabled={!!draft?.drawing}
                    onClick={() => seek(n.time_ms!, n.drawing)}
                  >
                    {stamp(n.time_ms)} {n.drawing && tr("查看画批")}
                  </button>
                )}
              </div>
              <p className="shareText">{n.message}</p>
            </article>
          ))}
        </>
      )}
    </section>
  );
}

function Vendor({
  item,
  path,
  refresh,
  lock,
  download,
  setSending,
}: Panel & { download: boolean; setSending: (active: boolean) => void }) {
  const [file, choose] = useState<File>();
  const [note, input] = useState("");
  const [sent, complete] = useState<number>();
  const [progress, update] = useState(0);
  const key = useRef(requestId());
  const { busy, error, run } = useSave();
  const ongoing = useRef<XMLHttpRequest | null>(null);
  useEffect(() => () => ongoing.current?.abort(), []);
  const delivered = item.delivered || sent;
  async function submit() {
    if (!file) return;
    if (
      file.size < 1 ||
      file.size > 1024 ** 3 ||
      !/\.(mp4|webm)$/i.test(file.name)
    )
      throw Error("请选择不超过 1 GiB 的 MP4 或 WebM 视频。");
    const form = new FormData();
    form.set("video", file);
    form.set("note", note.trim());
    form.set("request_id", key.current);
    update(0);
    setSending(true);
    try {
      const number = await new Promise<number>((resolve, reject) => {
        const req = new XMLHttpRequest();
        ongoing.current = req;
        req.open("POST", path + "/deliver");
        req.responseType = "json";
        req.upload.onprogress = (e) => {
          if (e.lengthComputable)
            update(Math.floor((100 * e.loaded) / e.total));
        };
        req.onload = () => {
          if (closed(req.status)) lock();
          if (req.status >= 200 && req.status < 300 && req.response?.number)
            resolve(req.response.number);
          else
            reject(
              Error(
                typeof req.response?.detail === "string"
                  ? req.response.detail
                  : "交片失败，请检查视频或重试。",
              ),
            );
        };
        req.onerror = req.onabort = () => reject(Error("交片中断，请重试。"));
        req.send(form);
      });
      complete(number);
      await refresh();
    } finally {
      ongoing.current = null;
      setSending(false);
    }
  }
  return (
    <section className="guestWork">
      <div className="shareCard">
        <div className="row">
          <small>
            {episodeLabel(item.episode)} · {item.code}
          </small>
          {item.due && (
            <small>
              {tr("截止日期")}　{item.due}
            </small>
          )}
        </div>
        <h2>{item.title}</h2>
      </div>
      {!!item.refs?.length && (
        <div className="guestRefs">
          {item.refs.map((ref) => {
            const url = path + "/refs/" + encodeURIComponent(ref.id);
            return (
              <figure key={ref.id}>
                <img loading="lazy" alt={ref.name} src={url} />
                <figcaption className="row">
                  {ref.name}
                  {download && (
                    <a href={url + "?download=true"} download>
                      {tr("下载参考图")}
                    </a>
                  )}
                </figcaption>
              </figure>
            );
          })}
        </div>
      )}
      {delivered ? (
        <h3 className="shareMint" role="status">
          {tr("已交片")} V{delivered}
        </h3>
      ) : (
        <form
          className="guestFeedback"
          onSubmit={(e) => {
            e.preventDefault();
            void run(submit);
          }}
        >
          <h3>{tr("交付视频")}</h3>
          <small>
            {tr("每个任务可交片一次。支持 MP4 或 WebM，最大 1 GiB。")}
          </small>
          <input
            type="file"
            required
            aria-label={tr("选择视频")}
            disabled={busy}
            accept="video/mp4,video/webm,.mp4,.webm"
            onChange={(e) => {
              choose(e.currentTarget.files?.[0]);
              key.current = requestId();
            }}
          />
          <label>
            {tr("交片说明")}
            <textarea
              rows={3}
              maxLength={500}
              disabled={busy}
              value={note}
              onChange={(e) => {
                input(e.target.value);
                key.current = requestId();
              }}
            />
          </label>
          {busy && (
            <progress value={progress} max="100" aria-label={tr("上传进度")} />
          )}
          {error && <p role="alert">{tr(error)}</p>}
          <div className="row">
            <small>
              {busy
                ? progress === 100
                  ? tr("正在确认交片…")
                  : progress + "%"
                : file?.name}
            </small>
            <button className="primary" disabled={busy || !file}>
              <Icon name="upload" />
              {tr("提交回片")}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
