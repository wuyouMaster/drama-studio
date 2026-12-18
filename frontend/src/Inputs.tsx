import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { read, write, homeUrl, libraryUrl, boardUrl } from "./api";
import { episodeLabel, tr } from "./i18n";
import { useAccess, UserMenu, type Person } from "./Identity";
import { Actions, Modal, useSave } from "./ui";
import "./inputs.css";

type Asset = {
  id: string;
  code: string;
  name: string;
  kind: string;
  revision: number;
  publish_number: number;
  published_photo: string | null;
  photos: { id: string; name: string }[];
};
type Choice = {
  resource_id: string;
  name: string;
  owner_id: string;
  pending: boolean;
  selected: { photo_id: string; number: number; checksum: string } | null;
};
type Mode = "必需" | "未核对" | "免资产";
type Shot = {
  id: string;
  code: string;
  number: number;
  board: string;
  action: string;
  shot_revision: number;
  status: string;
  mode: Mode;
  ready: boolean;
  done: number;
  total: number;
  items: Choice[];
  linked: string[];
  waiver: { by: string; reason: string } | null;
};
type Overview = {
  title: string;
  archived: boolean;
  members: Person[];
  shots: Shot[];
  resources: Asset[];
};
type Context = {
  project: string;
  data: Overview;
  refresh: () => Promise<unknown>;
};
type Dialog = { close: () => void; saved: () => Promise<void> };
type Impact = {
  token: string;
  number: number;
  shots: { id: string; code: string; number: number }[];
};
const endpoint = (project: string) => "/projects/" + project + "/inputs";
const url = (project: string, kind: "resource" | "shot", id: string) =>
  homeUrl(project) + "&view=inputs&" + kind + "=" + id;
const assetUrl = (id: string, photo: string) =>
  "/api/v1/resources/" + id + "/photos/" + photo;
const label = (s: Pick<Shot, "number" | "code">) =>
  episodeLabel(s.number) + " · " + s.code;
function Thumb({ asset: r, photo }: { asset: Asset; photo?: string | null }) {
  const id = photo || r.published_photo || r.photos[0]?.id;
  return id ? (
    <img
      className="inputThumb"
      alt=""
      src={assetUrl(r.id, id) + "?thumb=1"}
      loading="lazy"
    />
  ) : (
    <span className="inputThumb">{tr(r.kind)}</span>
  );
}
function Status({ shot: s }: { shot: Shot }) {
  return (
    <span
      className={
        "inputStatus " +
        (s.ready ? "good" : s.status === "未核对" ? "" : "hold")
      }
    >
      {tr(s.status)}
      {s.total > 0 && " · " + s.done + "/" + s.total}
    </span>
  );
}

function Configure({
  project,
  data,
  shot: s,
  close,
  saved,
}: Context & Dialog & { shot: Shot }) {
  const { user } = useAccess(project);
  const [shotRevision] = useState(s.shot_revision);
  const [mode, setMode] = useState<Mode>(
    s.mode === "免资产" ? "免资产" : "必需",
  );
  const [query, search] = useState("");
  const [items, setItems] = useState(
    s.items.map((r) => ({
      resource_id: r.resource_id,
      owner_id: r.owner_id,
      photo_id: r.selected?.photo_id || null,
    })),
  );
  const { run, busy, error } = useSave();
  const linked = new Set(s.linked);
  const assets = [...data.resources].sort(
    (a, b) => Number(linked.has(b.id)) - Number(linked.has(a.id)),
  );
  const found = assets.filter(
    (r) =>
      [r.code, r.name, r.kind]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()) ||
      items.some((i) => i.resource_id === r.id),
  );
  return (
    <Modal
      title={tr("配置参考") + " · " + label(s)}
      close={close}
      busy={busy}
      wide
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            await write(endpoint(project) + "/shots/" + s.id, {
              shot_revision: shotRevision,
              mode,
              items: mode === "必需" ? items : [],
            });
            await saved();
          });
        }}
      >
        <fieldset className="inputForm" disabled={busy}>
          <div className="inputModes">
            {(["必需", "免资产", "未核对"] as Mode[]).map((m) => (
              <label key={m}>
                <input
                  type="radio"
                  name="mode"
                  checked={mode === m}
                  onChange={() => setMode(m)}
                />
                {tr(m)}
              </label>
            ))}
          </div>
          {mode === "必需" ? (
            <>
              <p className="sub">
                {tr("指定每份参考的负责人。未选发布版的资产会列为缺件。")}
              </p>
              <input
                type="search"
                value={query}
                onChange={(e) => search(e.target.value)}
                aria-label={tr("搜索资产")}
                placeholder={tr("搜索资产")}
              />
              <div className="inputConfigList">
                {found.map((r) => {
                  const item = items.find((i) => i.resource_id === r.id);
                  const selected = s.items.find(
                    (i) => i.resource_id === r.id,
                  )?.selected;
                  const change = (patch: Partial<(typeof items)[number]>) =>
                    setItems(
                      items.map((i) =>
                        i.resource_id === r.id ? { ...i, ...patch } : i,
                      ),
                    );
                  return (
                    <div
                      className={"inputConfig" + (item ? " marked" : "")}
                      key={r.id}
                    >
                      <label>
                        <input
                          type="checkbox"
                          checked={!!item}
                          onChange={(e) =>
                            setItems(
                              e.target.checked
                                ? [
                                    ...items,
                                    {
                                      resource_id: r.id,
                                      owner_id: user.id,
                                      photo_id: null,
                                    },
                                  ]
                                : items.filter((i) => i.resource_id !== r.id),
                            )
                          }
                        />
                        <Thumb asset={r} />
                        <span>
                          {r.name}
                          <small>
                            {tr(r.kind)} · {r.code}
                            {linked.has(r.id) ? " · " + tr("已关联") : ""}
                          </small>
                        </span>
                      </label>
                      {item && (
                        <>
                          <select
                            required
                            value={
                              data.members.some((m) => m.id === item.owner_id)
                                ? item.owner_id
                                : ""
                            }
                            onChange={(e) =>
                              change({ owner_id: e.target.value })
                            }
                            aria-label={r.name + " " + tr("负责人")}
                          >
                            <option value="">{tr("请选择负责人")}</option>
                            {data.members.map((m) => (
                              <option key={m.id} value={m.id}>
                                {m.name} · {m.username}
                              </option>
                            ))}
                          </select>
                          <select
                            value={item.photo_id || ""}
                            aria-label={r.name + " " + tr("使用版本")}
                            onChange={(e) =>
                              change({ photo_id: e.target.value || null })
                            }
                          >
                            <option value="">{tr("待补齐")}</option>
                            {selected &&
                              selected.photo_id !== r.published_photo && (
                                <option value={selected.photo_id}>
                                  {tr("已选")} V{selected.number}
                                </option>
                              )}
                            {r.published_photo && (
                              <option value={r.published_photo}>
                                {tr("发布版")} V{r.publish_number}
                              </option>
                            )}
                          </select>
                        </>
                      )}
                    </div>
                  );
                })}
                {!found.length && (
                  <a href={libraryUrl(project)}>{tr("前往资产库建档")} ↗</a>
                )}
              </div>
              <small>
                {tr("已选")} {items.length}
              </small>
            </>
          ) : (
            <p className="sub">
              {tr(
                mode === "免资产"
                  ? "无需参考图即可开工，原有关联保留为候选。"
                  : "清空必需清单，依赖参考的任务将重新等待核对。",
              )}
            </p>
          )}
          {s.waiver && <small>{tr("重新配置将撤销本次豁免。")}</small>}
        </fieldset>
        <Actions
          label={tr("保存配置")}
          close={close}
          busy={busy}
          error={error}
        />
      </form>
    </Modal>
  );
}

function Exception({
  project,
  shot: s,
  close,
  saved,
}: Dialog & { project: string; shot: Shot }) {
  const [shotRevision] = useState(s.shot_revision);
  const { run, busy, error } = useSave();
  return (
    <Modal title={tr("豁免放行") + " · " + s.code} close={close} busy={busy}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const reason = new FormData(e.currentTarget).get("reason");
          run(async () => {
            await write(
              endpoint(project) + "/shots/" + s.id + "/waiver",
              { shot_revision: shotRevision, reason },
              "POST",
            );
            await saved();
          });
        }}
      >
        <div className="inputForm">
          <label>
            {tr("豁免理由")}
            <textarea
              name="reason"
              rows={4}
              maxLength={500}
              required
              disabled={busy}
              aria-label={tr("豁免理由")}
            />
          </label>
          <p className="sub">
            {tr(
              "本镜暂可跳过参考检查，前置任务仍须完成。操作人与理由会记入生产记录。",
            )}
          </p>
        </div>
        <Actions
          label={tr("确认豁免")}
          close={close}
          busy={busy}
          error={error}
        />
      </form>
    </Modal>
  );
}

function ShotInputs({ shot: s, ...context }: Context & { shot: Shot }) {
  const { project, data, refresh } = context;
  const { user, manage, make } = useAccess(project);
  const edit = manage && !data.archived;
  const [dialog, open] = useState<"plan" | "waive">();
  const { busy, error, run } = useSave();
  const close = () => open(undefined);
  const saved = async () => {
    await refresh();
    close();
  };
  const path = endpoint(project) + "/shots/" + s.id;
  const choose = (r: Asset, action: string) =>
    run(async () => {
      await write(
        path + "/choices",
        {
          shot_revision: s.shot_revision,
          revision: r.revision,
          resource_id: r.id,
          action,
        },
        "POST",
      );
      await refresh();
    });
  const candidates = data.resources.filter(
    (r) =>
      s.linked.includes(r.id) && !s.items.some((i) => i.resource_id === r.id),
  );
  return (
    <>
      <div className="inputHero">
        <div>
          <h2>{label(s)}</h2>
          <Status shot={s} />
        </div>
        <nav>
          <a href={boardUrl(s.board) + "#" + s.code}>{tr("查看分镜")} ↗</a>
          {edit && !s.ready && (
            <button disabled={busy} onClick={() => open("waive")}>
              {tr("豁免放行")}
            </button>
          )}
          {edit && (
            <button
              className="primary"
              disabled={busy}
              onClick={() => open("plan")}
            >
              {tr("配置参考")}
            </button>
          )}
        </nav>
      </div>
      <p className="inputAction">{s.action}</p>
      {s.waiver && (
        <div className="inputNote">
          <b>
            {tr("豁免理由")} · {s.waiver.by}
          </b>
          <p>{s.waiver.reason}</p>
          {edit && (
            <button
              className="plain"
              disabled={busy}
              onClick={() =>
                run(async () => {
                  await write(
                    path + "/waiver",
                    { shot_revision: s.shot_revision, reason: null },
                    "POST",
                  );
                  await refresh();
                })
              }
            >
              {tr("撤销豁免")}
            </button>
          )}
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      <div className="inputSection">
        <h3>{tr("必需参考")}</h3>
        <small>
          {s.done} / {s.total}
        </small>
      </div>
      {!s.items.length && (
        <div className="inputEmpty">
          {tr(
            s.mode === "免资产"
              ? "本镜无需参考图。"
              : "请制片核对本镜需要的资产，或明确设为免资产。",
          )}
        </div>
      )}
      {s.items.map((item) => {
        const r = data.resources.find((r) => r.id === item.resource_id);
        if (!r) return null;
        const owner = data.members.find((m) => m.id === item.owner_id);
        const assigned =
          edit || (make && !data.archived && user.id === item.owner_id);
        const old = item.selected;
        const update = old?.number !== r.publish_number;
        const pending = item.pending;
        const source = old?.photo_id || r.published_photo;
        return (
          <article
            className={"inputRequirement" + (pending ? " pending" : "")}
            key={r.id}
          >
            {source ? (
              <a
                href={assetUrl(r.id, source)}
                target="_blank"
                rel="noreferrer"
                aria-label={r.name}
              >
                <Thumb asset={r} photo={source} />
              </a>
            ) : (
              <Thumb asset={r} />
            )}
            <div>
              <div className="row">
                <b>{r.name}</b>
                <small>
                  {tr(r.kind)} · {r.code}
                </small>
              </div>
              <p className="sub">
                {tr("负责人")} ·{" "}
                {owner ? owner.name + " · " + owner.username : tr("待接手")}
              </p>
              {old ? (
                <p className="inputDigest">
                  <b>
                    {tr("已选")} V{old.number}
                  </b>{" "}
                  <code title={"SHA-256 " + old.checksum}>
                    {old.checksum.slice(0, 12)}
                  </code>
                </p>
              ) : (
                <small>{tr("待补齐")}</small>
              )}
            </div>
            <div className="inputButtons">
              <a
                className={pending ? "attention" : ""}
                href={url(project, "resource", r.id)}
              >
                {pending ? tr("待复核") + " · " : ""}
                {r.published_photo
                  ? tr("发布版") + " V" + r.publish_number
                  : tr("尚未发布")}{" "}
                ↗
              </a>
              {assigned && pending && (
                <button disabled={busy} onClick={() => choose(r, "保留")}>
                  {tr("保留")} V{old?.number}
                </button>
              )}
              {assigned && update && r.published_photo && (
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => choose(r, "改用")}
                >
                  {tr(old ? "改用" : "选用")} V{r.publish_number}
                </button>
              )}
              {assigned && !r.published_photo && (
                <a href={libraryUrl(project, r.id)}>{tr("上传参考图")} ↗</a>
              )}
            </div>
          </article>
        );
      })}
      <div className="inputSection">
        <h3>{tr("候选资产")}</h3>
        <small>{tr("仅关联，不计入交付依据。")}</small>
      </div>
      <div className="inputCandidates">
        {candidates.map((r) => (
          <a key={r.id} href={url(project, "resource", r.id)}>
            <Thumb asset={r} />
            {r.name}
          </a>
        ))}
        {!candidates.length && <small>{tr("暂无候选资产")}</small>}
        <a href={libraryUrl(project)}>{tr("资产库")} ↗</a>
      </div>
      {dialog === "plan" && (
        <Configure {...context} shot={s} close={close} saved={saved} />
      )}
      {dialog === "waive" && (
        <Exception project={project} shot={s} close={close} saved={saved} />
      )}
    </>
  );
}

function Publication({
  asset: r,
  project,
  data,
  refresh,
}: Context & { asset: Asset }) {
  const { make } = useAccess(project);
  const canPublish = make && !data.archived;
  const path = endpoint(project) + "/resources/" + r.id;
  const [picked, pick] = useState(
    r.photos.find((p) => p.id !== r.published_photo)?.id,
  );
  const [impact, show] = useState<Impact>();
  const { busy, run, error } = useSave();
  const close = () => show(undefined);
  const payload = { revision: r.revision, photo_id: picked };
  const used = data.shots.flatMap((s) => {
    const item = s.items.find((i) => i.resource_id === r.id);
    return item ? [{ s, item }] : [];
  });
  return (
    <>
      <div className="inputHero">
        <div>
          <h2>{r.name}</h2>
          <span className="inputPublished">
            {r.published_photo
              ? tr("发布版") + " V" + r.publish_number
              : tr("尚未发布")}
          </span>
        </div>
        <a href={libraryUrl(project, r.id)}>{tr("资产库")} ↗</a>
      </div>
      <div className="inputCompare">
        {([r.published_photo, picked] as const).map((pid, i) => (
          <figure key={i}>
            <figcaption>
              {i ? tr("待发布") : tr("发布版")}
              {!i && r.published_photo ? " V" + r.publish_number : ""}
            </figcaption>
            {pid ? (
              <a href={assetUrl(r.id, pid)} target="_blank" rel="noreferrer">
                <img
                  src={assetUrl(r.id, pid) + "?thumb=1"}
                  alt={r.photos.find((p) => p.id === pid)?.name}
                />
              </a>
            ) : (
              <small>{tr(i ? "请先在资产库上传新参考图" : "尚未发布")}</small>
            )}
          </figure>
        ))}
      </div>
      <div className="inputGallery">
        {r.photos
          .filter((p) => p.id !== r.published_photo)
          .map((p) => (
            <button
              disabled={busy}
              key={p.id}
              title={p.name}
              aria-label={p.name}
              aria-pressed={picked === p.id}
              onClick={() => pick(p.id)}
            >
              <Thumb asset={r} photo={p.id} />
            </button>
          ))}
      </div>
      {canPublish && (
        <div className="inputHero">
          <p className="sub">
            {tr("发布不替换镜头选择。实际使用上一版的镜头需要逐镜复核。")}
          </p>
          <button
            className="primary"
            disabled={!picked || busy}
            onClick={() =>
              run(async () =>
                show(await write<Impact>(path + "/preview", payload, "POST")),
              )
            }
          >
            {tr("预览影响")}
          </button>
        </div>
      )}
      {!impact && error && <p role="alert">{error}</p>}
      <div className="inputSection">
        <h3>{tr("使用清单")}</h3>
        <small>{used.length}</small>
      </div>
      <div className="inputUses">
        {used.map(({ s, item }) => (
          <a key={s.id} href={url(project, "shot", s.id)}>
            {label(s)} ·{" "}
            {item.selected ? "V" + item.selected.number : tr("待补齐")}
            {item.pending && " · " + tr("待复核")}
          </a>
        ))}
        {!used.length && <small>{tr("暂无必需此资产的镜头。")}</small>}
      </div>
      {impact && (
        <Modal
          title={tr("发布参考") + " · V" + impact.number}
          close={close}
          busy={busy}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                await write(
                  path + "/publish",
                  { ...payload, token: impact.token },
                  "POST",
                );
                await refresh();
                close();
              });
            }}
          >
            <div className="inputForm">
              <h3>
                {r.name} · {r.photos.find((p) => p.id === picked)?.name}
              </h3>
              <b>
                {tr("受影响镜头")}　{impact.shots.length}
              </b>
              <div className="inputUses">
                {impact.shots.map((s) => (
                  <span key={s.id}>{label(s)}</span>
                ))}
              </div>
              <p className="sub">
                {tr(
                  "相关负责人将收到复核提醒。历史交付继续保留原版和校验摘要。",
                )}
              </p>
            </div>
            <Actions
              label={tr("确认发布")}
              close={close}
              busy={busy}
              error={error}
            />
          </form>
        </Modal>
      )}
    </>
  );
}

export function Inputs({ project }: { project: string }) {
  const params = new URLSearchParams(location.search);
  const [resource, showResources] = useState(params.has("resource"));
  const [id, pick] = useState(params.get("resource") || params.get("shot"));
  const [query, search] = useState("");
  const [filter, refine] = useState("");
  const { data, error, refetch } = useQuery({
    queryKey: ["inputs", project],
    queryFn: () => read<Overview>(endpoint(project)),
    refetchOnWindowFocus: false,
    retry: false,
  });
  if (!data)
    return (
      <main className="status">{error?.message || tr("正在加载资产…")}</main>
    );
  const matches = (terms: (string | number)[]) =>
    terms.join(" ").toLowerCase().includes(query.trim().toLowerCase());
  const assets = data.resources.filter((r) =>
    matches([r.kind, r.code, r.name]),
  );
  const shots = data.shots.filter(
    (s) =>
      (!filter || filter === s.status) &&
      matches([s.number, s.code, s.action, ...s.items.map((i) => i.name)]),
  );
  const asset = assets.find((r) => r.id === id) || assets[0];
  const shot = shots.find((s) => s.id === id) || shots[0];
  const tab = (value: boolean) => {
    showResources(value);
    refine("");
    search("");
    pick(null);
    history.replaceState(
      null,
      "",
      homeUrl(project) + "&view=inputs" + (value ? "&resource=" : ""),
    );
  };
  const select = (next: string) => {
    pick(next);
    history.replaceState(
      null,
      "",
      url(project, resource ? "resource" : "shot", next),
    );
    if (innerWidth < 820)
      document
        .querySelector(".inputDetail")
        ?.scrollIntoView({ behavior: "smooth" });
  };
  const scope = { project, data, refresh: refetch };
  return (
    <>
      <header>
        <h1>
          {data.title} <span>{tr("参考依赖")}</span>
        </h1>
        <nav>
          <a href={homeUrl(project)}>{tr("← 分集管理")}</a>
          <a href={homeUrl(project) + "&view=schedule"}>{tr("团队排产")}</a>
          <a href={libraryUrl(project)}>{tr("资产库")}</a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="inputWorkspace">
        <section className="inputRail">
          <nav className="tabs">
            <button
              className={!resource ? "on" : ""}
              onClick={() => tab(false)}
            >
              {tr("镜头就绪")} {data.shots.filter((s) => s.ready).length}/
              {data.shots.length}
            </button>
            <button className={resource ? "on" : ""} onClick={() => tab(true)}>
              {tr("参考发布")}
            </button>
          </nav>
          <div className="inputSearch">
            <input
              aria-label={tr("搜索镜号或资产")}
              type="search"
              value={query}
              placeholder={tr("搜索镜号或资产")}
              onChange={(e) => search(e.target.value)}
            />
            {!resource && (
              <select
                aria-label={tr("参考状态")}
                value={filter}
                onChange={(e) => refine(e.target.value)}
              >
                <option value="">{tr("全部状态")}</option>
                {[
                  "未核对",
                  "免资产",
                  "缺参考",
                  "已就绪",
                  "待复核",
                  "已豁免",
                ].map((x) => (
                  <option key={x} value={x}>
                    {tr(x)}
                  </option>
                ))}
              </select>
            )}
          </div>
          <div className="inputIndex">
            {resource
              ? assets.map((r) => (
                  <button
                    key={r.id}
                    onClick={() => select(r.id)}
                    aria-current={asset?.id === r.id}
                  >
                    <Thumb asset={r} />
                    <span>
                      {r.name}
                      <small>
                        {tr(r.kind)} · {r.code}
                      </small>
                    </span>
                    <small>
                      {r.published_photo
                        ? "V" + r.publish_number
                        : tr("尚未发布")}
                    </small>
                  </button>
                ))
              : shots.map((s) => (
                  <button
                    key={s.id}
                    onClick={() => select(s.id)}
                    aria-current={shot?.id === s.id}
                  >
                    <b>{label(s)}</b>
                    <Status shot={s} />
                  </button>
                ))}
            {!(resource ? assets : shots).length && (
              <div className="inputEmpty">{tr("没有匹配项")}</div>
            )}
          </div>
        </section>
        <section className="inputDetail">
          {error && <p role="alert">{error.message}</p>}
          {resource ? (
            asset ? (
              <Publication
                {...scope}
                asset={asset}
                key={asset.id + "-" + asset.revision}
              />
            ) : (
              <a href={libraryUrl(project)}>{tr("前往资产库建档")} ↗</a>
            )
          ) : shot ? (
            <ShotInputs {...scope} shot={shot} key={shot.id} />
          ) : (
            <a href={homeUrl(project) + "&view=schedule"}>{tr("团队排产")} ↗</a>
          )}
        </section>
      </main>
    </>
  );
}
