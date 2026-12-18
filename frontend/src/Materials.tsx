import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { boardUrl, homeUrl, libraryUrl, read, reviewUrl } from "./api";
import { episodeLabel, isEnglish, quantity, tr } from "./i18n";
import { UserMenu, useAccess } from "./Identity";
import { MaterialUpload } from "./MaterialUpload";
import { Icon } from "./Navigation";
import { ProjectHeading } from "./ProjectHeading";
import type { MaterialItem, MaterialsData } from "./projectIndex";
import { Modal } from "./ui";
import { VideoPlayer } from "./VideoPlayer";
import "./materials.css";

type Item = MaterialItem;
type Kind = Item["kind"];
type ShotLink = MaterialsData["shots"][number];
type Filter = {
  kind: Kind | "";
  source: Item["source"] | "";
  episode: string;
  shot: string;
  search: string;
};

const pageSize = 30;
const clear: Filter = {
  kind: "",
  source: "",
  shot: "",
  episode: "",
  search: "",
};
const kinds: Filter["kind"][] = [
  "",
  "image",
  "video",
  "audio",
  "workflow",
  "document",
];
const sources: Item["source"][] = [
  "version",
  "reference",
  "original",
  "supplement",
];
const say = (zh: string, en: string) => (isEnglish() ? en : zh);
function kindName(kind: Filter["kind"]) {
  return {
    "": tr("全部"),
    image: say("图片", "Images"),
    video: tr("视频"),
    audio: tr("音频"),
    workflow: say("工作流", "Workflows"),
    document: say("文档", "Documents"),
  }[kind];
}
function sourceName(source: Item["source"]) {
  return {
    version: say("分镜版本", "Shot versions"),
    reference: say("资产参考图", "Asset references"),
    original: say("原版附件", "Original files"),
    supplement: say("制作文件", "Production files"),
  }[source];
}
function detail(m: Item) {
  if (m.source === "version") {
    const slot =
      m.slot === "S"
        ? tr("首帧")
        : m.slot === "E"
          ? tr("尾帧")
          : kindName(m.kind);
    return [slot, m.number && "V" + m.number].filter(Boolean).join(" ");
  }
  return m.label
    ? m.source === "reference"
      ? m.label
      : tr(m.label)
    : sourceName(m.source);
}
function fileSize(size: number | null) {
  if (size == null) return "";
  const i = size ? Math.min(4, Math.floor(Math.log2(size) / 10)) : 0;
  return (
    (size / 1024 ** i).toFixed(i > 0 ? 1 : 0) +
    " " +
    ["B", "KB", "MB", "GB", "TB"][i]
  );
}
const glyphs = {
  image: "M3 5h18v14H3zM3 17l5-5 4 4 4-5 5 6M10 9a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
  video:
    "M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM10 8l6 4-6 4z",
  audio: "M3 10v4m4-7v10m5-14v18m5-14v10m4-7v4",
  workflow: "M3 3h7v6H3zM14 15h7v6h-7zM7 9v6a3 3 0 0 0 3 3h4m-1-12h6m-3-3v6",
  document: "M6 3h8l5 5v13H5V3h1m8 0v5h5M9 12h6m-6 4h4",
  grid: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
  list: "M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0zm-2 5 6 6",
};
function Glyph({ name }: { name: keyof typeof glyphs }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      width="18"
      height="18"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={glyphs[name]} />
    </svg>
  );
}
function Thumb({ item }: { item: Item }) {
  const [failed, setFailed] = useState(false);
  const image = item.preview || (item.kind === "image" && item.url);
  const extension = item.name.match(/\.([a-z\d]{1,8})$/i)?.[1];
  return (
    <span className={"matThumb mat-" + item.kind}>
      {image && !failed ? (
        <img
          src={image}
          alt=""
          loading="lazy"
          decoding="async"
          onError={() => setFailed(true)}
        />
      ) : (
        <span className="matGlyph">
          <Glyph name={item.kind} />
          {extension && <small>{extension.toUpperCase()}</small>}
        </span>
      )}
      <span className="matTag">{kindName(item.kind)}</span>
      {item.kind === "video" && image && !failed && (
        <span className="matPlay" aria-hidden="true">
          ▶
        </span>
      )}
    </span>
  );
}

// Show local text as plain text only. Do not embed or execute imported files,
// or fetch the whole workflow just to display its first few lines.
function TextPreview({ item }: { item: Item }) {
  const [preview, setPreview] = useState<{
    text: string;
    partial: boolean;
  } | null>();
  const supported = /\.(?:json|md|srt|ass|vtt|csv|txt|tsv)$/i.test(item.name);
  useEffect(() => {
    if (!supported) return;
    const controller = new AbortController();
    async function load() {
      const limit = 32768;
      const res = await fetch(item.url, {
        headers: { Range: "bytes=0-" + limit },
        signal: controller.signal,
      });
      if (!res.ok || !res.body) throw Error();
      const reader = res.body.getReader();
      const buf = new Uint8Array(limit);
      let n = 0,
        partial = false;
      try {
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          const count = Math.min(value.length, limit - n);
          buf.set(value.subarray(0, count), n);
          n += count;
          if (count < value.length) {
            partial = true;
            break;
          }
        }
      } finally {
        await reader.cancel();
      }
      let text = new TextDecoder().decode(buf.subarray(0, n));
      if (!partial && /\.json$/i.test(item.name)) {
        try {
          text = JSON.stringify(JSON.parse(text), null, 2);
        } catch {
          /* Display the original text, even when it is not valid JSON. */
        }
      }
      if (!controller.signal.aborted) setPreview({ text, partial });
    }
    load().catch(() => {
      if (!controller.signal.aborted) setPreview(null);
    });
    return () => controller.abort();
  }, [item.name, item.url, supported]);
  if (!supported || preview === null)
    return (
      <p className="matFallback">
        <Glyph name={item.kind} />
        {say(
          "暂不支持在线预览，请下载原件查看。",
          "Preview unavailable. Download the original to open it.",
        )}
      </p>
    );
  if (!preview) return <p className="matFallback">{tr("载入中…")}</p>;
  return (
    <>
      <pre dir="auto" tabIndex={0}>
        {preview.text || say("空文件", "Empty file")}
      </pre>
      {preview.partial && (
        <p className="sub">
          {say(
            "仅预览开头 32 KB，下载原件可查看全部内容。",
            "Showing the first 32 KB. Download the original for the full file.",
          )}
        </p>
      )}
    </>
  );
}

function Preview({ item: m }: { item: Item }) {
  const [failed, fail] = useState(false);
  const onError = () => fail(true);
  if (failed)
    return (
      <p className="matFallback">
        {say(
          "预览加载失败，可尝试下载原件。",
          "Could not load the preview. Try downloading the original.",
        )}
      </p>
    );
  if (m.kind === "image")
    return <img src={m.url} alt={m.name} onError={onError} />;
  if (m.kind === "audio")
    return (
      <div className="matSound">
        <Glyph name="audio" />
        <audio
          aria-label={m.name}
          src={m.url}
          controls
          preload="metadata"
          onError={onError}
        />
      </div>
    );
  if (m.kind === "video") {
    const asset = m.url.match(/^\/api\/v1\/assets\/([a-f\d-]+)$/i)?.[1];
    if (m.source === "version" && asset && m.number)
      return (
        <VideoPlayer
          item={{
            id: m.id,
            name: m.name,
            number: m.number,
            slot: "video",
            active: !!m.active,
            review: m.review,
            replaces: null,
            asset,
            preview: m.preview || asset,
            created: "",
            note: "",
          }}
        />
      );
    return (
      <video
        aria-label={m.name}
        src={m.url}
        poster={m.preview || undefined}
        controls
        playsInline
        preload="metadata"
        onError={onError}
      />
    );
  }
  return <TextPreview item={m} />;
}

function Viewer({
  item,
  project,
  linked,
  episode,
  close,
  index,
  count,
  go,
}: {
  item: Item;
  project: string;
  linked: ShotLink[];
  episode: (id: string | null) => string;
  close: () => void;
  index: number;
  count: number;
  go: (index: number) => void;
}) {
  return (
    <Modal title={say("素材预览", "Media preview")} close={close} wide>
      <div className="matViewer">
        <div className="matPreview">
          <Preview key={item.id} item={item} />
        </div>
        <div className="matMeta">
          <h3 dir="auto">{item.name}</h3>
          <p className="sub">
            {[
              kindName(item.kind),
              fileSize(item.size),
              sourceName(item.source),
              detail(item) !== sourceName(item.source) && detail(item),
              !linked.length && item.board && episode(item.board),
              item.review && tr(item.review),
              item.active && tr("已采用"),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
          {!!linked.length && (
            <nav
              aria-label={say("关联分镜", "Linked shots")}
              className="matLinked"
            >
              {linked.map((s) => (
                <a
                  key={s.id}
                  href={boardUrl(s.board) + "#" + encodeURIComponent(s.code)}
                >
                  <Icon name="shot" />
                  {episode(s.board)} · {s.code}
                </a>
              ))}
            </nav>
          )}
        </div>
        <div className="matFooter row">
          <div className="matPager">
            <button
              disabled={!index}
              onClick={() => go(index - 1)}
              aria-label={say("上一个素材", "Previous file")}
            >
              ←
            </button>
            <span>
              {index + 1} / {count}
            </span>
            <button
              disabled={index + 1 >= count}
              onClick={() => go(index + 1)}
              aria-label={say("下一个素材", "Next file")}
            >
              →
            </button>
          </div>
          <nav>
            {item.resource && (
              <a href={libraryUrl(project, item.resource)}>
                {tr("打开资产库 ↗")}
              </a>
            )}
            {item.source === "version" &&
              item.kind === "video" &&
              item.shot && (
                <a href={reviewUrl(project, item.shot, item.id)}>
                  {tr("回片审核")} ↗
                </a>
              )}
            <a className="primary" href={item.url} download={item.name}>
              <Glyph name="download" />
              {tr("下载原件")}
            </a>
          </nav>
        </div>
      </div>
    </Modal>
  );
}

export function Materials({ project }: { project: string }) {
  const base = homeUrl(project);
  const { data, error, isFetching, refetch } = useQuery({
    queryKey: ["materials", project],
    queryFn: () =>
      read<MaterialsData>(
        "/projects/" + encodeURIComponent(project) + "/materials",
      ),
    retry: 1,
  });
  const title = say("素材中心", "Media library");
  useEffect(() => {
    document.title = (data?.title || tr("织光")) + " · " + title;
  }, [data?.title, title]);
  return (
    <>
      <header className="deskHeader matHeader">
        <ProjectHeading
          project={project}
          data={data}
          view="materials"
          title={title}
        />
        <nav>
          <a href={base}>{tr("← 项目空间")}</a>
          <a href={base + "&view=overview"}>
            {say("分镜总览", "Shot overview")}
          </a>
          <a href={base + "&view=media"}>
            {say("转码与存储", "Transcoding & storage")}
          </a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="materials">
        {error ? (
          <div className="empty" role="alert">
            <p>{error.message}</p>
            <button onClick={() => void refetch()}>{tr("重新加载")}</button>
          </div>
        ) : data ? (
          <Browser
            key={project}
            data={data}
            project={project}
            pending={isFetching}
            refresh={() => void refetch()}
          />
        ) : (
          <p className="empty">{tr("载入中…")}</p>
        )}
      </main>
    </>
  );
}

function Browser({
  data,
  project,
  pending,
  refresh,
}: {
  data: MaterialsData;
  project: string;
  pending: boolean;
  refresh: () => void;
}) {
  const { user } = useAccess(project);
  // Keep private names and search terms out of URLs; restore the same account's
  // position when coming back from an episode or an asset.
  const [saved] = useState(() => {
    const entry = history.state?.materials;
    return entry?.account === user.id && entry?.project === project
      ? (entry as { filter: Filter; page: number; list: boolean; top: number })
      : undefined;
  });
  const [filter, setFilter] = useState<Filter>(() => {
    const params = new URLSearchParams(location.search);
    return (
      saved?.filter || {
        ...clear,
        episode: params.get("episode") || "",
        shot: params.get("shot") || "",
      }
    );
  });
  const [index, setIndex] = useState(saved?.page || 0);
  const [list, setList] = useState(saved?.list || false);
  const [selected, open] = useState<string | null>(null);
  const top = useRef<HTMLDivElement>(null);
  const { items, episodes, shots } = data;
  const { shot, episode, source, kind, search } = filter;
  const shotMap = new Map(shots.map((s) => [s.id, s]));
  const episodeMap = new Map(episodes.map((e) => [e.id, e]));
  function ep(id: string | null) {
    const e = id && episodeMap.get(id);
    return e ? episodeLabel(e.number) : "";
  }
  function links(item: Item) {
    const ids = item.shots || (item.shot ? [item.shot] : []);
    return ids.map((id) => shotMap.get(id)).filter((s): s is ShotLink => !!s);
  }
  const focus = shotMap.get(shot);
  const term = search.trim().toLowerCase();
  const counts: Record<Filter["kind"], number> = {
    "": 0,
    image: 0,
    video: 0,
    audio: 0,
    workflow: 0,
    document: 0,
  };
  const results = items.filter((item) => {
    if (source && item.source !== source) return false;
    if (shot && item.shot !== shot && !item.shots?.includes(shot)) return false;
    if (
      episode &&
      item.board !== episode &&
      !links(item).some((s) => s.board === episode)
    )
      return false;
    if (
      term &&
      ![
        item.name,
        item.code,
        item.label,
        detail(item),
        ep(item.board),
        item.board && episodeMap.get(item.board)?.title,
        item.review && tr(item.review),
        ...links(item).map((s) => s.code),
      ]
        .join(" ")
        .toLowerCase()
        .includes(term)
    )
      return false;
    counts[""]++;
    counts[item.kind]++;
    return !kind || item.kind === kind;
  });
  const pages = Math.ceil(results.length / pageSize);
  const page = Math.min(index, Math.max(0, pages - 1));
  const first = page * pageSize;
  const visible = results.slice(first, first + pageSize);
  const active = selected ? results.findIndex((m) => m.id === selected) : -1;
  const filtered = !!(term || episode || kind || source || shot);
  function refine(patch: Partial<Filter>) {
    const next = { ...filter, ...patch };
    setFilter(next);
    setIndex(0);
    if (next.shot !== shot || next.episode !== episode) {
      const url = new URL(location.href);
      for (const key of ["shot", "episode"] as const) {
        if (next[key]) url.searchParams.set(key, next[key]);
        else url.searchParams.delete(key);
      }
      history.replaceState(null, "", url);
    }
  }
  function turn(next: number) {
    setIndex(next);
    if (top.current && top.current.getBoundingClientRect().top < 0)
      top.current.scrollIntoView({ block: "start" });
  }
  useLayoutEffect(() => {
    if (saved?.top) window.scrollTo(0, saved.top);
  }, [saved]);
  useEffect(() => {
    const save = () =>
      history.replaceState(
        {
          materials: {
            project,
            account: user.id,
            filter,
            page,
            list,
            top: scrollY,
          },
        },
        "",
      );
    window.addEventListener("pagehide", save);
    return () => window.removeEventListener("pagehide", save);
  }, [user.id, project, filter, page, list]);

  function pagination() {
    return (
      pages > 1 && (
        <nav className="matPager" aria-label={say("素材翻页", "File pages")}>
          <button
            aria-label={tr("上一页")}
            disabled={!page}
            onClick={() => turn(page - 1)}
          >
            <Icon name="back" />
          </button>
          <select
            value={page}
            aria-label={say("跳至页码", "Go to page")}
            onChange={(e) => turn(Number(e.target.value))}
          >
            {Array.from({ length: pages }, (_, i) => (
              <option key={i} value={i}>
                {i + 1} / {pages}
              </option>
            ))}
          </select>
          <button
            aria-label={tr("下一页")}
            disabled={page + 1 >= pages}
            onClick={() => turn(page + 1)}
          >
            <Icon name="back" />
          </button>
        </nav>
      )
    );
  }

  return (
    <>
      <div className="matScope row">
        <div>
          <span>
            {say("全项目", "Project total")}{" "}
            <strong>{quantity(items.length, "份")}</strong>
          </span>
          {data.archived && <small>{tr("已归档")}</small>}
        </div>
        <div>
          <button className="plain" disabled={pending} onClick={refresh}>
            {tr("刷新")}
          </button>
          <MaterialUpload
            project={project}
            data={data}
            shot={focus?.id}
            onDone={() => {
              refine({ ...clear, source: "supplement" });
              refresh();
            }}
          />
        </div>
      </div>
      <div
        className="matKinds"
        role="group"
        aria-label={say("素材类型", "File type")}
      >
        {kinds.map((k) => (
          <button
            key={k}
            aria-label={kindName(k)}
            aria-pressed={kind === k}
            onClick={() => refine({ kind: k })}
          >
            <Glyph name={k || "grid"} />
            <span>{kindName(k)}</span>
            <b>{counts[k]}</b>
          </button>
        ))}
      </div>
      <div className="matFilters">
        <label className="matQuery">
          <Glyph name="search" />
          <input
            type="search"
            aria-label={say("搜索素材", "Search media")}
            value={search}
            placeholder={say(
              "搜索文件名、镜号或资产名",
              "Search by filename, shot or asset",
            )}
            onChange={(e) => refine({ search: e.target.value })}
          />
        </label>
        <select
          value={episode}
          aria-label={tr("分集")}
          onChange={(e) => refine({ episode: e.target.value, shot: "" })}
        >
          <option value="">{tr("全部分集")}</option>
          {episodes.map((e) => (
            <option key={e.id} value={e.id}>
              {episodeLabel(e.number)} · {e.title}
            </option>
          ))}
          {episode && !episodeMap.has(episode) && (
            <option value={episode}>
              {say("该分集已不可用", "Episode unavailable")}
            </option>
          )}
        </select>
        <select
          value={source}
          aria-label={say("来源", "Source")}
          onChange={(e) =>
            refine({ source: e.target.value as Filter["source"] })
          }
        >
          <option value="">{say("全部来源", "All sources")}</option>
          {sources.map((s) => (
            <option key={s} value={s}>
              {sourceName(s)}
            </option>
          ))}
        </select>
        <button disabled={!filtered && !search} onClick={() => refine(clear)}>
          {tr("重置筛选")}
        </button>
      </div>
      <div className="matTools row" ref={top}>
        <div role="status">
          {shot && (
            <button
              className="matFocus"
              aria-label={say("清除单镜筛选", "Clear shot filter")}
              onClick={() => refine({ shot: "" })}
            >
              {focus
                ? ep(focus.board) + " · " + focus.code
                : say("镜头已不可用", "Shot unavailable")}{" "}
              <span>×</span>
            </button>
          )}
          <b>
            {filtered
              ? say("筛选结果", "Matches")
              : say("全部素材", "All files")}
          </b>
          <span>
            {visible.length > 0 &&
              first + 1 + "–" + (first + visible.length) + " / "}
            {quantity(results.length, "份")}
          </span>
        </div>
        <div className="matModes">
          {pagination()}
          <div>
            {[false, true].map((rows) => {
              const name = rows
                ? say("列表视图", "List view")
                : say("网格视图", "Grid view");
              return (
                <button
                  key={String(rows)}
                  aria-label={name}
                  title={name}
                  aria-pressed={rows === list}
                  onClick={() => setList(rows)}
                >
                  <Glyph name={rows ? "list" : "grid"} />
                </button>
              );
            })}
          </div>
        </div>
      </div>
      {!visible.length && (
        <div className="empty matEmpty">
          <Icon name="versions" />
          <p>
            {filtered
              ? say("没有符合这些条件的素材。", "No files match these filters.")
              : say("项目里还没有素材。", "No files in this project yet.")}
          </p>
          {filtered ? (
            <button onClick={() => refine(clear)}>
              {say("查看全部素材", "Show all files")}
            </button>
          ) : (
            <a href={homeUrl(project)}>{tr("返回项目空间")}</a>
          )}
        </div>
      )}
      <div className={list ? "matList" : "matGrid"}>
        {visible.map((item) => {
          const connected = links(item);
          const scope = [
            ep(item.board),
            item.source === "reference" &&
              connected.length === 1 &&
              connected[0].code,
            item.code,
            connected.length > 1 && quantity(connected.length, "镜"),
          ]
            .filter(Boolean)
            .join(" · ");
          return (
            <button
              className="matItem"
              key={item.id}
              onClick={() => open(item.id)}
              title={item.name}
              aria-label={say("预览 ", "Preview ") + item.name}
              aria-haspopup="dialog"
            >
              <Thumb item={item} />
              <span className="matTitle">
                <b dir="auto">{item.name}</b>
                <small>
                  {scope ||
                    (item.label
                      ? sourceName(item.source)
                      : say("项目级文件", "Project file"))}
                </small>
              </span>
              <span className="matSummary">
                <span>{detail(item)}</span>
                {item.review ? (
                  <small>{tr(item.review)}</small>
                ) : item.active ? (
                  <small>{tr("已采用")}</small>
                ) : null}
              </span>
              <small className="matSize">{fileSize(item.size) || "—"}</small>
            </button>
          );
        })}
      </div>
      {pages > 1 && <div className="matBottom">{pagination()}</div>}
      {active >= 0 && (
        <Viewer
          item={results[active]}
          project={project}
          linked={links(results[active])}
          episode={ep}
          close={() => open(null)}
          index={active}
          count={results.length}
          go={(n) => open(results[n].id)}
        />
      )}
    </>
  );
}
