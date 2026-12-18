import { useState, useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { homeUrl, read, requestId, reviewUrl, write } from "./api";
import { episodeLabel, locale, quantity, tr } from "./i18n";
import { UserMenu } from "./Identity";
import { Icon } from "./Navigation";
import { Modal, useSave } from "./ui";
import "./releases.css";

type Audio = "required" | "optional" | "separate";
const audioLabels = {
  required: "必须有声音（原声或独立音频）",
  optional: "允许静音",
  separate: "必须有独立音频",
} as const;
type Summary = {
  id: string;
  code: string;
  board: string;
  episode: number;
  title: string;
  signer: string;
  issued: string;
  count: number;
  digest: string;
  base_id: string | null;
  base_code: string | null;
  voided: boolean;
  received: boolean;
  receivers: number;
  invalid: boolean;
};
type Catalog = {
  title: string;
  archived: boolean;
  admin: boolean;
  can_sign: boolean;
  can_receive: boolean;
  episodes: {
    board: string;
    number: number;
    title: string;
    required: number;
  }[];
  releases: Summary[];
};
type Source = {
  asset_id: string;
  version_id: string;
  number: number;
  filename: string;
  size: number;
  sha256: string;
  format: string;
  codec: string;
  width?: number;
  height?: number;
  fps?: string;
  time_base?: string;
  duration_ms: number;
  audio_tracks: number;
};
type Shot = {
  shot_id: string;
  code: string;
  scene: string;
  order: number;
  frames: number;
  timeline_in: number;
  timeline_out_exclusive: number;
  source_out_exclusive?: number;
  fps: number;
  video: Source | null;
  audio: Source | null;
  errors: string[];
};
type Changes = {
  added: string[];
  removed: string[];
  changed: string[];
  metadata: string[];
  unchanged: number;
  files: string[];
};
type Manifest = { rows: Shot[]; delta: Changes; base_code: string | null };
type Preview = Manifest & { code: string; errors: string[]; token: string };
type Release = Manifest &
  Summary & {
    audio: Audio;
    reason: string;
    receipts: { by: string; created: string }[];
    events: { action: string; by: string; created: string; reason: string }[];
    warnings: string[];
  };
type Context = {
  project: string;
  catalog: Catalog;
  path: string;
  refresh: () => void;
};
const when = (date: string) =>
  new Date(date).toLocaleString(locale(), {
    dateStyle: "medium",
    timeStyle: "short",
  });
const message = (s: string) => s.split(" · ").map(tr).join(" · ");
function bytes(n: number) {
  const unit = n > 0 ? Math.min(Math.floor(Math.log2(n) / 10), 4) : 0;
  return (
    (n / 1024 ** unit).toLocaleString(locale(), { maximumFractionDigits: 1 }) +
    " " +
    ["B", "KiB", "MiB", "GiB", "TiB"][unit]
  );
}
function status(item: Summary) {
  if (item.voided) return tr("已废止");
  if (item.invalid) return tr("需核查");
  return tr(item.receivers ? "已签收" : "已签发");
}
function Totals({ rows }: { rows: Shot[] }) {
  const seconds = rows.reduce((n, row) => n + row.frames / row.fps, 0);
  const total = rows.reduce(
    (n, row) => n + (row.video?.size || 0) + (row.audio?.size || 0),
    0,
  );
  return (
    <div className="releaseTotals">
      <b>{quantity(rows.length, "镜")}</b>
      <span>{seconds.toFixed(2)} s</span>
      <span>{bytes(total)}</span>
    </div>
  );
}

function Confirm({
  title,
  label,
  description,
  reasonLabel,
  cancel,
  send,
  danger = false,
}: {
  title: string;
  label: string;
  description: string;
  reasonLabel?: string;
  cancel: () => void;
  send: (reason: string) => Promise<void>;
  danger?: boolean;
}) {
  const { busy, error, run } = useSave();
  const [reason, type] = useState("");
  return (
    <Modal title={title} busy={busy} close={cancel}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run(() => send(reason.trim()));
        }}
      >
        <div className="teamBody">
          <p>{description}</p>
          {reasonLabel && (
            <label>
              {reasonLabel}
              <textarea
                autoFocus
                required
                maxLength={500}
                rows={3}
                disabled={busy}
                value={reason}
                onChange={(e) => type(e.target.value)}
              />
            </label>
          )}
        </div>
        <footer>
          {error && <p role="alert">{message(error)}</p>}
          <div className="row">
            <button type="button" disabled={busy} onClick={cancel}>
              {tr("取消")}
            </button>
            <button
              className={danger ? "releaseDanger" : "primary"}
              disabled={busy || (!!reasonLabel && !reason.trim())}
            >
              {busy ? tr("处理中…") : label}
            </button>
          </div>
        </footer>
      </form>
    </Modal>
  );
}

const changeNames = {
  added: "新增镜头",
  changed: "替换原件",
  removed: "移除镜头",
  metadata: "仅清单变更",
};
function Delta({ diff, base }: { diff: Changes; base: string }) {
  return (
    <section className="releaseDelta">
      <div className="releaseLine">
        <h3>
          {tr("相对批次")} {base}
        </h3>
        <small>
          {tr("需更新文件")} {diff.files.length}　·　{tr("未变镜头")}{" "}
          {diff.unchanged}
        </small>
      </div>
      <dl>
        {(Object.keys(changeNames) as (keyof typeof changeNames)[]).map(
          (type) => (
            <div key={type}>
              <dt>
                {tr(changeNames[type])} <b>{diff[type].length}</b>
              </dt>
              <dd>{diff[type].join(" / ") || "—"}</dd>
            </div>
          ),
        )}
      </dl>
      <small>
        {tr(
          "差量包只含新增和替换的原件。移除、改名和镜序变更请按最新清单处理。",
        )}
      </small>
    </section>
  );
}

function SourceInfo({
  file,
  label,
  path,
  updated,
}: {
  file: Source;
  label: string;
  path?: string;
  updated: boolean;
}) {
  return (
    <section className="releaseSource">
      <div className="releaseLine">
        <b>
          {label} V{file.number}　{file.filename}
        </b>
        {updated && <small>{tr("包含在差量包中")}</small>}
        {path && (
          <a href={path + "/files/" + file.asset_id} download>
            {tr("下载原件")} ↓
          </a>
        )}
      </div>
      <p>
        {[
          file.format,
          file.codec,
          file.width && file.height ? file.width + " × " + file.height : "",
          file.fps ? file.fps + " fps" : "",
          file.time_base ? tr("时间基") + " " + file.time_base : "",
          (file.duration_ms / 1000).toFixed(3) + " s",
          bytes(file.size),
          tr("音轨数") + " " + file.audio_tracks,
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      <small>
        {tr("版本标识")}　{file.version_id}
      </small>
      <small>
        {tr("文件标识")}　{file.asset_id}
      </small>
      <code>SHA-256　{file.sha256}</code>
    </section>
  );
}

function Shots({
  project,
  manifest,
  path,
}: {
  project: string;
  manifest: Manifest;
  path?: string;
}) {
  const { rows, delta, base_code } = manifest;
  const [query, search] = useState("");
  const [gaps, onlyGaps] = useState(false);
  const missing = rows.filter((row) => row.errors.length > 0);
  const shown = (gaps && missing.length ? missing : rows).filter((row) =>
    [row.code, row.scene, row.video?.filename, row.audio?.filename]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  const files = new Set(base_code ? delta.files : []);
  return (
    <>
      {base_code && <Delta diff={delta} base={base_code} />}
      <section className="releaseShots">
        <div className="releaseLine">
          <h3>
            {tr("镜头清单")}{" "}
            <small>
              {shown.length} / {rows.length}
            </small>
          </h3>
          {!!missing.length && (
            <button aria-pressed={gaps} onClick={() => onlyGaps(!gaps)}>
              {tr("只看异常")} · {missing.length}
            </button>
          )}
          <input
            type="search"
            aria-label={tr("搜索镜号、场次或文件")}
            placeholder={tr("搜索镜号、场次或文件")}
            value={query}
            onChange={(e) => search(e.target.value)}
          />
        </div>
        <div className="releaseGrid">
          <div className="releaseCols" aria-hidden="true">
            <span>{tr("镜序与镜号")}</span>
            <span>{tr("净帧")}</span>
            <span>{tr("画面版本")}</span>
            <span>{tr("音频")}</span>
            <span>{tr("清单状态")}</span>
          </div>
          {shown.map((row) => {
            const { video, audio } = row;
            return (
              <details key={row.shot_id}>
                <summary>
                  <span className="releaseCols">
                    <strong>
                      <Icon name="down" />
                      <small>{String(row.order).padStart(3, "0")}</small>{" "}
                      {row.code}
                    </strong>
                    <span>
                      {row.frames} f <small>· {row.fps} fps</small>
                    </span>
                    <span>
                      {video ? "V" + video.number + " · " + video.format : "—"}
                    </span>
                    <span>
                      {audio
                        ? tr("独立音频") + " V" + audio.number
                        : tr(video?.audio_tracks ? "原声" : "无音频")}
                    </span>
                    <span
                      className={row.errors.length ? "warn" : "releasePass"}
                    >
                      {tr(row.errors.length ? "需处理" : "齐备")}
                    </span>
                  </span>
                  {!!row.errors.length && (
                    <span className="releaseErrors">
                      {row.errors.map(message).join(" · ")}
                    </span>
                  )}
                </summary>
                <div className="releaseFiles">
                  <div className="releaseLine">
                    <small>
                      {tr("场次")} {row.scene}　·　{row.shot_id}
                    </small>
                    <a
                      href={reviewUrl(project, row.shot_id, video?.version_id)}
                    >
                      {tr("回片审核")} ↗
                    </a>
                  </div>
                  <small>
                    {tr("时间线帧")} [{row.timeline_in},{" "}
                    {row.timeline_out_exclusive})
                    {row.source_out_exclusive != null &&
                      " · " +
                        tr("源视频帧") +
                        " [0, " +
                        row.source_out_exclusive +
                        ")"}
                    {" · "}
                    {tr("含入帧，不含出帧")}
                  </small>
                  {video && (
                    <SourceInfo
                      label={tr("视频")}
                      file={video}
                      path={path}
                      updated={files.has(video.asset_id)}
                    />
                  )}
                  {audio && (
                    <SourceInfo
                      label={tr("音频")}
                      file={audio}
                      path={path}
                      updated={files.has(audio.asset_id)}
                    />
                  )}
                </div>
              </details>
            );
          })}
          {!shown.length && (
            <p className="releaseEmpty">{tr("当前范围暂无记录")}</p>
          )}
        </div>
      </section>
    </>
  );
}
function Draft({
  context,
  initial,
  issued,
}: {
  context: Context;
  initial: string;
  issued: (item: Summary) => void;
}) {
  const { project, path, catalog } = context;
  const { episodes, releases, admin, can_sign } = catalog;
  const [board, pickBoard] = useState(
    episodes.find((ep) => ep.board === initial)?.board || episodes[0]?.board,
  );
  const [audio, pickAudio] = useState<Audio>("required");
  const [base, pickBase] = useState<string>();
  const [preview, show] = useState<
    Preview & { request_id: string; base_id: string | null }
  >();
  const [dialog, confirm] = useState(false);
  const { busy, error, run } = useSave();
  const episode = episodes.find((ep) => ep.board === board);
  const previous = releases.filter(
    (r) => r.board === board && !r.voided && !r.invalid,
  );
  const baseId = base ?? previous[0]?.id ?? "";
  const baseline = !baseId || previous.some((row) => row.id === baseId);
  if (catalog.archived || !episode)
    return <p className="releaseEmpty">{tr("请先创建或恢复可用的分集。")}</p>;
  const ready =
    preview &&
    preview.rows.length > 0 &&
    !preview.errors.length &&
    preview.rows.every((r) => !r.errors.length);
  function check() {
    show(undefined);
    const base_id = baseId || null;
    pickBase(baseId);
    run(async () => {
      const draft = await write<Preview>(
        path + "/preview",
        { board, audio, base_id },
        "POST",
      );
      show({ ...draft, request_id: requestId(), base_id });
    });
  }
  return (
    <>
      <section className="releaseHero">
        <div className="releaseLine">
          <h2>{tr("签发预检")}</h2>
          <a
            href={
              homeUrl(project) +
              "&view=schedule&episode=" +
              encodeURIComponent(board)
            }
          >
            {tr("调整必交范围")} ↗
          </a>
        </div>
        <p>
          {tr(
            "按当前镜序检查必交镜头的画面、音频和原件。确认签发后，工作区换版不会改动这份清单。",
          )}
        </p>
        <div className="releaseControls">
          <label>
            {tr("交付分集")}
            <select
              value={board}
              disabled={busy}
              onChange={(e) => {
                show(undefined);
                pickBoard(e.target.value);
                pickBase(undefined);
              }}
            >
              {episodes.map((ep) => (
                <option key={ep.board} value={ep.board}>
                  {episodeLabel(ep.number)} · {ep.title} ·{" "}
                  {quantity(ep.required, "镜")}
                </option>
              ))}
            </select>
          </label>
          <label>
            {tr("音频要求")}
            <select
              value={audio}
              disabled={busy}
              onChange={(e) => {
                show(undefined);
                pickAudio(e.target.value as Audio);
              }}
            >
              {(Object.keys(audioLabels) as Audio[]).map((a) => (
                <option key={a} value={a}>
                  {tr(audioLabels[a])}
                </option>
              ))}
            </select>
          </label>
          <label>
            {tr("差量基准")}
            <select
              value={baseId}
              disabled={busy}
              onChange={(e) => {
                show(undefined);
                pickBase(e.target.value);
              }}
            >
              <option value="">{tr("全量交付")}</option>
              {!baseline && (
                <option value={baseId} disabled>
                  {tr("基准已失效")}
                </option>
              )}
              {previous.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.code} · {when(item.issued)}
                </option>
              ))}
            </select>
          </label>
          <button
            className={ready ? "" : "primary"}
            disabled={busy || !baseline}
            onClick={check}
          >
            {tr(busy ? "正在校验原件…" : preview ? "重新预检" : "预检交付清单")}
          </button>
        </div>
        {error && <p role="alert">{message(error)}</p>}
        {!can_sign && (
          <p className="sub">{tr("预检后请由获授权的制片签发。")}</p>
        )}
      </section>
      {preview && (
        <>
          <div className="releaseLine releaseResult" role="status">
            <div>
              <b className={ready ? "releasePass" : "warn"}>
                {tr(ready ? "预检通过" : "请处理异常后重新预检")}
              </b>
              <Totals rows={preview.rows} />
            </div>
            {can_sign && (
              <button
                className="primary"
                disabled={!ready || !baseline}
                onClick={() => confirm(true)}
              >
                <Icon name="lock" />
                {tr("签发批次")}
              </button>
            )}
          </div>
          {preview.errors.length > 0 && (
            <div className="releaseWarnings" role="alert">
              {preview.errors.map((e, i) => (
                <p key={i}>{message(e)}</p>
              ))}
            </div>
          )}
          <Shots project={project} manifest={preview} />
          {dialog && (
            <Confirm
              title={
                tr("签发批次") +
                " " +
                preview.code +
                " · " +
                episodeLabel(episode.number)
              }
              label={tr("确认签发")}
              description={[
                episode.title +
                  " · " +
                  quantity(preview.rows.length, "镜") +
                  " · " +
                  tr(audioLabels[audio]),
                preview.base_code
                  ? tr("差量基准") + " " + preview.base_code
                  : tr("全量交付"),
                tr(
                  "将按本次预检结果锁定版本和文件摘要。后续变更需要另发批次。",
                ),
              ].join("\n")}
              reasonLabel={admin ? tr("管理员应急签发原因") : undefined}
              cancel={() => confirm(false)}
              send={async (reason) => {
                const result = await write<Summary>(
                  path,
                  {
                    board,
                    audio,
                    base_id: preview.base_id,
                    token: preview.token,
                    reason,
                    request_id: preview.request_id,
                  },
                  "POST",
                );
                issued(result);
              }}
            />
          )}
        </>
      )}
    </>
  );
}

function History({ item }: { item: Release }) {
  return (
    <details className="releaseHistory">
      <summary>
        {tr("签收记录")} · {item.receipts.length}　/　{tr("操作记录")} ·{" "}
        {item.events.length}
      </summary>
      <section>
        <h3>{tr("签收记录")}</h3>
        {!item.receipts.length && <small>{tr("暂无签收")}</small>}
        {item.receipts.map((r, i) => (
          <p key={i}>
            <small>{when(r.created)}</small> {r.by}
          </p>
        ))}
      </section>
      <section>
        <h3>{tr("操作记录")}</h3>
        {item.events.map((e, i) => (
          <p key={i}>
            <small>{when(e.created)}</small> {e.by} · {tr(e.action)}
            {e.reason && " · " + e.reason}
          </p>
        ))}
      </section>
    </details>
  );
}
function Published({ context, id }: { context: Context; id: string }) {
  const { catalog, path, project, refresh } = context;
  const { can_sign, can_receive, archived } = catalog;
  const endpoint = path + "/" + encodeURIComponent(id);
  const download = "/api/v1" + endpoint;
  const {
    data: item,
    error,
    refetch,
  } = useQuery({
    queryKey: ["release", project, id],
    queryFn: () => read<Release>(endpoint),
    retry: false,
    refetchInterval: 20000,
  });
  const [dialog, confirm] = useState<"void" | "receive">();
  const [result, report] = useState<{ ok: boolean; errors: string[] }>();
  const verify = useSave();
  if (!item)
    return (
      <p className="releaseEmpty" role="status">
        {error?.message || tr("载入中…")}
      </p>
    );
  const current =
    !item.voided && !item.invalid && !error && result?.ok !== false;
  const returned = item.events.some(
    (event) => event.action === "签发原片已退回",
  );
  const useDelta = current && !!item.base_id;
  function update() {
    refresh();
    void refetch();
  }
  return (
    <>
      <section className="releaseHero">
        <div className="releaseLine">
          <h2>
            <b>{item.code}</b>　{episodeLabel(item.episode)} · {item.title}
          </h2>
          <strong className={current ? "releasePass" : "warn"}>
            {status(item)}
          </strong>
        </div>
        <p>
          {tr("签发人")} {item.signer} · {when(item.issued)}　/　
          {tr(audioLabels[item.audio])}
        </p>
        {item.reason && (
          <p>
            {tr("管理员应急签发原因")} · {item.reason}
          </p>
        )}
        <div className="releaseLine">
          <Totals rows={item.rows} />
          <nav>
            <a href={download + "/manifest.json"} download>
              {tr("清单")} JSON ↓
            </a>
            <a href={download + "/manifest.csv"} download>
              CSV ↓
            </a>
            {current && (
              <a
                className={useDelta ? "" : "primary"}
                href={download + "/package.zip"}
                download
              >
                {tr("下载完整包")} ↓
              </a>
            )}
            {useDelta && (
              <a
                className="primary"
                href={download + "/package.zip?delta=true"}
                download
              >
                {tr("下载差量包")} ↓
              </a>
            )}
          </nav>
        </div>
        <code>SHA-256　{item.digest}</code>
      </section>
      {error && <p role="alert">{error.message}</p>}
      {!item.voided && !returned && item.invalid && (
        <p role="alert">{tr("此批次已暂停交付。请核查异常并重新校验。")}</p>
      )}
      {item.warnings.length > 0 && (
        <div role="alert" className="releaseWarnings">
          {item.warnings.map((w, i) => (
            <p key={i}>{message(w)}</p>
          ))}
        </div>
      )}
      <div className="releaseLine releaseActions">
        {item.voided ? (
          <strong className="warn">{tr("已废止，仅保留清单和历史。")}</strong>
        ) : (
          <>
            {can_receive && !archived && !returned && (
              <button
                disabled={verify.busy}
                onClick={() =>
                  verify.run(async () => {
                    report(undefined);
                    const result = await write<{
                      ok: boolean;
                      errors: string[];
                    }>(endpoint + "/verify", {}, "POST");
                    report(result);
                    update();
                  })
                }
              >
                {tr(verify.busy ? "正在校验原件…" : "校验原件")}
              </button>
            )}
            {item.received && <b className="releasePass">{tr("本人已签收")}</b>}
            {can_receive && !archived && !item.received && (
              <button
                disabled={verify.busy || !current}
                onClick={() => confirm("receive")}
              >
                {tr("签收批次")}
              </button>
            )}
            {can_sign && !archived && (
              <button
                className="plain warn"
                disabled={verify.busy}
                onClick={() => confirm("void")}
              >
                {tr("废止批次")}
              </button>
            )}
          </>
        )}
      </div>
      {verify.error && <p role="alert">{message(verify.error)}</p>}
      {result &&
        !item.voided &&
        (result.ok ? (
          current && (
            <p role="status" className="releasePass">
              {tr("原件校验通过")}
            </p>
          )
        ) : (
          <div className="releaseWarnings" role="alert">
            <b>{tr("原件校验失败")}</b>
            {result.errors.map((w, i) => (
              <p key={i}>{message(w)}</p>
            ))}
          </div>
        ))}
      <History item={item} />
      <Shots
        project={project}
        manifest={item}
        path={current ? download : undefined}
      />
      {dialog && (
        <Confirm
          title={
            item.code + " · " + tr(dialog === "void" ? "废止批次" : "签收批次")
          }
          danger={dialog === "void"}
          label={tr(dialog === "void" ? "确认废止" : "确认签收")}
          description={tr(
            dialog === "void"
              ? "将停止此批次的下载与签收，通知已有签收人，并保留操作记录。"
              : "请确认已收到这份清单和对应原件。系统将重新校验原件并记录签收人和时间。",
          )}
          reasonLabel={dialog === "void" ? tr("废止原因") : undefined}
          cancel={() => confirm(undefined)}
          send={async (reason) => {
            try {
              await write(
                endpoint + "/" + dialog,
                dialog === "void" ? { reason } : { digest: item.digest },
                "POST",
              );
              confirm(undefined);
            } finally {
              update();
            }
          }}
        />
      )}
    </>
  );
}

export function Releases({ project }: { project: string }) {
  const path = "/projects/" + encodeURIComponent(project) + "/releases";
  const { data, error, refetch, isFetching } = useQuery({
    queryKey: ["releases", project],
    queryFn: () => read<Catalog>(path),
    retry: false,
    refetchInterval: 20000,
  });
  const params = new URLSearchParams(location.search);
  const [selection, select] = useState<string | null>(params.get("release"));
  const [board, pick] = useState(params.get("episode") || "");
  const initial =
    selection ??
    data?.releases.find((item) => !board || item.board === board)?.id;
  const cache = useQueryClient();
  useEffect(() => {
    if (selection === null && data) select(initial || "");
  }, [data, initial, selection]);
  if (!data)
    return (
      <main className="status">
        {error?.message || tr("载入中…")}{" "}
        <a href={homeUrl(project)}>{tr("返回项目空间")}</a>
      </main>
    );
  const refresh = () => void refetch();
  const context = { project, path, catalog: data, refresh };
  function open(id: string, episode: string) {
    select(id);
    pick(episode);
    const url = new URL(location.href);
    url.searchParams.delete("episode");
    if (id) url.searchParams.set("release", id);
    else {
      url.searchParams.set("release", "");
      if (episode) url.searchParams.set("episode", episode);
    }
    history.replaceState(null, "", url);
    window.scrollTo(0, 0);
  }
  const active = data.releases.find((r) => r.id === initial);
  const prepare = () =>
    open("", active?.board || board || data.episodes[0]?.board || "");
  return (
    <>
      <header className="deskHeader releaseHeader">
        <h1>
          {data.title} <span>{tr("交付中心")}</span>
        </h1>
        <nav>
          <a href={homeUrl(project)}>{tr("← 项目空间")}</a>
          <a href={reviewUrl(project)}>{tr("回片审核")}</a>
          <a href={homeUrl(project) + "&view=desk&tab=progress"}>
            {tr("生产进度")}
          </a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="teamPage releasePage">
        <section className="releaseRail" aria-label={tr("交付批次")}>
          <div className="releaseLine">
            <h3>
              {tr("交付批次")} <small>{data.releases.length}</small>
            </h3>
            <button
              className="plain"
              disabled={isFetching}
              onClick={() => {
                refresh();
                if (initial)
                  void cache.invalidateQueries({
                    queryKey: ["release", project, initial],
                  });
              }}
            >
              {tr("刷新")}
            </button>
          </div>
          {!data.archived && (
            <button
              className="releaseNew"
              aria-pressed={!initial}
              onClick={prepare}
            >
              <Icon name="plus" />
              {tr("新建交付清单")}
            </button>
          )}
          <div className="releaseList">
            {data.releases.map((item) => (
              <button
                key={item.id}
                aria-pressed={initial === item.id}
                onClick={() => open(item.id, item.board)}
              >
                <span className="releaseLine">
                  <b>{item.code}</b>
                  <small
                    className={
                      item.voided || item.invalid ? "warn" : "releasePass"
                    }
                  >
                    {status(item)}
                  </small>
                </span>
                <span>
                  {episodeLabel(item.episode)} · {quantity(item.count, "镜")}
                </span>
                <small>{when(item.issued)}</small>
              </button>
            ))}
          </div>
          {!data.releases.length && (
            <p className="sub">{tr("暂无已签发批次")}</p>
          )}
        </section>
        <div className="releaseMain">
          {error && <p role="alert">{error.message}</p>}
          {initial ? (
            <Published key={initial} context={context} id={initial} />
          ) : (
            <Draft
              context={context}
              initial={board}
              issued={(item) => {
                open(item.id, item.board);
                refresh();
              }}
            />
          )}
        </div>
      </main>
    </>
  );
}
