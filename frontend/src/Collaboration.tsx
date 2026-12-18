import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { assetUrl, homeUrl, read, reviewUrl, write } from "./api";
import { episodeLabel, locale, tr } from "./i18n";
import { UserMenu, useAccess } from "./Identity";
import { Icon } from "./Navigation";
import { Actions, Modal, useSave } from "./ui";
import { Ink } from "./Ink";
import type { Invitation, Item, Note } from "./Guest";
import "./collaboration.css";

type Share = Omit<Invitation, "items"> & {
  items: (Item & { asset_id?: string | null })[];
  created: string;
  status: "active" | "expired" | "revoked" | "invalid";
  by: string;
  reason: string;
};
type Choice = {
  id: string;
  code: string;
  episode: number;
};
type Video = Choice & {
  number: number;
  review: string;
  ready: boolean;
};
type Job = Choice & {
  title: string;
  revision: number;
  status: string;
  owner: string;
  refs: { id: string; name: string }[];
};
type Catalog = {
  enabled: boolean;
  title: string;
  can_publish: boolean;
  archived: boolean;
  shares: Share[];
  videos: Video[];
  tasks: Job[];
};
type Link = { id: string; token: string };
type Context = {
  project: string;
  path: string;
  created: (link: Link) => void;
  refresh: () => Promise<unknown>;
};
const labels = { client: "客户审片单", vendor: "外包任务包" };
const state = {
  active: "生效中",
  expired: "已过期",
  revoked: "已撤销",
  invalid: "已失效",
};
const shareStatus = (share: Share, catalog: Catalog) =>
  tr(
    share.status === "active" && !catalog.enabled
      ? "已暂停"
      : state[share.status],
  );
const when = (time: string) =>
  new Date(time).toLocaleString(locale(), {
    dateStyle: "medium",
    timeStyle: "short",
  });
const stamp = (ms: number) =>
  Math.floor(ms / 60000) +
  ":" +
  ((ms % 60000) / 1000).toFixed(3).padStart(6, "0");
const itemText = (item: Item) =>
  [
    episodeLabel(item.episode),
    item.code,
    item.title,
    item.number && "V" + item.number,
  ]
    .filter(Boolean)
    .join(" · ");
const shareRoot = (project: string) => homeUrl(project) + "&view=collaboration";

export function Collaboration({ project }: { project: string }) {
  const path = "/projects/" + project + "/shares";
  const { manage } = useAccess(project);
  const { data, error, isFetching, refetch } = useQuery({
    queryKey: ["shares", project],
    queryFn: () => read<Catalog>(path),
    enabled: manage,
    refetchInterval: 15000,
    retry: false,
  });
  const [active, choose] = useState<string | null>(() =>
    new URLSearchParams(location.search).get("share"),
  );
  const [secret, showSecret] = useState<Link | null>(null);
  const [filter, search] = useState("");
  const current =
    active === null
      ? data?.shares[0]
      : data?.shares.find((s) => s.id === active);
  function open(id: string) {
    choose(id);
    history.replaceState(
      null,
      "",
      shareRoot(project) + "&share=" + encodeURIComponent(id),
    );
    window.scrollTo(0, 0);
  }
  const ctx: Context = {
    project,
    path,
    refresh: () => refetch(),
    created: (link) => {
      open(link.id);
      showSecret(link);
      search("");
      void refetch();
    },
  };
  if (!manage || !data)
    return (
      <main className="status">
        {manage
          ? error?.message || tr("载入中…")
          : tr("仅制片和管理员可管理外部协作。")}{" "}
        <a href={homeUrl(project)}>{tr("返回项目空间")}</a>
      </main>
    );
  const matches = data.shares.filter((s) =>
    [s.recipient, s.title, tr(labels[s.kind]), shareStatus(s, data)]
      .join(" ")
      .toLowerCase()
      .includes(filter.trim().toLowerCase()),
  );
  return (
    <>
      <header className="deskHeader collabHead">
        <h1>
          {data.title} <span>{tr("外部协作")}</span>
        </h1>
        <nav>
          <a href={homeUrl(project)}>{tr("← 项目空间")}</a>
          <a href={reviewUrl(project)}>{tr("回片审核")}</a>
          <a href={homeUrl(project) + "&view=tasks"}>{tr("制作任务")}</a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="collabPage">
        <section className="collabRail" aria-label={tr("分享记录")}>
          <div className="row">
            <h3>
              {tr("分享记录")} <small>{data.shares.length}</small>
            </h3>
            <button
              className="plain"
              disabled={isFetching}
              onClick={() => void refetch()}
            >
              {tr("刷新")}
            </button>
          </div>
          {!data.archived && (
            <button
              type="button"
              className="collabNew"
              disabled={!data.enabled}
              aria-pressed={!current}
              onClick={() => open("")}
            >
              <Icon name="plus" />
              {tr("新建分享")}
            </button>
          )}
          {data.shares.length > 0 && (
            <input
              type="search"
              value={filter}
              onChange={(e) => search(e.target.value)}
              placeholder={tr("标题或收件人")}
              aria-label={tr("查找分享")}
            />
          )}
          <div className="collabList">
            {matches.map((s) => (
              <button
                key={s.id}
                aria-current={current === s}
                onClick={() => open(s.id)}
              >
                <span className="row">
                  <small>{tr(labels[s.kind])}</small>
                  <small
                    className={
                      data.enabled && s.status === "active" ? "shareMint" : ""
                    }
                  >
                    {shareStatus(s, data)}
                  </small>
                </span>
                <b>{s.title}</b>
                <small>
                  {s.recipient} · {tr("留言")} {s.notes.length}
                </small>
              </button>
            ))}
            {!matches.length && (
              <p className="sub">
                {tr(
                  data.shares.length
                    ? "没有符合条件的分享"
                    : "发布后可在这里查看反馈、改派或撤销访问。",
                )}
              </p>
            )}
          </div>
        </section>
        <div className="collabMain">
          {error && <p role="alert">{error.message}</p>}
          {!data.enabled && (
            <p className="shareCard" role="status">
              {tr("外部分享已暂停")}
            </p>
          )}
          {current ? (
            <Details key={current.id} ctx={ctx} item={current} catalog={data} />
          ) : active ? (
            <p role="status">
              {tr(isFetching ? "载入中…" : "分享记录不可用。")}
            </p>
          ) : data.archived ? (
            <p>{tr("项目已归档")}</p>
          ) : (
            data.enabled && <Composer catalog={data} ctx={ctx} />
          )}
        </div>
      </main>
      {secret && <LinkModal link={secret} close={() => showSecret(null)} />}
    </>
  );
}

function LinkModal({ link, close }: { link: Link; close: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [message, setMessage] = useState("");
  const url =
    location.origin +
    "/?guest=" +
    encodeURIComponent(link.id) +
    "#" +
    link.token;
  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setMessage("链接已复制");
    } catch {
      input.current?.select();
      setMessage("请手动复制选中的链接。");
    }
  }
  return (
    <Modal title={tr("分享已创建")} close={close}>
      <div className="shareDialog">
        <p>
          {tr(
            "完整链接只显示一次。持有链接的人均可访问，请单独发给指定收件人。",
          )}
        </p>
        <label>
          {tr("访客链接")}
          <input
            ref={input}
            readOnly
            value={url}
            autoFocus
            onFocus={(e) => e.target.select()}
          />
        </label>
        <div className="row">
          <a href={url} target="_blank" rel="noopener noreferrer">
            {tr("预览访客页 ↗")}
          </a>
          <button type="button" className="primary" onClick={() => void copy()}>
            <Icon name="link" />
            {tr("复制链接")}
          </button>
        </div>
        {message && <p role="status">{tr(message)}</p>}
      </div>
    </Modal>
  );
}

function Recipient({
  person,
  change,
  days,
  setDays,
}: {
  person: string;
  change: (value: string) => void;
  days: string;
  setDays: (n: string) => void;
}) {
  return (
    <>
      <label>
        {tr("收件人")}
        <input
          required
          value={person}
          maxLength={80}
          placeholder={tr("个人或团队名称")}
          onChange={(e) => change(e.target.value)}
        />
      </label>
      <label>
        {tr("有效期（天）")}
        <input
          type="number"
          min={1}
          max={30}
          required
          value={days}
          onChange={(e) => setDays(e.target.value)}
        />
      </label>
    </>
  );
}

function Composer({ ctx, catalog }: { ctx: Context; catalog: Catalog }) {
  const [kind, switchKind] = useState<Share["kind"]>(
    catalog.can_publish ? "client" : "vendor",
  );
  const client = kind === "client";
  const [title, setTitle] = useState("");
  const [person, change] = useState("");
  const [days, setDays] = useState("7");
  const [brief, explain] = useState("");
  const [allow, toggle] = useState(false);
  const [filter, search] = useState("");
  const [episode, pickEpisode] = useState("");
  const [selection, select] = useState<(Video | Job)[]>([]);
  const [refs, tick] = useState<Record<string, string[]>>({});
  const [only, setOnly] = useState(false);
  const [confirm, show] = useState(false);
  const { busy, error, run } = useSave();
  const choices = client ? catalog.videos : catalog.tasks;
  const episodes = [...new Set(choices.map((x) => x.episode))].sort(
    (a, b) => a - b,
  );
  const limit = client ? 50 : 30;
  const available = choices.some((c) => !("ready" in c) || c.ready);
  const selected = new Set(selection.map((x) => x.id));
  const visible = (only ? selection : choices).filter(
    (c) =>
      (!episode || String(c.episode) === episode) &&
      [
        c.code,
        ...("number" in c
          ? ["V" + c.number, tr(c.review)]
          : [c.title, c.owner]),
      ]
        .join(" ")
        .toLowerCase()
        .includes(filter.trim().toLowerCase()),
  );
  function choose(c: Video | Job) {
    if (selected.has(c.id)) {
      select(selection.filter((x) => x.id !== c.id));
      tick({ ...refs, [c.id]: [] });
      if (selection.length === 1) setOnly(false);
    } else if (selected.size < limit) select([...selection, c]);
  }
  const tasks = selection.flatMap((c) =>
    "revision" in c
      ? [{ id: c.id, revision: c.revision, refs: refs[c.id] || [] }]
      : [],
  );
  const referenceCount = tasks.reduce((n, t) => n + t.refs.length, 0);
  const payload = {
    kind,
    recipient: person.trim(),
    title: title.trim(),
    days: Number(days),
    brief: brief.trim(),
    comment: client && allow,
    download: !client && allow && referenceCount > 0,
    versions: client ? selection.map((c) => c.id) : [],
    tasks,
  };
  function create() {
    void run(async () =>
      ctx.created(await write<Link>(ctx.path, payload, "POST")),
    );
  }
  function clearFilters() {
    search("");
    pickEpisode("");
    setOnly(false);
  }
  return (
    <form
      className="shareComposer"
      onSubmit={(e) => {
        e.preventDefault();
        show(true);
      }}
    >
      <section className="shareCard">
        <h2>{tr("新建分享")}</h2>
        <div className="shareKinds">
          {(["client", "vendor"] as const).map((k) => (
            <button
              type="button"
              key={k}
              disabled={k === "client" && !catalog.can_publish}
              aria-pressed={kind === k}
              onClick={() => {
                if (k !== kind) {
                  switchKind(k);
                  select([]);
                  tick({});
                  toggle(false);
                  clearFilters();
                  explain("");
                  setTitle("");
                  change("");
                }
              }}
            >
              <Icon name={k === "client" ? "review" : "assign"} />
              <span>
                <b>{tr(labels[k])}</b>
                <small>
                  {tr(
                    k === "vendor"
                      ? "发放指定任务，收取回片"
                      : catalog.can_publish
                        ? "锁定版本，仅分享播放副本"
                        : "需要项目签发权限",
                  )}
                </small>
              </span>
            </button>
          ))}
        </div>
        <div className="shareFields">
          <label>
            {tr("分享标题")}
            <input
              required
              maxLength={100}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder={tr(client ? "如 第一集调色复核" : "如 夜景合成任务")}
            />
          </label>
          <Recipient
            person={person}
            change={change}
            days={days}
            setDays={setDays}
          />
        </div>
        <label>
          {tr("给收件人的说明")}
          <textarea
            rows={2}
            maxLength={2000}
            value={brief}
            placeholder={tr("选填。收件人会看到这段文字。")}
            onChange={(e) => explain(e.target.value)}
          />
        </label>
        <label className="shareTick">
          <input
            type="checkbox"
            checked={allow}
            onChange={(e) => toggle(e.target.checked)}
          />
          {tr(client ? "允许评论和画批" : "允许下载所选参考图")}
        </label>
      </section>
      <section className="shareScope">
        <div className="row">
          <h3>{tr(client ? "选择固定版本" : "选择任务与参考图")}</h3>
          <span className="shareMint">
            {tr("已选")} {selected.size} / {limit}
          </span>
        </div>
        {choices.length > 0 && (
          <div className="shareFilters">
            <select
              value={episode}
              aria-label={tr("分集")}
              onChange={(e) => pickEpisode(e.target.value)}
            >
              <option value="">{tr("全部分集")}</option>
              {episodes.map((n) => (
                <option key={n} value={n}>
                  {episodeLabel(n)}
                </option>
              ))}
            </select>
            <input
              type="search"
              aria-label={tr("筛选分享内容")}
              value={filter}
              placeholder={tr(client ? "查镜号或版本" : "查镜号、任务或负责人")}
              onChange={(e) => search(e.target.value)}
            />
            <button
              type="button"
              aria-pressed={only}
              disabled={!selected.size}
              onClick={() => {
                clearFilters();
                setOnly(!only);
              }}
            >
              {tr("只看已选")}
            </button>
          </div>
        )}
        {!available && (
          <p className="shareEmpty">
            {tr(
              client
                ? "暂无可播放副本。请先在媒体管理中选择「生成 HLS」。"
                : "暂无可发放的视频任务。请先创建视频任务并指定内部负责人。",
            )}{" "}
            <a
              href={
                homeUrl(ctx.project) + "&view=" + (client ? "media" : "tasks")
              }
            >
              {tr(client ? "媒体管理" : "制作任务")} ↗
            </a>
          </p>
        )}
        {available && (
          <div className="shareChoices">
            {visible.map((c) => {
              const checked = selected.has(c.id);
              const locked = "ready" in c && !c.ready;
              return (
                <div key={c.id} className="shareOption" data-selected={checked}>
                  <label className="shareChoice">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={!checked && (locked || selected.size === limit)}
                      onChange={() => choose(c)}
                    />
                    <span>
                      <small>{episodeLabel(c.episode)}</small>{" "}
                      <b>
                        {c.code} {"number" in c ? "· V" + c.number : ""}
                      </b>
                    </span>
                    <span>
                      {"title" in c ? c.title + " · " + c.owner : tr(c.review)}
                    </span>
                    <small>
                      {tr(
                        locked
                          ? "待生成播放副本"
                          : "status" in c
                            ? c.status
                            : "仅播放",
                      )}
                    </small>
                  </label>
                  {checked && "refs" in c && c.refs.length > 0 && (
                    <div className="shareRefs">
                      <small>{tr("附带参考图（默认不选）")}</small>
                      {c.refs.map((r) => {
                        const checkedRefs = refs[c.id] || [];
                        return (
                          <label key={r.id} className="shareTick">
                            <input
                              type="checkbox"
                              checked={checkedRefs.includes(r.id)}
                              onChange={(e) =>
                                tick({
                                  ...refs,
                                  [c.id]: e.target.checked
                                    ? [...checkedRefs, r.id]
                                    : checkedRefs.filter((id) => id !== r.id),
                                })
                              }
                            />
                            {r.name}
                          </label>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
            {!visible.length && (
              <p className="shareEmpty">
                {tr("当前范围暂无记录")}　
                <button className="plain" type="button" onClick={clearFilters}>
                  {tr("清除筛选")}
                </button>
              </p>
            )}
          </div>
        )}
      </section>
      <div className="row shareSubmit">
        <small>
          {tr(
            client
              ? "客户不可下载原片，也看不到内部意见。"
              : "只分享勾选的任务及参考图，不授予项目访问权。",
          )}
        </small>
        <button
          className="primary"
          disabled={busy || !selected.size || !person.trim() || !title.trim()}
        >
          <Icon name="lock" />
          {tr("核对分享")}
        </button>
      </div>
      {confirm && (
        <Modal title={tr("核对分享")} busy={busy} close={() => show(false)}>
          <div className="shareDialog">
            <strong>{payload.title}</strong>
            <p>
              {payload.recipient} · {payload.days} {tr("天")} ·{" "}
              {tr(client ? (allow ? "可评论" : "仅观看") : "可交片")}
            </p>
            {!client && (
              <p>
                {tr("参考图")} {referenceCount} ·{" "}
                {tr(payload.download ? "可下载" : "不可下载")}
              </p>
            )}
            {payload.brief && <p className="shareText">{payload.brief}</p>}
            <div className="shareCheck">
              {selection.map((c) => (
                <div key={c.id}>
                  {episodeLabel(c.episode)} · {c.code} ·{" "}
                  {"number" in c ? "V" + c.number : c.title}
                  {"refs" in c &&
                    c.refs
                      .filter((r) => refs[c.id]?.includes(r.id))
                      .map((r) => <small key={r.id}>　{r.name}</small>)}
                </div>
              ))}
            </div>
            <small>
              {tr("发布后内容与权限固定。如需调整，请撤销后重新分享。")}
            </small>
          </div>
          <footer>
            {error && <p role="alert">{tr(error)}</p>}
            <div className="row">
              <button type="button" disabled={busy} onClick={() => show(false)}>
                {tr("返回修改")}
              </button>
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={create}
              >
                {tr("创建分享链接")}
              </button>
            </div>
          </footer>
        </Modal>
      )}
    </form>
  );
}

function Details({
  ctx,
  item,
  catalog,
}: {
  ctx: Context;
  item: Share;
  catalog: Catalog;
}) {
  const [dialog, view] = useState<"reassign" | "revoke" | Note | null>(null);
  const close = () => view(null);
  const client = item.kind === "client";
  const available = !catalog.archived && item.status === "active";
  const mayReplace =
    available &&
    catalog.enabled &&
    (client
      ? catalog.can_publish
      : item.items.some((entry) => !entry.delivered));
  const review = (entry: Item, ms?: number | null) =>
    entry.version_id && entry.shot_id
      ? reviewUrl(ctx.project, entry.shot_id, entry.version_id) +
        (ms == null ? "" : "&atMs=" + ms)
      : null;
  return (
    <>
      <section className="shareCard">
        <div className="row">
          <small>
            {tr(labels[item.kind])}　·　{item.recipient}
          </small>
          <strong
            className={
              catalog.enabled && available ? "shareMint" : "shareMuted"
            }
          >
            {shareStatus(item, catalog)}
          </strong>
        </div>
        <h2>{item.title}</h2>
        <div className="sharePermissions">
          <b>
            <Icon name="lock" />
            {tr(client ? (item.comment ? "可评论" : "仅观看") : "可交片")}
          </b>
          <span>
            {tr(
              client
                ? "仅播放副本"
                : item.download
                  ? "参考图可下载"
                  : "参考图不可下载",
            )}
          </span>
          <span>
            {tr("到期时间")}　{when(item.expires)}
          </span>
        </div>
        {item.brief && <p className="shareText">{item.brief}</p>}
        {item.reason && <p className="shareMuted">{item.reason}</p>}
        <div className="row">
          <small>
            {item.by} · {when(item.created)}
          </small>
          {available && (
            <div className="shareActions">
              {mayReplace && (
                <button type="button" onClick={() => view("reassign")}>
                  <Icon name="assign" />
                  {tr(client ? "更换收件人" : "改派任务包")}
                </button>
              )}
              <button
                type="button"
                className="shareDanger"
                onClick={() => view("revoke")}
              >
                {tr("撤销分享")}
              </button>
            </div>
          )}
        </div>
      </section>
      <section className="shareScope">
        <h3>
          {tr(client ? "已发布版本" : "已发放任务")}{" "}
          <small>{item.items.length}</small>
        </h3>
        <div className="shareCheck">
          {item.items.map((entry) => {
            const url = review(entry);
            return (
              <div className="row" key={entry.id}>
                <span>
                  {itemText(entry)}
                  {entry.refs?.map((r) => (
                    <small key={r.id}>　{r.name}</small>
                  ))}
                </span>
                <div className="shareActions">
                  {!client && (
                    <small>
                      {entry.delivered
                        ? tr("已交片") + " V" + entry.delivered
                        : tr("待交片")}
                    </small>
                  )}
                  {url && <a href={url}>{tr("回片审核")} ↗</a>}
                </div>
              </div>
            );
          })}
        </div>
      </section>
      {client && item.comment && (
        <section className="shareScope">
          <h3>
            {tr("客户留言")} <small>{item.notes.length}</small>
          </h3>
          {!item.notes.length && (
            <p className="shareEmpty">{tr("暂无客户留言")}</p>
          )}
          {item.notes.map((n) => {
            const target = item.items.find((i) => i.id === n.item);
            const url = target && review(target, n.time_ms);
            return (
              <article key={n.id} className="shareNote">
                <div className="row">
                  <small>
                    {target && itemText(target)}{" "}
                    {n.time_ms != null && " · " + stamp(n.time_ms)}{" "}
                    {n.drawing && " · " + tr("含画批")}
                  </small>
                  <small>{when(n.created)}</small>
                </div>
                <p className="shareText">{n.message}</p>
                <div className="row">
                  {url && <a href={url}>{tr("查看对应版本")} ↗</a>}
                  {n.event_id ? (
                    <small className="shareMint">{tr("已转为内部意见")}</small>
                  ) : (
                    !catalog.archived && (
                      <button type="button" onClick={() => view(n)}>
                        {tr("转为内部意见")}
                      </button>
                    )
                  )}
                </div>
              </article>
            );
          })}
        </section>
      )}
      {dialog &&
        (dialog !== "reassign" || mayReplace) &&
        (typeof dialog === "string" ? (
          <ChangeAccess mode={dialog} close={close} ctx={ctx} item={item} />
        ) : (
          <ConvertNote ctx={ctx} item={item} note={dialog} close={close} />
        ))}
    </>
  );
}

function ChangeAccess({
  ctx,
  item,
  mode,
  close,
}: {
  ctx: Context;
  item: Share;
  mode: "reassign" | "revoke";
  close: () => void;
}) {
  const { busy, error, run } = useSave();
  const [reason, input] = useState("");
  const [name, change] = useState("");
  const [days, period] = useState("7");
  const replace = mode === "reassign";
  return (
    <Modal
      title={tr(
        replace
          ? item.kind === "client"
            ? "更换收件人"
            : "改派任务包"
          : "撤销分享",
      )}
      busy={busy}
      close={close}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!reason.trim() || (replace && !name.trim())) return;
          void run(async () => {
            const path = ctx.path + "/" + item.id + "/" + mode;
            if (replace) {
              const result = await write<Link>(
                path,
                {
                  reason: reason.trim(),
                  recipient: name.trim(),
                  days: Number(days),
                },
                "POST",
              );
              close();
              ctx.created(result);
            } else {
              await write(path, { reason: reason.trim() }, "POST");
              await ctx.refresh();
              close();
            }
          });
        }}
      >
        <div className="shareDialog">
          <strong>
            {item.recipient} · {item.title}
          </strong>
          <p>
            {tr(
              replace
                ? "原链接立即失效。请将新链接单独发给新收件人。"
                : "原链接立即失效，已下载的副本无法收回。",
            )}
          </p>
          {replace && (
            <Recipient
              person={name}
              change={change}
              days={days}
              setDays={period}
            />
          )}
          <label>
            {tr("操作原因")}
            <textarea
              required
              maxLength={300}
              rows={2}
              value={reason}
              onChange={(e) => input(e.target.value)}
            />
          </label>
        </div>
        <footer>
          {error && <p role="alert">{tr(error)}</p>}
          <div className="row">
            <button type="button" disabled={busy} onClick={close}>
              {tr("取消")}
            </button>
            <button
              type="submit"
              className={replace ? "primary" : "shareDanger"}
              disabled={busy || !reason.trim() || (replace && !name.trim())}
            >
              {tr(replace ? "生成新链接" : "确认撤销")}
            </button>
          </div>
        </footer>
      </form>
    </Modal>
  );
}

function NoteFrame({ asset, note }: { asset: string; note: Note }) {
  const video = useRef<HTMLVideoElement>(null);
  const [failed, fail] = useState(false);
  if (failed)
    return <p role="alert">{tr("无法读取原片，请检查素材和存储连接。")}</p>;
  return (
    <div className="guestMonitor noteFrame">
      <video
        ref={video}
        muted
        playsInline
        preload="auto"
        src={assetUrl(asset)}
        onLoadedMetadata={(e) => {
          e.currentTarget.currentTime = note.time_ms! / 1000;
        }}
        onError={() => fail(true)}
      />
      <Ink player={video} preview={note.drawing} previewTimeMs={note.time_ms} />
    </div>
  );
}

function ConvertNote({
  ctx,
  item,
  note,
  close,
}: {
  ctx: Context;
  item: Share;
  note: Note;
  close: () => void;
}) {
  const { busy, error, run } = useSave();
  const take = item.items.find((entry) => entry.id === note.item);
  const [message, input] = useState(note.message);
  const [blocking, block] = useState(false);
  return (
    <Modal title={tr("转为内部意见")} close={close} busy={busy}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!message.trim()) return;
          void run(async () => {
            await write(
              ctx.path + "/" + item.id + "/notes/" + note.id + "/convert",
              { message: message.trim(), blocking },
              "POST",
            );
            await ctx.refresh();
            close();
          });
        }}
      >
        <div className="shareDialog">
          {take?.asset_id && note.drawing && note.time_ms != null && (
            <>
              <strong>
                {itemText(take)} · {stamp(note.time_ms)}
              </strong>
              <NoteFrame asset={take.asset_id} note={note} />
            </>
          )}
          <p>{tr("保留原版本、时间和画批。内部修改不会发给客户。")}</p>
          <label>
            {tr("内部意见")}
            <textarea
              aria-label={tr("内部意见")}
              required
              rows={4}
              maxLength={2000}
              value={message}
              onChange={(e) => input(e.target.value)}
            />
          </label>
          <label className="shareTick">
            <input
              type="checkbox"
              checked={blocking}
              onChange={(e) => block(e.target.checked)}
            />
            {tr("将意见列为阻塞问题")}
          </label>
        </div>
        <Actions
          label={tr("确认转入")}
          busy={busy}
          error={error}
          close={close}
        />
      </form>
    </Modal>
  );
}
