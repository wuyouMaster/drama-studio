import { tr, episodeLabel, isEnglish } from "./i18n";
import { useAccess, UserMenu } from "./Identity";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  type Board,
  type Shot,
  type Resource,
  type Reference,
  type Kind,
  type Catalog,
  read,
  write,
  libraryUrl,
  homeUrl,
  boardUrl,
  reviewUrl,
  revisionQuery,
} from "./api";
import { Modal, useSave } from "./ui";
import { ResourceForm, kinds } from "./ResourceForm";
import { ResourceShots } from "./ResourceShots";
import "./references.css";

const photo = (r: Reference, id: string) =>
  "/api/v1/resources/" + r.id + "/photos/" + id;
const initial = new URLSearchParams(location.search).get("item");
function useLibrary(project: string) {
  return useQuery({
    queryKey: ["resources", project],
    queryFn: () => read<Catalog>("/projects/" + project + "/resources"),
  });
}
function matches(r: Resource, query: string) {
  return [
    r.name,
    r.code,
    r.description,
    r.continuity,
    ...r.uses.map((u) => u.code),
  ]
    .join(" ")
    .toLowerCase()
    .includes(query.trim().toLowerCase());
}
function Thumb({ item: r }: { item: Reference }) {
  return (
    <div className={"resourceImg " + (r.kind === "人物" ? "actor" : "")}>
      {r.cover ? (
        <img loading="lazy" alt={r.name} src={photo(r, r.cover) + "?thumb=1"} />
      ) : (
        <span>{r.name.slice(0, 2)}</span>
      )}
    </div>
  );
}
function ResourceDetail({
  r,
  project,
  readonly,
  edit,
  refresh,
}: {
  r: Resource;
  project: string;
  readonly: boolean;
  edit: () => void;
  refresh: () => void;
}) {
  const [picked, pick] = useState(r.cover);
  const [dialog, show] = useState<"photos" | "shots">();
  const [ep, filter] = useState("");
  const { busy, error, run } = useSave();
  const path = "/projects/" + project + "/resources/" + r.id;
  const selected = r.photos.find((p) => p.id === picked);
  const episodes = [...new Set(r.uses.map((u) => u.number))];
  return (
    <section className="resourceDetail">
      <div className="row">
        <span className="label">
          {tr(r.kind)}　/　{r.code}
        </span>
        {!readonly && (
          <nav>
            {!r.archived && (
              <button className="plain" onClick={edit}>
                {tr("编辑资产")}
              </button>
            )}
            <button
              className="plain"
              disabled={busy}
              onClick={() =>
                run(async () => {
                  if (
                    !r.archived &&
                    !confirm(
                      tr("归档后保留已有镜头关联，不能再添加新关联。继续吗？"),
                    )
                  )
                    return;
                  await write(
                    path +
                      "/archive?revision=" +
                      r.revision +
                      "&archived=" +
                      !r.archived,
                  );
                  refresh();
                })
              }
            >
              {r.archived ? tr("恢复") : tr("归档")}
            </button>
          </nav>
        )}
      </div>
      <h2>{r.name}</h2>
      {!readonly && !r.archived && (
        <div className="resourceActions">
          <button className="uploadEntry" onClick={() => show("photos")}>
            {tr("上传参考图")}
          </button>
          <button onClick={() => show("shots")}>{tr("关联分镜")}</button>
          <a href={homeUrl(project) + "&view=inputs&resource=" + r.id}>
            {tr("参考发布")} ↗
          </a>
        </div>
      )}
      {dialog === "photos" && (
        <ResourceForm
          kind={r.kind}
          item={r}
          photosOnly
          project={project}
          close={() => show(undefined)}
          saved={() => {
            show(undefined);
            refresh();
          }}
        />
      )}
      {dialog === "shots" && (
        <ResourceShots
          item={r}
          project={project}
          close={() => show(undefined)}
          refresh={refresh}
        />
      )}
      {!selected && <div className="noReference">{tr("尚未添加参考图")}</div>}
      {selected && (
        <>
          <a
            className="mainPhoto"
            href={photo(r, selected.id)}
            target="_blank"
            rel="noreferrer"
          >
            <img alt={selected.name} src={photo(r, selected.id)} />
          </a>
          <div className="galleryStrip">
            {r.photos.map((p, i) => (
              <button
                key={p.id}
                title={p.name}
                aria-label={tr("查看参考图") + " " + (i + 1)}
                aria-pressed={p.id === picked}
                onClick={() => pick(p.id)}
              >
                <img src={photo(r, p.id) + "?thumb=1"} loading="lazy" alt="" />
                {!i && <small>{tr("封面")}</small>}
              </button>
            ))}
          </div>
          <div className="row photoStrip">
            <small>
              {r.photos.findIndex((p) => p.id === picked) + 1} /{" "}
              {r.photos.length}　{selected.name}
            </small>
            {picked !== r.cover && !readonly && !r.archived && (
              <button
                className="plain"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await write(
                      path + "/cover/" + picked + "?revision=" + r.revision,
                    );
                    refresh();
                  })
                }
              >
                {tr("设为封面")}
              </button>
            )}
          </div>
        </>
      )}
      {error && <p role="alert">{error}</p>}
      {r.description && <p>{r.description}</p>}
      {r.continuity && (
        <p>
          <span className="label">{tr("连戏要求")}　</span>
          {r.continuity}
        </p>
      )}
      <div className="row usageHeading">
        <h3>
          {tr("关联分镜 ·")} {r.uses.length}
        </h3>
        {episodes.length > 1 && (
          <select
            aria-label={tr("筛选关联分集")}
            value={ep}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">{tr("全部分集")}</option>
            {episodes.map((n) => (
              <option key={n} value={n}>
                {episodeLabel(n)}
              </option>
            ))}
          </select>
        )}
      </div>
      {!r.uses.length && <small>{tr("尚未关联分镜")}</small>}
      <div className="usages">
        {r.uses
          .filter((u) => !ep || String(u.number) === ep)
          .map((u) => (
            <a
              key={u.board + u.code}
              href={boardUrl(u.board) + "#" + u.code}
              title={tr(u.basis)}
              className={u.basis.endsWith("待核") ? "check" : ""}
            >
              {isEnglish() ? episodeLabel(u.number) : u.number + " 集"} ·{" "}
              {u.code}
              {u.basis.endsWith("待核") ? " " + tr("待核") : ""}
            </a>
          ))}
      </div>
    </section>
  );
}

export function Library({ project }: { project: string }) {
  const { data, error, refetch } = useLibrary(project);
  const { make } = useAccess(project);
  const [id, pick] = useState(initial);
  const [kind, choose] = useState<string>("全部");
  const [q, search] = useState("");
  const [form, open] = useState<Resource | "new" | "batch">();
  const [showArchive, setArchived] = useState<boolean>();
  if (!data)
    return (
      <main className="status">{error?.message || tr("正在加载资产…")}</main>
    );
  const archive =
    showArchive ?? data.items.some((r) => r.id === initial && r.archived);
  const pool = data.items.filter(
    (r) => r.archived === archive && matches(r, q),
  );
  const items = pool
    .filter((r) => kind === "全部" || r.kind === kind)
    .sort((a, b) => kinds.indexOf(a.kind) - kinds.indexOf(b.kind));
  const current = items.find((r) => r.id === id) ?? items[0];
  const select = (r: Resource) => {
    pick(r.id);
    history.replaceState(null, "", libraryUrl(project, r.id));
    if (innerWidth < 851)
      requestAnimationFrame(() =>
        document
          .querySelector(".resourceDetail")
          ?.scrollIntoView({ behavior: "smooth" }),
      );
  };
  return (
    <>
      <header>
        <h1>
          {data.title} <span>{tr("资产库")}</span>
        </h1>
        <nav>
          <a href={homeUrl(project)}>{tr("← 分集管理")}</a>
          <a href={reviewUrl(project)}>{tr("回片审核")}</a>
          <UserMenu project={project} />
          {make && !data.archived && (
            <>
              <button className="uploadEntry" onClick={() => open("batch")}>
                {tr("批量建档")}
              </button>
              <button className="primary" onClick={() => open("new")}>
                {tr("＋ 新增资产")}
              </button>
            </>
          )}
        </nav>
      </header>
      <main className="catalogPage">
        <section>
          <div className="row catalogTitle">
            <h2>
              {archive ? tr("已归档") : tr("项目资产")}{" "}
              <span className="label">{items.length}</span>
            </h2>
            <button className="plain" onClick={() => setArchived(!archive)}>
              {archive ? tr("返回资产库") : tr("查看归档")}
            </button>
          </div>
          <div className="tabs catalogSearch">
            {["全部", ...kinds].map((t) => (
              <button
                key={t}
                className={kind === t ? "on" : ""}
                onClick={() => choose(t)}
              >
                {tr(t)}{" "}
                {pool.filter((r) => t === "全部" || r.kind === t).length}
              </button>
            ))}
            <input
              aria-label={tr("搜索资产")}
              value={q}
              onChange={(e) => search(e.target.value)}
              placeholder={tr("搜索名称、编号或镜号")}
            />
          </div>
          {!items.length && (
            <div className="empty">
              {q ? (
                tr("没有匹配的资产")
              ) : archive ? (
                tr("暂无归档资产")
              ) : !make || data.archived ? (
                tr("暂无资产")
              ) : (
                <>
                  <h3>{tr("先建立人物、场景或道具档案")}</h3>
                  <p>
                    {tr("一项资产可以添加多张参考图，保存后可直接关联分镜。")}
                  </p>
                  <button className="uploadEntry" onClick={() => open("new")}>
                    {tr("手动创建")}
                    {isEnglish() ? " " : ""}
                    {tr(kind === "全部" ? "资产" : kind)}
                  </button>
                </>
              )}
            </div>
          )}
          <div className="assetGrid">
            {items.map((r) => (
              <button
                className={"assetCard" + (r === current ? " on" : "")}
                key={r.id}
                onClick={() => select(r)}
              >
                <Thumb item={r} />
                <div>
                  <span className="label">
                    {tr(r.kind)}　{r.code}
                  </span>
                  <h3>{r.name}</h3>
                  <small>
                    {r.photos.length} {tr("张图 ·")} {r.uses.length}{" "}
                    {tr("镜关联")}
                    {r.uses.some((u) => u.basis.endsWith("待核"))
                      ? " " + tr("· 有待核")
                      : ""}
                  </small>
                </div>
              </button>
            ))}
          </div>
        </section>
        {current && (
          <ResourceDetail
            key={current.id + ":" + current.revision}
            r={current}
            project={project}
            readonly={data.archived || !make}
            edit={() => open(current)}
            refresh={() => refetch()}
          />
        )}
      </main>
      {form && (
        <ResourceForm
          project={project}
          item={typeof form === "string" ? undefined : form}
          batch={form === "batch"}
          kind={kind === "全部" ? "人物" : (kind as Kind)}
          close={() => open(undefined)}
          saved={async (key) => {
            const next = (await refetch()).data?.items.find(
              (r) => r.id === key,
            );
            open(undefined);
            if (!next) {
              location.href = libraryUrl(project, key);
              return;
            }
            choose(form === "batch" ? "全部" : next.kind);
            search("");
            setArchived(false);
            select(next);
          }}
        />
      )}
    </>
  );
}

export function LinkPicker({
  board,
  shot,
  close,
}: {
  board: Board;
  shot: Shot;
  close: () => void;
}) {
  const project = board.project!;
  const { data, error: loadError, refetch } = useLibrary(project);
  const [suffix] = useState(() => revisionQuery(board.revision, shot));
  const [ids, change] = useState((shot.resources ?? []).map((r) => r.id));
  const [confirmed, confirmLink] = useState<string[]>([]);
  const [kind, choose] = useState("全部");
  const [q, search] = useState("");
  const [creating, add] = useState(false);
  const { run, busy, error } = useSave();
  const existing = new Map(shot.resources?.map((r) => [r.id, r.basis]));
  const items =
    data?.items.filter(
      (r) =>
        (!r.archived || existing.has(r.id)) &&
        matches(r, q) &&
        (kind === "全部" ||
          r.kind === kind ||
          (kind === "已选" && ids.includes(r.id))),
    ) ?? [];
  return (
    <Modal
      wide
      title={tr("关联资产 ·") + " " + shot.镜号}
      close={close}
      busy={busy}
    >
      <section className="mediaPanel">
        <div className="tabs catalogSearch">
          {["全部", ...kinds, "已选"].map((t) => (
            <button
              key={t}
              className={kind === t ? "on" : ""}
              onClick={() => choose(t)}
            >
              {tr(t)}
            </button>
          ))}
          <input
            aria-label={tr("搜索关联资产")}
            value={q}
            onChange={(e) => search(e.target.value)}
            placeholder={tr("名称或编号")}
          />
          <button className="plain" onClick={() => add(true)}>
            {tr("＋ 新增资产")}
          </button>
        </div>
        <div className="picker">
          {items.map((r) => {
            const active = ids.includes(r.id);
            const pending = existing.get(r.id)?.endsWith("待核");
            return (
              <div key={r.id} className={active ? "chosen" : ""}>
                <button
                  className="pick"
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    change(
                      active ? ids.filter((i) => i !== r.id) : [...ids, r.id],
                    )
                  }
                >
                  <Thumb item={r} />
                  <div>
                    <b>{r.name}</b>
                    <small>
                      {tr(r.kind)} · {r.code} {r.archived ? tr("已归档") : ""}
                    </small>
                    {active && (
                      <small>
                        {confirmed.includes(r.id)
                          ? tr("已确认")
                          : existing.get(r.id) || tr("新增关联")}
                      </small>
                    )}
                  </div>
                  <em>{active ? "✓" : "＋"}</em>
                </button>
                {pending && active && (
                  <button
                    className="plain"
                    onClick={() =>
                      confirmLink(
                        confirmed.includes(r.id)
                          ? confirmed.filter((k) => k !== r.id)
                          : [...confirmed, r.id],
                      )
                    }
                  >
                    {confirmed.includes(r.id) ? tr("撤销确认") : tr("确认关联")}
                  </button>
                )}
              </div>
            );
          })}
        </div>
        {!items.length && (
          <p className="empty">
            {!data ? tr("正在载入…") : tr("暂无匹配资产")}
          </p>
        )}
      </section>
      <footer>
        {(error || loadError) && (
          <p role="alert">{error || loadError?.message}</p>
        )}
        <div className="row">
          <a href={libraryUrl(project)} target="_blank" rel="noreferrer">
            {tr("打开资产库 ↗")}
          </a>
          <button onClick={close} className="cancel">
            {tr("取消")}
          </button>
          <button
            disabled={busy || !data}
            className="primary"
            onClick={() =>
              run(async () => {
                await write(
                  "/episodes/" +
                    board.id +
                    "/shots/" +
                    shot.id +
                    "/resources" +
                    suffix,
                  { ids, confirmed },
                );
                location.reload();
              })
            }
          >
            {tr("保存关联 ·")} {ids.length}
          </button>
        </div>
      </footer>
      {creating && (
        <ResourceForm
          project={project}
          kind={kinds.includes(kind as Kind) ? (kind as Kind) : "人物"}
          close={() => add(false)}
          saved={async (id) => {
            await refetch();
            add(false);
            change([...ids, id]);
            choose("已选");
            search("");
          }}
        />
      )}
    </Modal>
  );
}

export function LinkedAssets({
  shot,
  project,
}: {
  shot: Pick<Shot, "resources">;
  project: string;
}) {
  return (
    <div className="linked">
      <span className="label">{tr("关联资产")}</span>
      {shot.resources?.map((r) => (
        <a
          key={r.id}
          title={tr(r.kind) + " · " + r.code + " · " + tr(r.basis ?? "")}
          href={libraryUrl(project, r.id)}
          target="_blank"
          rel="noreferrer"
        >
          <Thumb item={r} />
          {r.name}
          {r.archived ? (
            tr("（归档）")
          ) : r.basis?.endsWith("待核") ? (
            <small>{tr("待核")}</small>
          ) : (
            ""
          )}
        </a>
      ))}
      {!shot.resources?.length && (
        <small>{tr("尚未关联人物、场景或道具")}</small>
      )}
    </div>
  );
}
