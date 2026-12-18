import { Flyout, Icon } from "./Navigation";
import { shotFieldLabel, tr, isEnglish, subtitle, quantity } from "./i18n";
import { UploadShots } from "./UploadShots";
import { UserMenu, useAccess } from "./Identity";
import { LinkPicker } from "./Catalog";
import { useState } from "react";
import {
  type Board,
  type Shot,
  write,
  homeUrl,
  boardUrl,
  reviewUrl,
  libraryUrl,
  revisionQuery,
} from "./api";
import { NumberField, Actions, Modal, useSave } from "./ui";
import { MediaPanel } from "./MediaPanel";

type Mode = "links" | "new" | "edit" | "media" | "scene" | "removed";
type Context = { board: Board; shot?: Shot; close: () => void };
const groups = [
  ["画面与表演", "动作", "首帧", "尾帧", "景别与机位", "运镜", "角色", "台词"],
  [
    "声音与连戏",
    "录音方式",
    "声画偏移",
    "声音切点",
    "接法",
    "核对",
    "参考编号",
  ],
  ["生成参数", "首图提示", "尾图提示", "H3提示", "随机种子", "候选生成帧"],
] as const;

function reload(board: Board, code?: string) {
  history.replaceState(null, "", boardUrl(board.id) + (code ? "#" + code : ""));
  location.reload();
}
function Sheet({
  board: initialBoard,
  shot: initialShot,
  close,
  mode,
}: Context & { mode: Exclude<Mode, "media" | "links"> }) {
  const { run, error, busy } = useSave();
  // Keep the draft and its revision together if the board refreshes in another tab.
  const [{ board, shot }] = useState({
    board: initialBoard,
    shot: initialShot,
  });
  const x = mode === "edit" ? shot : undefined;
  const scene = board.scenes.find((s) => s.k === shot?.场);
  const [target, choose] = useState(scene?.k ?? board.allScenes?.[0]?.k ?? "");
  const [frames, setFrames] = useState(x?.净帧 ?? 96);
  const [tab, show] = useState(0);
  const prefix = "/episodes/" + board.id;
  const suffix = revisionQuery(board.revision);
  const [dirty, setDirty] = useState(false);
  const cancel = () => {
    if (!dirty || confirm(tr("放弃尚未保存的修改？"))) close();
  };
  const names = {
    edit: tr("编辑分镜 ·") + " " + shot?.镜号,
    new: tr("新增分镜"),
    scene: tr("编辑场次 ·") + " " + scene?.k,
    removed: tr("已移出的分镜"),
  };
  const group = board.rows.filter((r) => r.场 === x?.场);
  const position = (id: string, action: string) =>
    run(async () => {
      if (
        action === "remove" &&
        !confirm(tr("从本集移出这条分镜？可以在「已移出」中恢复。"))
      )
        return;
      const result = await write(
        prefix + "/shots/" + id + "/position" + suffix + "&action=" + action,
      );
      reload(
        board,
        action === "remove"
          ? board.rows.find((r) => r.id !== id)?.镜号
          : result.code,
      );
    });
  const sceneFields = (current = mode === "scene" ? scene : undefined) => (
    <>
      <label className="full">
        {tr("场名")}
        <input
          required
          name="title"
          maxLength={100}
          defaultValue={current?.title}
        />
      </label>
      <label className="full">
        {tr("场次目标")}
        <textarea name="aim" defaultValue={current?.aim} />
      </label>
      <label>
        {tr("轴线")}
        <textarea name="axis" defaultValue={current?.axis} />
      </label>
      <label>
        {tr("连戏")}
        <textarea name="state" defaultValue={current?.state} />
      </label>
    </>
  );

  return (
    <Modal
      wide={mode === "edit" || mode === "new"}
      title={names[mode]}
      busy={busy}
      close={cancel}
    >
      {mode === "removed" ? (
        <section className="recovered">
          {board.removed?.map((s) => (
            <div className="row" key={s.id}>
              <span>
                {s.code}　{s.action}
              </span>
              <button disabled={busy} onClick={() => position(s.id, "restore")}>
                {tr("恢复")}
              </button>
            </div>
          ))}
          {error && <p role="alert">{error}</p>}
        </section>
      ) : (
        <form
          onChange={() => setDirty(true)}
          onSubmit={(e) => {
            e.preventDefault();
            const data: Record<string, unknown> = Object.fromEntries(
              new FormData(e.currentTarget),
            );
            run(async () => {
              if (mode === "scene") {
                await write(prefix + "/scenes/" + scene!.k + suffix, data);
                reload(board, shot?.镜号);
                return;
              }
              if (!target) {
                data.场次 = {
                  title: data.title,
                  aim: data.aim,
                  axis: data.axis,
                  state: data.state,
                };
                for (const key of ["title", "aim", "axis", "state"])
                  delete data[key];
              } else data.场 = target;
              const saved = await write(
                prefix +
                  "/shots" +
                  (x ? "/" + x.id : "") +
                  revisionQuery(board.revision, x),
                data,
                x ? "PUT" : "POST",
              );
              reload(board, saved.code);
            });
          }}
        >
          <section className="formGrid">
            {mode === "scene" ? (
              sceneFields()
            ) : (
              <>
                {!x && (
                  <label className="full">
                    {tr("所属场次")}
                    <select
                      value={target}
                      onChange={(e) => choose(e.target.value)}
                    >
                      {board.allScenes?.map((s) => (
                        <option value={s.k} key={s.k}>
                          {s.k}　{s.title}
                        </option>
                      ))}
                      <option value="">{tr("＋ 新建场次")}</option>
                    </select>
                  </label>
                )}
                {!target && (
                  <>
                    <label>
                      {tr("场号")}
                      <input
                        name="场"
                        required
                        pattern="[a-zA-Z0-9_\-]+"
                        maxLength={32}
                        placeholder={tr("例如 1A")}
                      />
                    </label>
                    {sceneFields()}
                  </>
                )}
                <label>
                  {tr("镜号")}
                  <input
                    name="镜号"
                    required
                    pattern="[a-zA-Z0-9_\-]+"
                    title={tr("可输入字母、数字、下划线或短横线")}
                    maxLength={32}
                    defaultValue={x?.镜号}
                    placeholder={tr("例如 A01")}
                  />
                </label>
                <NumberField
                  label={`${tr("净帧 ·")} ${(frames / 24).toFixed(2)} ${tr("秒")}`}
                  name="净帧"
                  required
                  min={1}
                  max={86400}
                  value={frames || ""}
                  onChange={(e) => setFrames(Number(e.target.value))}
                />
                <div className="tabs full">
                  {groups.map(([name], i) => (
                    <button
                      type="button"
                      key={name}
                      className={tab === i ? "on" : ""}
                      onClick={() => show(i)}
                    >
                      {tr(name)}
                    </button>
                  ))}
                </div>
                {groups.map(([name, ...fields], i) => (
                  <div key={name} className="groupFields" hidden={tab !== i}>
                    {fields.map((f) => {
                      if (f === "随机种子" || f === "候选生成帧") {
                        return (
                          <NumberField
                            key={f}
                            label={tr(f)}
                            name={f}
                            min={0}
                            required
                            max={
                              f === "随机种子" ? Number.MAX_SAFE_INTEGER : 86400
                            }
                            defaultValue={
                              x?.[f] ?? (f === "候选生成帧" ? 124 : 0)
                            }
                            onInvalid={() => show(i)}
                          />
                        );
                      }
                      const prompt = f.endsWith("提示");
                      return (
                        <label
                          className={prompt || f === "动作" ? "full" : ""}
                          key={f}
                        >
                          {shotFieldLabel(f)}
                          <textarea
                            name={f}
                            placeholder={
                              f === "核对"
                                ? tr("例如，切到近景时，演员仍用左手端杯。")
                                : undefined
                            }
                            rows={prompt ? 4 : 2}
                            maxLength={12000}
                            defaultValue={x?.[f] ?? ""}
                          />
                        </label>
                      );
                    })}
                  </div>
                ))}
                {x?.工作流 && (
                  <small className="full">
                    {tr(
                      "修改画面、生成参数、台词、时长或镜号后，本稿将取消原试拍工作流关联。原版不受影响。",
                    )}
                  </small>
                )}
              </>
            )}
          </section>
          <Actions
            close={cancel}
            busy={busy}
            error={error}
            label={mode === "new" ? tr("添加分镜") : tr("保存修改")}
          >
            {x && (
              <>
                <button
                  type="button"
                  className="danger"
                  disabled={busy}
                  onClick={() => position(x.id, "remove")}
                >
                  {tr("移出")}
                </button>
                <button
                  type="button"
                  title={tr("在本场内前移")}
                  disabled={dirty || busy || group[0] === x}
                  onClick={() => position(x.id, "earlier")}
                >
                  {tr("前移")}
                </button>
                <button
                  type="button"
                  title={tr("在本场内后移")}
                  disabled={dirty || busy || group.at(-1) === x}
                  onClick={() => position(x.id, "later")}
                >
                  {tr("后移")}
                </button>
              </>
            )}
          </Actions>
        </form>
      )}
    </Modal>
  );
}

export function Tools({
  board,
  shot,
  stop,
}: {
  board: Board;
  shot?: Shot;
  stop: () => void;
}) {
  const { manage, make } = useAccess(board.project);
  const [mode, open] = useState<Mode>();
  const [upload, setUpload] = useState<"新建镜头" | "已有镜头" | null>(() =>
    new URLSearchParams(location.search).has("upload") ? "新建镜头" : null,
  );
  const close = () => open(undefined);
  const edit = (name: Mode) => {
    stop();
    open(name);
  };
  const project = board.project!;
  const writable = make && !board.archived;
  const versions = shot?.versions?.length ?? 0;
  const nav = (
    <>
      <span aria-current="page">
        <Icon name="scene" />
        {tr("分镜台")}
      </span>
      <a href={homeUrl(project) + "&view=overview"}>
        <Icon name="shot" />
        {tr("分镜总览")}
      </a>
      <a href={homeUrl(project) + "&view=materials"}>
        <Icon name="versions" />
        {tr("素材中心")}
      </a>
      <a href={libraryUrl(project)}>
        <Icon name="assets" />
        {tr("资产库")}
      </a>
      <a href={reviewUrl(project, shot?.id)}>
        <Icon name="review" />
        {tr("回片审核")}
      </a>
      <a href={homeUrl(project) + "&view=tasks"}>
        <Icon name="tasks" />
        {tr("进度看板")}
      </a>
    </>
  );
  const metrics = (
    <>
      <span>{board.fps} fps</span>
      <span>{board.summary.total}</span>
      <span>{quantity(board.scenes.length, "场")}</span>
      <span>{quantity(board.rows.length, "镜")}</span>
      <span>
        {isEnglish()
          ? "Images · " + board.summary.pics
          : board.summary.pics + " 张原图"}
      </span>
      <span>
        {isEnglish()
          ? "Test candidates · " + board.summary.trial
          : board.summary.trial + " 组试拍候选"}
      </span>
    </>
  );
  const secondaryActions = (dismiss?: () => void) => {
    const choose = (name: Mode) => {
      dismiss?.();
      edit(name);
    };
    return (
      <>
        {shot && (
          <>
            <button onClick={() => choose("links")}>
              <Icon name="link" />
              {tr("关联资产")}
            </button>
            <button onClick={() => choose("scene")}>
              <Icon name="scene" />
              {tr("编辑场次")}
            </button>
            {manage && (
              <a
                href={
                  homeUrl(project) +
                  "&view=tasks&new=1&episode=" +
                  board.id +
                  "&shot=" +
                  shot.id
                }
              >
                <Icon name="assign" />
                {tr("分配任务")}
              </a>
            )}
          </>
        )}
        {!!board.removed?.length && (
          <button onClick={() => choose("removed")}>
            <Icon name="removed" />
            {tr("已移出")} {board.removed.length}
          </button>
        )}
      </>
    );
  };
  return (
    <>
      <header className="studioBar boardBar">
        <div className="barInner">
          <div className="boardHeading">
            <a
              className="backToEpisodes"
              href={homeUrl(project)}
              title={tr("← 分集管理")}
              aria-label={tr("← 分集管理")}
            >
              <Icon name="back" />
            </a>
            <div className="boardSummary">
              <h1>
                <b title={board.title}>{board.title}</b>
                <span title={subtitle(board.subtitle)}>
                  {subtitle(board.subtitle)}
                </span>
              </h1>
              <div className="boardMetrics">{metrics}</div>
            </div>
            <Flyout
              className="boardJump"
              onOpen={stop}
              label={tr("项目导航")}
              trigger={
                <>
                  <span>{tr("项目导航")}</span>
                  <Icon name="down" />
                </>
              }
            >
              {() => (
                <>
                  <div className="boardInfo">
                    {board.title} · {subtitle(board.subtitle)}
                    <div className="boardMetrics">{metrics}</div>
                  </div>
                  {nav}
                </>
              )}
            </Flyout>
          </div>
          <nav className="workspaceTabs" aria-label={tr("项目导航")}>
            {nav}
          </nav>
          <UserMenu project={project} onOpen={stop} />
        </div>
        {writable ? (
          <div className="actionStrip">
            <nav className="tools" aria-label={tr("分镜操作")}>
              {shot && (
                <>
                  <span
                    className="currentShot"
                    title={tr("当前镜号") + " · " + shot.镜号}
                  >
                    <Icon name="shot" />
                    <span>{shot.镜号}</span>
                  </span>
                  <button
                    onClick={() => edit("edit")}
                    title={tr("编辑分镜")}
                    aria-label={tr("编辑分镜")}
                  >
                    <Icon name="edit" />
                    <span>{tr("编辑分镜")}</span>
                  </button>
                  <button
                    className="versionEntry"
                    onClick={() => edit("media")}
                    title={tr("素材版本")}
                    aria-label={tr("素材版本 ·") + " " + versions}
                  >
                    <Icon name="versions" />
                    <span>
                      {tr("素材版本")}
                      <span className="versionDot"> · </span>
                    </span>
                    <span className="versionCount">{versions}</span>
                  </button>
                </>
              )}
              {(shot || !!board.removed?.length) && (
                <>
                  <div className="secondaryTools">{secondaryActions()}</div>
                  <Flyout
                    className="moreTools"
                    label={tr("更多操作")}
                    onOpen={stop}
                    trigger={<Icon name="more" />}
                  >
                    {secondaryActions}
                  </Flyout>
                </>
              )}
              <div className="createTools">
                <button
                  className="uploadEntry"
                  title={tr("上传镜头")}
                  aria-label={tr("上传镜头")}
                  onClick={() => {
                    stop();
                    setUpload(shot ? "已有镜头" : "新建镜头");
                  }}
                >
                  <Icon name="upload" />
                  <span>{tr("上传镜头")}</span>
                </button>
                <button
                  className="primary createAction"
                  aria-label={tr("＋ 新增分镜")}
                  onClick={() => edit("new")}
                >
                  <Icon name="plus" />
                  {tr("新增分镜")}
                </button>
              </div>
            </nav>
          </div>
        ) : (
          <div className="boardAccess">
            <Icon name="lock" />
            {tr(board.archived ? "已归档" : "分镜只读")}
          </div>
        )}
      </header>
      {writable && upload && (
        <UploadShots
          board={board}
          shot={shot}
          initial={upload}
          close={() => {
            setUpload(null);
            history.replaceState(null, "", boardUrl(board.id) + location.hash);
          }}
        />
      )}
      {mode === "links" ? (
        shot && <LinkPicker board={board} shot={shot} close={close} />
      ) : mode === "media" && shot ? (
        <MediaPanel board={board} shot={shot} close={close} />
      ) : mode && mode !== "media" ? (
        <Sheet board={board} shot={shot} mode={mode} close={close} />
      ) : null}
    </>
  );
}
