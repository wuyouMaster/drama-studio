import { tr, quantity, episodeLabel, isEnglish } from "./i18n";
import { Icon } from "./Navigation";
import { DemoEntry, DemoGuide } from "./Demo";
import { Activity } from "./Activity";
import { Storage } from "./Storage";
import { useAccess, UserMenu, teamUrl } from "./Identity";
import { lazy, Suspense, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  assetUrl,
  boardUrl,
  homeUrl,
  libraryUrl,
  reviewUrl,
  projects,
  write,
  type Project,
  type Episode,
} from "./api";
import { NumberField, Modal, useSave, Actions, duration } from "./ui";

const Integrations = lazy(() =>
  import("./Integrations").then((m) => ({ default: m.Integrations })),
);

type Panel = {
  mode: "project" | "episode";
  project?: Project;
  episode?: Episode;
};
function LibraryEditor({ panel, close }: { panel: Panel; close: () => void }) {
  const { project: p, episode: e } = panel;
  const isProject = panel.mode === "project";
  const item = isProject ? p : e;
  const title = isProject
    ? item
      ? tr("编辑项目")
      : tr("新建项目")
    : item
      ? tr("编辑分集")
      : tr("新建分集");
  const { run, busy, error } = useSave();
  const url = isProject ? "/projects" : "/projects/" + p!.id + "/episodes";
  const path = (isProject ? "/projects/" : "/episodes/") + item?.id;
  async function archive() {
    if (
      !item ||
      !window.confirm(
        item.archived
          ? tr("恢复到制作列表？")
          : tr("归档后可随时恢复，全部分镜和素材都会保留。"),
      )
    )
      return;
    await run(async () => {
      await write(
        path +
          "/archive?revision=" +
          item.revision +
          "&archived=" +
          !item.archived,
      );
      location.href = isProject && !item.archived ? "/" : homeUrl(p!.id);
    });
  }
  return (
    <Modal title={title} close={close} busy={busy}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          const payload = Object.fromEntries(new FormData(event.currentTarget));
          if (
            typeof payload.first_episode === "string" &&
            !payload.first_episode.trim()
          )
            delete payload.first_episode;
          run(async () => {
            const saved = await write(
              item ? path + "?revision=" + item.revision : url,
              payload,
              item ? "PUT" : "POST",
            );
            location.href = saved.episode
              ? boardUrl(saved.episode) + "&upload=new"
              : isProject
                ? homeUrl(saved.id)
                : e
                  ? homeUrl(p!.id)
                  : boardUrl(saved.id);
          });
        }}
      >
        <section className="formGrid">
          {!isProject && (
            <>
              <NumberField
                label={tr("集号")}
                name="number"
                min={1}
                max={9999}
                defaultValue={
                  e?.number ??
                  Math.max(0, ...p!.episodes.map((x) => x.number)) + 1
                }
                required
              />
              <label>
                {tr("制作状态")}
                <select name="status" defaultValue={e?.status}>
                  {["分镜中", "制作中", "待审核", "已完成"].map((x) => (
                    <option key={x} value={x}>
                      {tr(x)}
                    </option>
                  ))}
                </select>
              </label>
            </>
          )}
          <label className="full">
            {isProject ? tr("项目名称") : tr("分集名称")}
            <input
              required
              maxLength={100}
              name="title"
              defaultValue={item?.title}
              placeholder={isProject ? tr("输入项目名称") : tr("本集标题")}
            />
          </label>
          <label className="full">
            {isProject ? tr("项目简介") : tr("本集梗概")}
            <textarea
              name={isProject ? "description" : "synopsis"}
              rows={4}
              maxLength={isProject ? 1000 : 2000}
              defaultValue={isProject ? p?.description : e?.synopsis}
            />
          </label>
          {isProject && !item && (
            <label className="full">
              {tr("第一集名称（选填）")}
              <input
                name="first_episode"
                maxLength={100}
                placeholder={tr("填写后同时创建第 1 集并打开上传镜头")}
              />
              <small>{tr("留空可先建项目，稍后添加分集。")}</small>
            </label>
          )}
        </section>
        <Actions
          busy={busy}
          error={error}
          close={close}
          label={item ? tr("保存") : title}
        >
          {item && (
            <button
              className="danger"
              type="button"
              disabled={busy}
              onClick={archive}
            >
              {item.archived ? tr("恢复") : tr("归档")}
              {isEnglish() ? " " : ""}
              {isProject ? tr("项目") : tr("分集")}
            </button>
          )}
        </Actions>
      </form>
    </Modal>
  );
}

function EpisodeRow({
  e,
  edit,
  archived,
  manage,
  make,
}: {
  e: Episode;
  manage: boolean;
  make: boolean;
  edit: () => void;
  archived: boolean;
}) {
  return (
    <article className="epRow">
      <a className="epLead" href={boardUrl(e.id)}>
        <div className="still">
          {e.cover ? (
            <img src={assetUrl(e.cover)} alt="" />
          ) : (
            <span>{tr("未出图")}</span>
          )}
          <time>{duration(e.frames)}</time>
        </div>
        <div>
          <div className="sub">
            {isEnglish()
              ? [
                  episodeLabel(String(e.number).padStart(2, "0")),
                  quantity(e.scenes, "场"),
                  quantity(e.shots, "镜"),
                ].join(" · ")
              : `第 ${String(e.number).padStart(2, "0")} 集 · ${e.scenes} 场 · ${e.shots} 镜`}
          </div>
          <h3>{e.title}</h3>
          {e.synopsis && <p className="sub">{e.synopsis}</p>}
        </div>
      </a>
      <span className="phase">{e.archived ? tr("已归档") : tr(e.status)}</span>
      <div className="progress">
        <div className="row">
          <span>{tr("双帧")}</span>
          <b>
            {e.pairs} / {e.shots}
          </b>
        </div>
        <div className="track">
          <div
            style={{ width: (e.pairs / Math.max(1, e.shots)) * 100 + "%" }}
          />
        </div>
        <small>
          {tr("已采用视频")}　{quantity(e.videos, "镜")}
        </small>
      </div>
      <div className="epActions">
        {manage && !archived && (
          <button
            onClick={edit}
            aria-label={
              isEnglish()
                ? "Edit episode " + e.number
                : "编辑第" + e.number + "集"
            }
          >
            {e.archived ? tr("恢复") : tr("编辑")}
          </button>
        )}
        {make && !archived && !e.archived && (
          <a className="uploadEntry" href={boardUrl(e.id) + "&upload=new"}>
            {tr("上传镜头")}
          </a>
        )}
        <a href={boardUrl(e.id)}>
          {archived || e.archived || !make ? tr("查看") : tr("进入分镜")} →
        </a>
      </div>
    </article>
  );
}
export function Home() {
  const { data, error, refetch } = useQuery({
    queryKey: ["projects"],
    queryFn: projects,
  });
  const { admin, roles: permissions } = useAccess();
  const [panel, open] = useState<Panel | undefined>(() =>
    admin && new URLSearchParams(location.search).get("new") === "project"
      ? { mode: "project" }
      : undefined,
  );
  const [activity, setActivity] = useState(false);
  const [connecting, setConnecting] = useState(
    new URLSearchParams(location.search).get("view") === "ai",
  );
  const [storage, showStorage] = useState(
    new URLSearchParams(location.search).get("view") === "storage",
  );
  const [q, search] = useState("");
  const [archived, setArchive] = useState(
    location.search.includes("archive=1"),
  );
  const [removed, setRemoved] = useState(false);
  const requested = new URLSearchParams(location.search).get("project");
  if (error)
    return (
      <main className="status">
        {error.message}{" "}
        <button onClick={() => refetch()}>{tr("重新加载")}</button>
      </main>
    );
  if (!data) return <main className="status">{tr("正在载入项目…")}</main>;
  const current =
    data.find((p) => p.id === requested) ?? data.find((p) => !p.archived);
  const demo = data.find((p) => p.is_demo);
  const manage = admin || permissions[current?.id ?? ""] === "制片";
  const make = manage || permissions[current?.id ?? ""] === "制作";
  const items = data.filter(
    (p) =>
      p.archived === archived &&
      p.title.toLowerCase().includes(q.trim().toLowerCase()),
  );
  const showDemoEntry =
    admin && (!demo || (demo !== current && !items.includes(demo)));
  const episodes = current?.episodes.filter((e) => !e.archived) ?? [];
  const banner =
    episodes.find((e) => e.banner)?.banner ||
    episodes.find((e) => e.cover)?.cover;
  const sum = (key: "shots" | "scenes" | "frames" | "pairs") =>
    episodes.reduce((a, b) => a + b[key], 0);
  const visible = current?.episodes.filter((e) => e.archived === removed) ?? [];
  const archivedCount = (current?.episodes.length ?? 0) - episodes.length;
  const newProject = () => open({ mode: "project" });
  return (
    <div className="home">
      <header className="studioBar homeBar">
        <div className="barInner">
          <h1 className="studioBrand" title={tr("AI 原生影像创作与协作平台")}>
            <img src="/zhiguang.svg" width="38" height="38" alt="" />
            {tr("织光")}
          </h1>
          {admin && (
            <nav className="workspaceTabs" aria-label={tr("工作室导航")}>
              <span aria-current="page">
                <Icon name="projects" />
                {tr("项目空间")}
              </span>
              <a href={teamUrl(current?.id)}>
                <Icon name="team" />
                {tr("团队权限")}
              </a>
              <button onClick={() => showStorage(true)}>
                <Icon name="cloud" />
                {tr("存储与加速")}
              </button>
            </nav>
          )}
          <div className="barEnd">
            {admin && (
              <button
                className="primary createAction"
                aria-label={tr("＋ 新建项目")}
                onClick={newProject}
              >
                <Icon name="plus" />
                {tr("新建项目")}
              </button>
            )}
            <UserMenu project={current?.id} home />
          </div>
        </div>
      </header>
      <div className="library">
        <section className="projects">
          <div className="row">
            <h3>{tr("项目空间")}</h3>
            <button className="plain" onClick={() => setArchive(!archived)}>
              {archived ? tr("返回项目") : tr("归档项目")}
            </button>
          </div>
          <input
            aria-label={tr("搜索项目")}
            placeholder={tr("搜索项目")}
            value={q}
            onChange={(e) => search(e.target.value)}
          />
          <div className="projectList">
            {items.map((p) => (
              <a
                key={p.id}
                href={homeUrl(p.id) + (p.archived ? "&archive=1" : "")}
                className={p === current ? "active" : ""}
              >
                <span>
                  {p.title}
                  {p.is_demo && <small className="demoTag">{tr("演示")}</small>}
                </span>
                <small>
                  {quantity(p.episodes.filter((e) => !e.archived).length, "集")}
                </small>
              </a>
            ))}
            {!items.length && (
              <small>
                {q
                  ? tr("未找到匹配项目")
                  : archived
                    ? tr("暂无归档项目")
                    : tr("暂无项目")}
              </small>
            )}
          </div>
          {current && showDemoEntry && <DemoEntry demo={demo} />}
        </section>
        <main>
          {!current && admin && !demo ? (
            <section className="cover demoWelcome">
              <img src="/api/v1/demo/cover" alt="" />
              <div className="coverBody">
                <div className="label">{tr("内置演示项目")}</div>
                <h2>{tr("潮汐线")}</h2>
                <div className="metrics">
                  {quantity(2, "集")}　·　{quantity(66, "镜")}　·　
                  {quantity(16, "项资产")}
                </div>
                <p>
                  {tr("查看分镜和关联资产，对比两版回片，完成第一次复审。")}
                </p>
                <div className="row">
                  <DemoEntry />
                  <small>{tr("可编辑，随时可以清除。")}</small>
                </div>
              </div>
            </section>
          ) : !current ? (
            <div className="empty">
              <h2>{tr("项目空间")}</h2>
              {admin ? (
                <>
                  <p>{tr("演示项目已归档，可打开后恢复或清除。")}</p>
                  <div className="row welcomeActions">
                    <button className="primary" onClick={newProject}>
                      {tr("＋ 新建项目")}
                    </button>
                    <DemoEntry demo={demo} />
                  </div>
                </>
              ) : (
                <p>{tr("暂无可访问的项目，请联系管理员分配角色。")}</p>
              )}
            </div>
          ) : (
            <>
              <section className="cover">
                {banner && <img src={assetUrl(banner)} alt="" />}
                <div className="coverBody">
                  <div className="label">
                    {current.is_demo ? tr("演示项目") : tr("项目概览")}
                    {current.archived && " · " + tr("已归档")}　 /　24 FPS
                  </div>
                  <h2>{current.title}</h2>
                  {current.description && <p>{current.description}</p>}
                  <div className="metrics">
                    {quantity(episodes.length, "集")}　·　
                    {quantity(sum("scenes"), "场")}　·　
                    {quantity(sum("shots"), "镜")}　·　{duration(sum("frames"))}
                  </div>
                  <nav className="projectShortcuts">
                    <a href={homeUrl(current.id) + "&view=overview"}>
                      <Icon name="shot" />
                      {tr("分镜总览")}
                    </a>
                    <a href={homeUrl(current.id) + "&view=materials"}>
                      <Icon name="versions" />
                      {tr("素材中心")}
                    </a>
                  </nav>
                  <nav>
                    {manage && (
                      <button
                        onClick={() =>
                          open({ mode: "project", project: current })
                        }
                      >
                        {current.archived ? tr("恢复项目") : tr("编辑项目")}
                      </button>
                    )}
                    {manage && (
                      <button onClick={() => setActivity(true)}>
                        {tr("生产记录")}
                      </button>
                    )}
                    {make && (
                      <button onClick={() => setConnecting(true)}>
                        {tr("AI 集成中心")}
                      </button>
                    )}
                    <a href={homeUrl(current.id) + "&view=media"}>
                      {tr("媒体管理")}
                    </a>
                    {current.original && (
                      <a href={boardUrl(current.original)}>
                        {tr("V10 原版审片台 ↗")}
                      </a>
                    )}
                  </nav>
                </div>
              </section>
              {current.is_demo && (
                <DemoGuide key={current.id} project={current} admin={admin} />
              )}
              {!current.archived && (
                <nav className="deskLinks" aria-label={tr("生产协作")}>
                  <a href={homeUrl(current.id) + "&view=desk"}>
                    <Icon name="assign" />
                    {tr("个人工作台")}
                  </a>
                  <a href={homeUrl(current.id) + "&view=schedule"}>
                    <Icon name="scene" />
                    {tr("团队排产")}
                  </a>
                  <a href={homeUrl(current.id) + "&view=inputs"}>
                    <Icon name="link" />
                    {tr("参考依赖")}
                  </a>
                  {(make || permissions[current.id] === "审核") && (
                    <a href={homeUrl(current.id) + "&view=generation"}>
                      <Icon name="scene" />
                      {tr("AI 生成")}
                    </a>
                  )}
                  <a href={homeUrl(current.id) + "&view=desk&tab=progress"}>
                    <Icon name="tasks" />
                    {tr("生产进度")}
                  </a>
                  <a href={homeUrl(current.id) + "&view=releases"}>
                    <Icon name="lock" />
                    {tr("交付中心")}
                  </a>
                  {manage && (
                    <a href={homeUrl(current.id) + "&view=collaboration"}>
                      <Icon name="team" />
                      {tr("外部协作")}
                    </a>
                  )}
                </nav>
              )}
              <nav className="productionNav">
                <a href={homeUrl(current.id) + "&view=tasks"}>
                  {tr("进度看板")}{" "}
                  <b>
                    {current.finished} / {current.tasks} {tr("完成")}
                  </b>
                </a>
                <a href={libraryUrl(current.id)}>
                  {tr("资产库")} <b>{current.resources}</b>
                </a>
                <a href={reviewUrl(current.id)}>
                  {tr("回片审核")}{" "}
                  <b>
                    {(current.reviews["待审核"] || 0) +
                      (current.reviews["待复审"] || 0)}{" "}
                    {tr("待审")}
                  </b>
                </a>
                <a href={reviewUrl(current.id) + "&filter=rework"}>
                  {tr("返工管理")}{" "}
                  <b>
                    {(current.reviews["待返工"] || 0) +
                      (current.reviews["返工中"] || 0)}{" "}
                    {tr("待处理")}
                  </b>
                </a>
              </nav>
              <div className="row sectionHead">
                <h2>{tr("分集管理")}</h2>
                {archivedCount > 0 && (
                  <button
                    className="plain"
                    onClick={() => setRemoved(!removed)}
                  >
                    {removed
                      ? tr("返回分集")
                      : tr("已归档 (") + archivedCount + ")"}
                  </button>
                )}
                {manage && !current.archived && (
                  <button
                    className="primary"
                    onClick={() => open({ mode: "episode", project: current })}
                  >
                    {tr("＋ 新建分集")}
                  </button>
                )}
              </div>
              {visible.map((e) => (
                <EpisodeRow
                  key={e.id}
                  e={e}
                  archived={current.archived}
                  manage={manage}
                  make={make}
                  edit={() =>
                    open({ mode: "episode", project: current, episode: e })
                  }
                />
              ))}
              {!visible.length && (
                <div className="empty">
                  {tr("还没有分集。")}
                  {manage &&
                    !current.archived &&
                    tr("点击「新建分集」开始制作。")}
                </div>
              )}
            </>
          )}
        </main>
      </div>
      {activity && manage && current && (
        <Activity
          key={current.id}
          project={current.id}
          close={() => setActivity(false)}
        />
      )}
      {connecting &&
        current &&
        make &&
        (!requested || current.id === requested) && (
          <Suspense fallback={null}>
            <Integrations
              key={current.id}
              project={current}
              close={() => {
                setConnecting(false);
                if (location.search.includes("view=ai"))
                  history.replaceState(null, "", homeUrl(current.id));
              }}
            />
          </Suspense>
        )}
      {storage && admin && (
        <Storage
          close={() => {
            showStorage(false);
            if (location.search.includes("view=storage"))
              history.replaceState(
                null,
                "",
                requested ? homeUrl(requested) : "/",
              );
          }}
        />
      )}
      {panel && (
        <LibraryEditor
          panel={panel}
          close={() => {
            open(undefined);
            if (location.search.includes("new=project"))
              history.replaceState(null, "", "/");
          }}
        />
      )}
    </div>
  );
}
