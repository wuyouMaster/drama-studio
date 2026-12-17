import { useState, useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { assetUrl, homeUrl, projects, read, reviewUrl, write } from "./api";
import { useAccess, UserMenu } from "./Identity";
import { Modal, useSave } from "./ui";
import "./media-center.css";

type Job = {
  id: string;
  shot: string;
  episode: number;
  code: string;
  name: string;
  version: number;
  status: string;
  created: string;
  poster: string | null;
  active: boolean;
  review: string;
  adaptive: boolean;
  levels: string[];
  archived: boolean;
  job: {
    stage?: string;
    progress?: number;
    priority?: boolean;
    attempts?: number;
    started?: string;
    finished?: string;
    error?: string;
  };
};
type Candidate = {
  id: string;
  name: string;
  detail: string;
  bytes: number;
  assets: string[];
  unknown: boolean;
};
type Usage = {
  stores: Record<string, number>;
  free: Record<string, number>;
  categories: { name: string; count: number; bytes: number }[];
  unknown: number;
  candidates: Candidate[];
  checked: string;
};
const states = ["转码中", "排队中", "转码失败", "已取消", "已完成", "已清理"];
const active = (j: Job) => states.indexOf(j.status) < 2;
const order = (j: Job) =>
  states.indexOf(j.status) * 2 + (j.job.priority ? 0 : 1);
const date = (s: string) =>
  new Date(s).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
function size(n = 0) {
  let i = 0;
  while (n >= 1024 && i < 4) {
    n /= 1024;
    i++;
  }
  return (
    n.toFixed(i === 0 ? 0 : n >= 10 ? 1 : 2) +
    " " +
    ["B", "KB", "MB", "GB", "TB"][i]
  );
}
const total = (rows: { bytes: number }[]) =>
  rows.reduce((sum, c) => sum + c.bytes, 0);
async function post<T>(path: string, data: object) {
  const res = await fetch("/api/v1" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  const content = await res.json().catch(() => ({}));
  if (!res.ok)
    throw Error(
      typeof content.detail === "string"
        ? content.detail
        : "操作失败，请刷新后再试",
    );
  return content;
}
export function MediaCenter({ project }: { project: string }) {
  const { manage, make } = useAccess(project);
  const [tab, switchTab] = useState(0);
  const [filter, setFilter] = useState("");
  const [query, search] = useState("");
  const [selected, choose] = useState<string[]>([]);
  const [confirm, ask] = useState<Candidate[] | null>(null);
  const [notice, show] = useState("");
  const { run, busy, error } = useSave();
  const cache = useQueryClient();
  const root = "/projects/" + project + "/media";
  const library = useQuery({ queryKey: ["projects"], queryFn: projects });
  const jobs = useQuery({
    queryKey: ["jobs", project],
    queryFn: () => read<Job[]>(root + "/jobs"),
    refetchInterval: (q) => (q.state.data?.some(active) ? 2000 : 15000),
  });
  const usage = useQuery({
    queryKey: ["usage", project],
    queryFn: () => read<Usage>(root + "/usage"),
  });
  const all = jobs.data ?? [];
  const data = usage.data;
  const completed = all.filter((j) => j.status === "已完成").length;
  const previous = useRef<number | null>(null);
  useEffect(() => {
    if (!jobs.data) return;
    if (previous.current !== null && previous.current !== completed)
      void cache.invalidateQueries({ queryKey: ["usage", project] });
    previous.current = completed;
  }, [completed, jobs.data, project, cache]);
  const rows = all
    .filter(
      (j) =>
        (!filter || j.status === filter) &&
        [j.name, j.code, "第 " + j.episode + " 集"]
          .join(" ")
          .toLowerCase()
          .includes(query.trim().toLowerCase()),
    )
    .sort(
      (a, b) =>
        order(a) - order(b) ||
        (active(a) ? a.created.localeCompare(b.created) : 0),
    );
  const candidates = data?.candidates ?? [];
  const picked = candidates.filter((c) => selected.includes(c.id));
  const refresh = async () => {
    await Promise.all([jobs.refetch(), usage.refetch()]);
  };
  const change = (job: Job, action: string) =>
    run(async () => {
      show("");
      try {
        await write(root + "/jobs/" + job.id, { action }, "POST");
        show(
          job.code +
            " / V" +
            job.version +
            " · " +
            (action === "取消"
              ? "已取消"
              : action === "优先"
                ? "已优先排队"
                : action === "恢复顺序"
                  ? "已恢复顺序"
                  : "已加入转码队列"),
        );
      } finally {
        await jobs.refetch();
      }
    });
  const clean = () =>
    run(async () => {
      if (!confirm) return;
      show("");
      try {
        const result = await post<{ removed: number; failed: number }>(
          root + "/cleanup",
          {
            confirm: "清理所选素材",
            selected: confirm.map(({ id, assets }) => ({ id, assets })),
          },
        );
        show(
          "已清理 " +
            result.removed +
            " 个文件" +
            (result.failed
              ? "，" + result.failed + " 个文件删除失败，请检查存储权限后重试"
              : "，原片和审核记录已保留。"),
        );
      } finally {
        ask(null);
        choose([]);
        await refresh();
      }
    });
  const stats = [
    ["视频版本", all.length],
    ["处理中", all.filter(active).length],
    ["转码失败", all.filter((j) => j.status === "转码失败").length],
    [
      "项目存储",
      data ? size((data.stores["本地"] ?? 0) + (data.stores["OSS"] ?? 0)) : "—",
    ],
    ["可清理", data ? size(total(candidates)) : "—"],
  ];
  const issue =
    error ||
    jobs.error?.message ||
    usage.error?.message ||
    library.error?.message;
  return (
    <>
      <header>
        <h1>
          媒体管理{" "}
          <span>{library.data?.find((p) => p.id === project)?.title}</span>
        </h1>
        <nav>
          <a href={homeUrl(project)}>← 分集管理</a>
          <a href={reviewUrl(project)}>回片审核</a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="mediaCenter">
        <div className="mcStats">
          {stats.map(([label, value]) => (
            <div key={label}>
              <small>{label}</small>
              <strong>{value}</strong>
            </div>
          ))}
        </div>
        <div className="row mcNav">
          <nav>
            {["转码任务", "存储用量", "素材清理"].map((name, i) => (
              <button
                key={name}
                className={tab === i ? "on" : ""}
                onClick={() => {
                  switchTab(i);
                  show("");
                  if (i) void usage.refetch();
                }}
              >
                {name}
              </button>
            ))}
          </nav>
          <nav>
            {library.data && (
              <select
                aria-label="切换项目"
                value={project}
                onChange={(e) =>
                  location.assign(homeUrl(e.target.value) + "&view=media")
                }
              >
                {library.data.map((p) => (
                  <option value={p.id} key={p.id}>
                    {p.title}
                  </option>
                ))}
              </select>
            )}
            <button
              onClick={() => void refresh()}
              disabled={busy || jobs.isFetching || usage.isFetching}
            >
              刷新
            </button>
          </nav>
        </div>
        {issue && <p role="alert">{issue}</p>}
        {notice && (
          <p className="mcNotice" role="status">
            {notice}
          </p>
        )}
        {tab === 0 && (
          <section>
            <div className="row mcTools">
              <nav>
                <input
                  placeholder="搜索镜号、分集或文件名"
                  aria-label="搜索转码任务"
                  value={query}
                  onChange={(e) => search(e.target.value)}
                />
                <select
                  aria-label="转码状态"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                >
                  <option value="">全部状态</option>
                  {states.map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </nav>
              <small>按队列顺序处理 · 自动更新</small>
            </div>
            {rows.map((j) => (
              <article className="mcJob" key={j.id}>
                <div className="mcName">
                  {j.poster ? (
                    <img alt="" src={assetUrl(j.poster)} loading="lazy" />
                  ) : (
                    <div className="mcPlaceholder">▶</div>
                  )}
                  <div>
                    <b>
                      第 {j.episode} 集　{j.code} / V{j.version}
                    </b>
                    <small title={j.name}>{j.name}</small>
                  </div>
                </div>
                <div>
                  <span
                    className={j.status === "转码失败" ? "mcWarn" : "mcState"}
                  >
                    {j.job.priority ? "优先 · " : ""}
                    {j.status}
                  </span>
                  <small>
                    {date(j.job.finished || j.job.started || j.created)}
                    {j.job.attempts ? " · 第 " + j.job.attempts + " 次" : ""}
                  </small>
                </div>
                <div>
                  {j.status === "转码中" ? (
                    <>
                      <small>
                        {j.job.stage} · {j.job.progress}%
                      </small>
                      <progress value={j.job.progress} max={100} />
                    </>
                  ) : (
                    <>
                      <b>
                        {j.adaptive
                          ? "HLS 自适应"
                          : j.levels.length
                            ? "手动选档"
                            : "原片"}{" "}
                        · {j.active ? "已采用" : j.review}
                      </b>
                      <small className={j.job.error ? "mcWarn" : ""}>
                        {j.job.error ||
                          j.levels.join(" / ") ||
                          (j.status === "已清理"
                            ? "可从原片重新生成"
                            : "保留原片")}
                      </small>
                    </>
                  )}
                </div>
                <nav>
                  {make && (
                    <>
                      {j.status === "排队中" && (
                        <button
                          disabled={busy}
                          onClick={() =>
                            change(j, j.job.priority ? "恢复顺序" : "优先")
                          }
                        >
                          {j.job.priority ? "恢复顺序" : "优先"}
                        </button>
                      )}
                      {active(j) && (
                        <button
                          disabled={busy}
                          onClick={() => change(j, "取消")}
                        >
                          取消
                        </button>
                      )}
                      {["已取消", "转码失败"].includes(j.status) && (
                        <button
                          disabled={busy}
                          onClick={() => change(j, "重试")}
                        >
                          重试
                        </button>
                      )}
                      {j.status === "已完成" && !j.adaptive && (
                        <button
                          disabled={busy}
                          onClick={() => change(j, "生成 HLS")}
                        >
                          生成 HLS
                        </button>
                      )}
                      {j.status === "已清理" && (
                        <button
                          disabled={busy}
                          onClick={() => change(j, "重新生成")}
                        >
                          重新生成
                        </button>
                      )}
                    </>
                  )}
                  {!j.archived && (
                    <a href={reviewUrl(project, j.shot, j.id)}>审片 ↗</a>
                  )}
                </nav>
              </article>
            ))}
            {!rows.length && (
              <div className="mcEmpty">
                {jobs.isPending
                  ? "正在载入…"
                  : all.length
                    ? "没有匹配的任务"
                    : "暂无转码任务，上传回片后自动加入队列。"}
              </div>
            )}
          </section>
        )}
        {tab === 1 && data && (
          <section>
            <div className="row mcTools">
              <h2>存储分布</h2>
              <nav>
                <small>统计于 {date(data.checked)}</small>
                {manage && (
                  <button
                    disabled={busy}
                    onClick={() =>
                      run(async () => {
                        const result = await post<Usage>(root + "/verify", {});
                        cache.setQueryData(["usage", project], result);
                        show(
                          "已核对登记文件。" +
                            (result.unknown ? "部分文件无法读取大小。" : ""),
                        );
                      })
                    }
                  >
                    {busy ? "正在核对…" : "核对文件大小"}
                  </button>
                )}
              </nav>
            </div>
            <div className="mcStores">
              {["本地", "OSS", "外部引用"].map((label) => (
                <div key={label}>
                  <small>{label}</small>
                  <b>{size(data.stores[label])}</b>
                </div>
              ))}
            </div>
            {!!Object.keys(data.free).length && (
              <p className="mcHint">
                {Object.entries(data.free)
                  .map(([key, free]) => key + "可用 " + size(free))
                  .join("　·　")}
                {Object.values(data.free).some(
                  (free) => free < 5 * 1024 ** 3,
                ) && (
                  <small className="mcWarn">
                    磁盘可用空间不足 5
                    GB。转码需要临时存放视频，上传大文件前请检查空间。
                  </small>
                )}
              </p>
            )}
            {[...data.categories]
              .sort((a, b) => b.bytes - a.bytes)
              .map((c) => (
                <div className="mcBar" key={c.name}>
                  <div>
                    {c.name} <small>{c.count} 份</small>
                  </div>
                  <div>
                    <div
                      style={{
                        width:
                          (100 * c.bytes) / (total(data.categories) || 1) + "%",
                      }}
                    />
                  </div>
                  <b>{size(c.bytes)}</b>
                </div>
              ))}
            <p className="mcHint">
              按项目登记文件去重，含归档内容。外部引用单独列出，不计入项目存储。上传暂存按已收分片统计，24
              小时过期后自动回收。OSS 用量以登记大小为准，核对会向云端查询。
            </p>
          </section>
        )}
        {tab === 2 && data && (
          <section>
            <div className="row mcTools">
              <h2>可清理的文件</h2>
              <small>
                {candidates.length} 组 · {size(total(candidates))}
              </small>
            </div>
            <p className="mcHint">
              仅列出未采用的播放文件、旧转码副本和已经保存正式文件的网页上传暂存。原片、封面、外部引用、参考图和审核记录都会保留。播放文件可重新生成。
              {!manage && "清理需要制片或管理员权限。"}
            </p>
            {candidates.map((c) => (
              <label key={c.id} className="mcChoice">
                <input
                  type="checkbox"
                  checked={selected.includes(c.id)}
                  disabled={
                    !manage ||
                    busy ||
                    (!selected.includes(c.id) && picked.length >= 100)
                  }
                  onChange={(e) =>
                    choose(
                      e.target.checked
                        ? [...selected, c.id]
                        : selected.filter((x) => x !== c.id),
                    )
                  }
                />
                <div>
                  <b>{c.name}</b>
                  <small>{c.detail}</small>
                </div>
                <span>
                  {c.assets.length} 份 · {size(c.bytes)}
                  {c.unknown ? " + 未知" : ""}
                </span>
              </label>
            ))}
            {!candidates.length && (
              <div className="mcEmpty">当前没有可清理的文件。</div>
            )}
            {manage && !!candidates.length && (
              <div className="row mcTools">
                <button
                  onClick={() =>
                    choose(
                      picked.length
                        ? []
                        : candidates.slice(0, 100).map((c) => c.id),
                    )
                  }
                >
                  {picked.length
                    ? "取消选择"
                    : candidates.length > 100
                      ? "选择前 100 组"
                      : "全选"}
                </button>
                <button
                  disabled={busy || !picked.length}
                  className="reject"
                  onClick={() => ask(picked)}
                >
                  清理所选 · {size(total(picked))}
                </button>
              </div>
            )}
          </section>
        )}
        {tab !== 0 && !!data?.unknown && (
          <p className="mcWarn">
            {data.unknown} 份文件大小未知，未计入用量。请核对文件或存储权限。
          </p>
        )}
        {confirm && (
          <Modal title="确认清理所选素材" busy={busy} close={() => ask(null)}>
            <div className="mcConfirm">
              将删除 {confirm.length} 组文件，预计释放 {size(total(confirm))}
              。正在观看这些版本的成员可能需要切回原片。清理上传暂存后，重复上传相同文件需要重新传输。
              {confirm.map((c) => (
                <small key={c.id}>
                  {c.detail}　{c.name}
                </small>
              ))}
            </div>
            <footer>
              <nav>
                <button disabled={busy} onClick={() => ask(null)}>
                  取消
                </button>
                <button disabled={busy} className="reject" onClick={clean}>
                  确认清理
                </button>
              </nav>
            </footer>
          </Modal>
        )}
      </main>
    </>
  );
}
