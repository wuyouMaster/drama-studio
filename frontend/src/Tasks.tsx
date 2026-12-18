import { tr, quantity, isEnglish, episodeLabel, locale } from "./i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { boardUrl, homeUrl, read, reviewUrl, write } from "./api";
import { Actions, Modal, useSave } from "./ui";
import { Icon } from "./Navigation";
import { type Person, useAccess, UserMenu } from "./Identity";

export type ScheduledShot = {
  id: string;
  code: string;
  shot_revision: number;
  scene: string;
  action: string;
  poster: string | null;
  required: boolean;
  ready_video: boolean;
  inputs: {
    status: string;
    ready: boolean;
    done: number;
    total: number;
    missing: string[];
  };
};

export type Episode = {
  id: string;
  number: number;
  title: string;
  archived: boolean;
  revision: number;
  scenes: { code: string; title: string }[];
  shots: ScheduledShot[];
};
type Delivery = { id: string; number: number; name: string; review: string };
export type Task = {
  id: string;
  title: string;
  revision: number;
  status: string;
  details: string;
  stage: string;
  priority: string;
  owner_id: string | null;
  start_date: string | null;
  due: string | null;
  prerequisite_stage: string | null;
  prerequisites: string[];
  check_inputs: boolean;
  blockers: string[];
  board_id: string | null;
  shot_id: string | null;
  code: string | null;
  version_id: string | null;
  requirement: "说明" | "视频";
  delivery: Delivery | null;
  needs_assignment: boolean;
  history: {
    at: string;
    by: string;
    action: string;
    message: string;
    delivery_id?: string;
    delivery_number?: number;
    shot_id?: string;
  }[];
};
export type Data = {
  title: string;
  archived: boolean;
  tasks: Task[];
  members: Person[];
  episodes: Episode[];
};
const columns = ["待开始", "进行中", "待验收", "已完成"];
export const stages = [
  "策划",
  "剧本",
  "分镜",
  "资产",
  "视频",
  "声音",
  "剪辑",
  "审核",
  "交付",
  "其他",
];
export const taskTitle = (task: Task) =>
  isEnglish() && task.version_id
    ? task.title.replace(/ · 视频返工$/, " · Video rework")
    : isEnglish() &&
        task.title === task.code + " · " + task.stage &&
        task.history.some((h) => h.action === "批量派工")
      ? task.code + " · " + stageName(task.stage)
      : task.title;
export const stageName = (stage: string) =>
  isEnglish() && stage === "审核" ? "Review" : tr(stage);
const params = new URLSearchParams(location.search);
export const active = (t: Task) =>
  t.status !== "已取消" && t.status !== "已完成";
export const late = (t: Task) =>
  !!t.due && active(t) && new Date(t.due + "T23:59:59").getTime() < Date.now();
export const assignees = (data: Data, video: boolean) =>
  data.members.filter(
    (m) => m.role !== "只读" && (!video || m.role !== "审核"),
  );
export const nameOf = (data: Data, t: Task) =>
  t.needs_assignment
    ? tr("待接手")
    : data.members.find((m) => m.id === t.owner_id)?.name ||
      (t.owner_id ? tr("成员已停用或移除") : tr("未分配"));
function scope(data: Data, t: Task) {
  const e = data.episodes.find((e) => e.id === t.board_id);
  return e
    ? episodeLabel(e.number) + (t.code ? " · " + t.code : " · " + e.title)
    : tr("整个项目");
}
export function DependencyFields({
  data,
  stage,
  task,
  hasShot,
  checkDefault = false,
}: {
  data: Data;
  stage: string;
  task?: Task;
  hasShot: boolean;
  checkDefault?: boolean;
}) {
  const [selected, setSelected] = useState(task?.prerequisites ?? []);
  const [query, search] = useState("");
  const locked = task?.status === "待验收";
  const available = data.tasks.filter(
    (t) =>
      t.id !== task?.id && t.status !== "已取消" && !selected.includes(t.id),
  );
  const options = available.filter((t) =>
    [taskTitle(t), scope(data, t), nameOf(data, t)]
      .join(" ")
      .toLowerCase()
      .includes(query.toLowerCase().trim()),
  );
  const cancelled = selected.some(
    (id) => data.tasks.find((t) => t.id === id)?.status === "已取消",
  );
  const [before, setBefore] = useState(task?.prerequisite_stage || "");
  return (
    <details
      className="full taskDependencies"
      open={
        checkDefault ||
        (!!task &&
          !!(task.check_inputs || task.prerequisite_stage || selected.length))
      }
    >
      <summary>
        <Icon name="link" />
        {tr("开工依赖")}
        <small>{locked ? tr("待验收时不可变更") : tr("前置任务与资产")}</small>
      </summary>
      {hasShot && (
        <>
          <label className="taskCheck">
            <input
              type="checkbox"
              name="check_inputs"
              defaultChecked={task?.check_inputs ?? checkDefault}
              disabled={locked}
            />
            {tr("要求本镜资产就绪")}
          </label>
          <label>
            {tr("同镜前置工序")}
            <select
              name="prerequisite_stage"
              disabled={locked}
              value={stage === before ? "" : before}
              onChange={(e) => setBefore(e.target.value)}
            >
              <option value="">{tr("无工序限制")}</option>
              {stages
                .filter((s) => s !== stage)
                .map((s) => (
                  <option value={s} key={s}>
                    {stageName(s)}
                  </option>
                ))}
            </select>
          </label>
          {before && before !== stage && (
            <small>{tr("前置工序缺失或未完成时，将阻止开工。")}</small>
          )}
        </>
      )}
      {!locked && (
        <label>
          {tr("添加前置任务")}
          <input
            type="search"
            placeholder={tr("查任务、镜号、成员")}
            value={query}
            onChange={(e) => search(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.preventDefault();
            }}
          />
          <select
            value=""
            aria-label={tr("选择前置任务")}
            disabled={!options.length}
            onChange={(e) => {
              const id = e.target.value;
              if (id) {
                setSelected([...selected, id]);
                search("");
              }
            }}
          >
            <option value="">
              {options.length ? tr("选择前置任务") : tr("没有匹配的任务")}
            </option>
            {options.map((t) => (
              <option key={t.id} value={t.id}>
                {scope(data, t)} · {taskTitle(t)} · {nameOf(data, t)} ·{" "}
                {tr(t.status)}
              </option>
            ))}
          </select>
        </label>
      )}
      {selected.map((id) => {
        const t = data.tasks.find((t) => t.id === id);
        return (
          <div key={id} className="dependencyRow">
            <input type="hidden" name="prerequisites" value={id} />
            <span>
              {t
                ? scope(data, t) + " · " + taskTitle(t) + " · " + tr(t.status)
                : tr("任务不可用")}
            </span>
            {!locked && (
              <button
                type="button"
                className="plain"
                onClick={() => setSelected(selected.filter((x) => x !== id))}
              >
                {tr("移除")}
              </button>
            )}
          </div>
        );
      })}
      {cancelled && (
        <small className="warn">
          {tr("前置任务已取消，请移除依赖或重新打开并完成任务。")}
        </small>
      )}
    </details>
  );
}
export function dependencyValues(form: FormData, task?: Task) {
  if (task?.status === "待验收")
    return {
      check_inputs: task.check_inputs,
      prerequisite_stage: task.prerequisite_stage,
      prerequisites: task.prerequisites,
    };
  return {
    check_inputs: form.has("check_inputs"),
    prerequisite_stage: form.get("prerequisite_stage") || null,
    prerequisites: form.getAll("prerequisites"),
  };
}

function Editor({
  data,
  task,
  path,
  close,
  saved,
}: {
  data: Data;
  task?: Task;
  path: string;
  close: () => void;
  saved: (id: string) => Promise<void>;
}) {
  const [revision] = useState(task?.revision);
  const [stage, setStage] = useState(
    task?.stage || (params.get("shot") ? "分镜" : "策划"),
  );
  const [requirement, setRequirement] = useState(task?.requirement ?? "说明");
  const video = stage === "视频" || requirement === "视频";
  const locked = task?.status === "待验收";
  const [episode, choose] = useState(
    task ? (task.board_id ?? "") : (params.get("episode") ?? ""),
  );
  const { run, busy, error } = useSave();
  const ep = data.episodes.find((x) => x.id === episode);
  const [shotId, setShotId] = useState(
    task ? (task.shot_id ?? "") : (params.get("shot") ?? ""),
  );
  const [start, setStart] = useState(task?.start_date ?? "");
  return (
    <Modal
      title={task ? tr("编辑任务") : tr("分配制作任务")}
      close={close}
      busy={busy}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          const body = {
            ...Object.fromEntries(form),
            board_id: episode || null,
            shot_id: locked ? task.shot_id : form.get("shot_id") || null,
            stage,
            requirement: video ? "视频" : "说明",
            start_date: start || null,
            due: form.get("due") || null,
            ...dependencyValues(form, task),
          };
          run(async () => {
            const r = await write(
              path + (task ? "/" + task.id + "?revision=" + revision : ""),
              body,
              task ? "PUT" : "POST",
            );
            await saved(r.id);
          });
        }}
      >
        <div className="formGrid">
          <label className="full">
            {tr("任务名称")}
            <input
              name="title"
              autoFocus
              required
              maxLength={100}
              defaultValue={task?.title}
              placeholder={tr("交付内容或需要解决的问题")}
            />
          </label>
          <label>
            {tr("制作环节")}
            <select
              name="stage"
              disabled={locked}
              value={stage}
              onChange={(e) => {
                setStage(e.target.value);
                setRequirement("说明");
              }}
            >
              {stages.map((s) => (
                <option key={s} value={s}>
                  {stageName(s)}
                </option>
              ))}
            </select>
          </label>
          <label>
            {tr("交付要求")}
            <select
              name="requirement"
              value={video ? "视频" : "说明"}
              disabled={locked || stage === "视频"}
              onChange={(e) =>
                setRequirement(e.target.value === "视频" ? "视频" : "说明")
              }
            >
              <option value="说明">{tr("文字说明")}</option>
              <option value="视频">{tr("绑定视频版本")}</option>
            </select>
          </label>
          {video && (
            <small className="full taskRequirement">
              {tr("视频任务须关联具体镜头，交付的版本审核通过后才能验收。")}
            </small>
          )}
          <label>
            {tr("负责人")}
            <select
              name="owner_id"
              required
              defaultValue={task?.owner_id ?? ""}
            >
              <option value="">{tr("选择项目成员")}</option>
              {assignees(data, video).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} · {m.username}
                </option>
              ))}
            </select>
          </label>
          <label>
            {tr("优先级")}
            <select name="priority" defaultValue={task?.priority}>
              <option value="普通">{tr("普通")}</option>
              <option value="紧急">{tr("紧急")}</option>
            </select>
          </label>
          <label>
            {tr("分集")}
            <select
              value={episode}
              required={video}
              disabled={locked}
              onChange={(e) => {
                choose(e.target.value);
                setShotId("");
              }}
            >
              <option value="">
                {video ? tr("请选择分集") : tr("整个项目")}
              </option>
              {data.episodes
                .filter((e) => !e.archived)
                .map((e) => (
                  <option value={e.id} key={e.id}>
                    {episodeLabel(e.number)} · {e.title}
                  </option>
                ))}
            </select>
          </label>
          <label>
            {tr("关联镜头")}
            <select
              name="shot_id"
              key={episode}
              disabled={!ep || locked}
              required={video}
              value={shotId}
              onChange={(e) => setShotId(e.target.value)}
            >
              <option value="">
                {video ? tr("请选择镜头") : tr("不限定镜头")}
              </option>
              {ep?.shots.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.code}
                </option>
              ))}
            </select>
          </label>
          <label>
            {tr("计划开始")}
            <input
              name="start_date"
              type="date"
              value={start}
              onChange={(e) => setStart(e.target.value)}
            />
          </label>
          <label>
            {tr("截止日期")}
            <input
              name="due"
              type="date"
              min={start || undefined}
              defaultValue={task?.due ?? ""}
            />
          </label>
          <DependencyFields
            stage={stage}
            data={data}
            task={task}
            hasShot={!!shotId}
          />
          <label className="full">
            {tr("制作要求")}
            <textarea
              rows={4}
              maxLength={4000}
              name="details"
              defaultValue={task?.details}
            />
          </label>
        </div>
        <Actions
          close={close}
          label={task ? tr("保存修改") : tr("分配任务")}
          error={error}
          busy={busy}
        />
      </form>
    </Modal>
  );
}
function Detail({
  task: t,
  data,
  project,
  path,
  close,
  edit,
  saved,
}: {
  task: Task;
  data: Data;
  project: string;
  path: string;
  close: () => void;
  edit: () => void;
  saved: (id: string) => Promise<void>;
}) {
  const { manage, user, role } = useAccess(project);
  const { busy, error, run } = useSave();
  const work =
    !t.needs_assignment &&
    (manage || (role !== "只读" && user.id === t.owner_id));
  const [message, type] = useState("");
  const [deliveryId, selectVideo] = useState("");
  const [assigning, setAssigning] = useState(false);
  const video = !t.version_id && t.requirement === "视频";
  const actions = [];
  if (work && t.status === "待开始") actions.push("开始制作");
  if (work && t.status === "进行中") actions.push("提交验收");
  if (manage && t.status === "待验收") {
    if (!t.needs_assignment) actions.push("验收通过");
    actions.push("退回修改");
  }
  if (manage) actions.push(active(t) ? "取消任务" : "重新打开");
  const episode = data.episodes.find((e) => e.id === t.board_id);
  const shot = episode?.shots.find((s) => s.id === t.shot_id);
  const valid = episode && !episode.archived && (!t.shot_id || shot);
  const submitVideo =
    video &&
    !data.archived &&
    work &&
    t.status === "进行中" &&
    !!valid &&
    !!shot;
  const versions = useQuery({
    queryKey: ["taskDeliveries", project, t.id, t.shot_id],
    queryFn: () => read<Delivery[]>(path + "/" + t.id + "/deliveries"),
    enabled: submitVideo,
    retry: false,
  });
  const selected = versions.data?.find((v) => v.id === deliveryId);
  const [uploading, setUploading] = useState(false);
  const refresh = async () => {
    await Promise.all([
      saved(t.id),
      ...(submitVideo ? [versions.refetch()] : []),
    ]);
  };
  const needsReview =
    video && t.status === "待验收" && t.delivery?.review !== "已通过";
  const canAssign = !data.archived && manage && active(t);
  const showAssign = canAssign && (assigning || t.needs_assignment);
  const owners = assignees(data, video || !!t.version_id).filter(
    (m) => m.id !== t.owner_id,
  );
  return (
    <Modal title={taskTitle(t)} close={close} busy={busy}>
      <section className="teamBody taskDetail">
        <div className="row">
          <span className="label">
            {stageName(t.stage)}　/　{tr(t.status)}
          </span>
          <span className={late(t) ? "warn" : ""}>
            {nameOf(data, t)}　{t.start_date && t.start_date + " → "}
            {t.due || tr("未定截止日")}
          </span>
        </div>
        <nav>
          {valid ? (
            <a href={boardUrl(episode.id) + (t.code ? "#" + t.code : "")}>
              {scope(data, t)} ↗
            </a>
          ) : (
            <small>
              {scope(data, t)}
              {episode ? " " + tr("· 已归档或移出") : ""}
            </small>
          )}
          {t.version_id && valid && (
            <a
              className="primary"
              href={reviewUrl(project, t.shot_id!, t.version_id)}
            >
              {tr("进入回片审核 →")}
            </a>
          )}
          {canAssign && !t.version_id && (
            <button disabled={busy} onClick={edit}>
              {tr("编辑任务")}
            </button>
          )}
          {canAssign && t.version_id && !t.needs_assignment && (
            <button disabled={busy} onClick={() => setAssigning(!assigning)}>
              {assigning ? tr("取消改派") : tr("改派任务")}
            </button>
          )}
        </nav>
        {showAssign && (
          <form
            className="taskHandoff"
            key={t.owner_id}
            onSubmit={(e) => {
              e.preventDefault();
              const owner_id = new FormData(e.currentTarget).get("owner_id");
              run(async () => {
                await write(
                  path + "/" + t.id + "/assign?revision=" + t.revision,
                  { owner_id },
                  "POST",
                );
                setAssigning(false);
                await saved(t.id);
              });
            }}
          >
            <label>
              {t.needs_assignment ? tr("待接手") : tr("新负责人")}
              <select name="owner_id" required defaultValue="" disabled={busy}>
                <option value="">{tr("选择项目成员")}</option>
                {owners.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} · {m.username}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="submit"
              className="primary"
              disabled={busy || !owners.length}
            >
              {t.needs_assignment ? tr("确认分配") : tr("确认改派")}
            </button>
          </form>
        )}
        {(t.prerequisites.length > 0 ||
          t.prerequisite_stage ||
          t.check_inputs ||
          t.blockers.length > 0) && (
          <div className="dependencyInfo">
            <div className="row">
              <b>{tr("开工依赖")}</b>
              {active(t) && (
                <span className={t.blockers.length ? "warn" : "label"}>
                  {t.blockers.length ? tr("被阻塞") : tr("已满足")}
                </span>
              )}
            </div>
            {t.blockers.length > 0 && (
              <p className="warn">{t.blockers.map(tr).join(" · ")}</p>
            )}
            {t.check_inputs && shot && (
              <a href={homeUrl(project) + "&view=inputs&shot=" + shot.id}>
                {tr("核对资产")} · {tr(shot.inputs.status)} ↗
              </a>
            )}
            {data.tasks
              .filter(
                (p) =>
                  t.prerequisites.includes(p.id) ||
                  (t.shot_id &&
                    p.shot_id === t.shot_id &&
                    p.stage === t.prerequisite_stage &&
                    p.status !== "已取消"),
              )
              .map((p) => (
                <a
                  href={homeUrl(project) + "&view=tasks&task=" + p.id}
                  key={p.id}
                >
                  {taskTitle(p)} · {nameOf(data, p)} · {tr(p.status)} ↗
                </a>
              ))}
            {t.prerequisite_stage && t.shot_id && (
              <a
                href={
                  homeUrl(project) +
                  "&view=schedule&shot=" +
                  t.shot_id +
                  "&stage=" +
                  encodeURIComponent(t.prerequisite_stage)
                }
              >
                {tr("同镜前置工序")} · {stageName(t.prerequisite_stage)} ↗
              </a>
            )}
          </div>
        )}
        {t.details && <p>{t.details}</p>}
        {video && (
          <section className="taskDelivery">
            <div className="row">
              <b>
                <Icon name="review" />
                {tr("交付视频")}
              </b>
              {valid && shot && (
                <a
                  href={reviewUrl(
                    project,
                    shot.id,
                    t.delivery?.id ?? selected?.id,
                  )}
                  target="_blank"
                  rel="noopener"
                >
                  {tr("回片审核")} ↗
                </a>
              )}
            </div>
            {t.delivery && (
              <div className="deliveryLine">
                <span>
                  V{t.delivery.number} · {tr(t.delivery.review)}
                </span>
                {t.delivery.name}
              </div>
            )}
            {needsReview && (
              <small className="warn">
                {t.delivery
                  ? tr("请先在回片审核中通过交付版本，再验收任务。")
                  : tr("请先退回修改，再调整环节、交付要求或镜头")}
              </small>
            )}
            {!t.delivery && !needsReview && !submitVideo && (
              <small>
                {active(t) && (!valid || !shot)
                  ? tr("视频交付任务必须指定分集和镜头")
                  : tr("尚未绑定视频版本")}
              </small>
            )}
            {submitVideo && episode && shot && (
              <>
                <select
                  name="delivery_id"
                  aria-label={tr("选择交付版本")}
                  value={selected?.id ?? ""}
                  disabled={busy || !versions.data?.length}
                  onChange={(e) => selectVideo(e.target.value)}
                >
                  <option value="">
                    {versions.isPending
                      ? tr("读取版本中…")
                      : versions.data?.length
                        ? tr("选择本镜已有版本")
                        : tr("暂无可提交的视频")}
                  </option>
                  {versions.data?.map((v) => (
                    <option key={v.id} value={v.id}>
                      V{v.number} · {tr(v.review)} · {v.name}
                    </option>
                  ))}
                </select>
                {versions.error && (
                  <small role="alert">{versions.error.message}</small>
                )}
                <details>
                  <summary>
                    <Icon name="plus" />
                    {tr("上传回片")}
                  </summary>
                  <form
                    className="taskUpload"
                    onSubmit={(e) => {
                      e.preventDefault();
                      const form = e.currentTarget;
                      const body = new FormData(form);
                      const url = `/episodes/${episode.id}/shots/${shot.id}/versions?slot=video&revision=${episode.revision}&shot_revision=${shot.shot_revision}`;
                      setUploading(true);
                      run(async () => {
                        const result = await write(url, body, "POST");
                        form.reset();
                        selectVideo(result.version ?? "");
                        await refresh();
                        form.closest("details")?.removeAttribute("open");
                      }).finally(() => setUploading(false));
                    }}
                  >
                    <label>
                      {tr("上传回片")} {tr("· MP4 / WebM，最大 1024 MB")}
                      <input
                        type="file"
                        name="file"
                        required
                        disabled={busy}
                        accept=".mp4,.webm"
                      />
                    </label>
                    <button type="submit" disabled={busy}>
                      {uploading ? tr("正在上传…") : tr("上传并选中")}
                    </button>
                  </form>
                </details>
                <small>{tr("上传后自动送审，请确认版本再提交验收。")}</small>
              </>
            )}
          </section>
        )}
        {error && (
          <p role="alert">
            {error}{" "}
            <button
              className="plain"
              disabled={busy}
              onClick={() => run(refresh)}
            >
              {tr("刷新")}
            </button>
          </p>
        )}
        {t.version_id ? (
          <small>{tr("返工状态随视频审核同步，请在回片页重交。")}</small>
        ) : (
          !data.archived &&
          actions.length > 0 && (
            <>
              <textarea
                aria-label={tr("处理说明")}
                value={message}
                onChange={(e) => type(e.target.value)}
                rows={3}
                maxLength={2000}
                placeholder={
                  manage
                    ? tr("填写交付说明、修改意见或取消原因")
                    : tr("填写交付说明或修改意见")
                }
              />
              <nav>
                {actions.map((action, i) => (
                  <button
                    key={action}
                    className={
                      i === 0 && action !== "取消任务" ? "primary" : ""
                    }
                    disabled={
                      busy ||
                      (t.blockers.length > 0 &&
                        ["开始制作", "提交验收", "验收通过"].includes(
                          action,
                        )) ||
                      (action === "提交验收" && video && !selected) ||
                      (action === "验收通过" && needsReview) ||
                      ((action === "取消任务" || action === "退回修改") &&
                        !message.trim())
                    }
                    onClick={() => {
                      if (
                        action === "取消任务" &&
                        !confirm(tr("取消此任务并保留记录？"))
                      )
                        return;
                      run(async () => {
                        await write(
                          path + "/" + t.id + "/actions?revision=" + t.revision,
                          {
                            action,
                            message,
                            delivery_id:
                              action === "提交验收" && video
                                ? selected?.id
                                : undefined,
                          },
                          "POST",
                        );
                        await saved(t.id);
                        type("");
                        selectVideo("");
                      });
                    }}
                  >
                    {tr(action)}
                  </button>
                ))}
              </nav>
            </>
          )
        )}
        <section className="history">
          <h3>{tr("任务记录")}</h3>
          {t.history.map((h, i) => (
            <article key={i}>
              <div className="row">
                <b>{tr(h.action)}</b>
                <small>
                  {h.by}　{new Date(h.at).toLocaleString(locale())}
                </small>
              </div>
              {h.delivery_id && h.shot_id && (
                <a
                  className="deliveryHistory"
                  href={reviewUrl(project, h.shot_id, h.delivery_id)}
                  target="_blank"
                  rel="noopener"
                >
                  {tr("交付视频")} V{h.delivery_number} ↗
                </a>
              )}
              <p>
                {isEnglish() &&
                ["分配任务", "更新任务", "批量派工"].includes(h.action)
                  ? h.message.replace(/ · 未定截止日$/, " · No due date")
                  : h.message}
              </p>
            </article>
          ))}
        </section>
      </section>
    </Modal>
  );
}
export function Tasks({ project }: { project: string }) {
  const { user, manage, role } = useAccess(project);
  const path = "/projects/" + project + "/tasks";
  const { data, error, refetch } = useQuery({
    queryKey: ["tasks", project],
    queryFn: () => read<Data>(path),
    refetchInterval: 20000,
    retry: false,
  });
  const [person, who] = useState("");
  const [ep, filter] = useState("");
  const [stage, change] = useState("");
  const [scopeFilter, tab] = useState("全部");
  const [q, search] = useState("");
  const [id, pick] = useState(params.get("task"));
  const [editing, edit] = useState(params.has("new"));
  if (!data)
    return (
      <main className="status">
        {error?.message || tr("正在打开进度看板…")}{" "}
        <a href="/">{tr("项目空间")}</a>
      </main>
    );
  const can = manage && !data.archived;
  const chosen = data.tasks.find((t) => t.id === id);
  const list = data.tasks
    .filter(
      (t) =>
        (scopeFilter === "已取消"
          ? t.status === "已取消"
          : t.status !== "已取消") &&
        (scopeFilter !== "我的任务" || t.owner_id === user.id) &&
        (scopeFilter !== "已逾期" || late(t)) &&
        (scopeFilter !== "待接手" || t.needs_assignment) &&
        (scopeFilter !== "被阻塞" || (active(t) && t.blockers.length > 0)) &&
        (!person || t.owner_id === person) &&
        (!ep || t.board_id === ep) &&
        (!stage || t.stage === stage) &&
        [taskTitle(t), t.details, t.code, nameOf(data, t)]
          .join(" ")
          .toLowerCase()
          .includes(q.trim().toLowerCase()),
    )
    .sort(
      (a, b) =>
        Number(late(b)) - Number(late(a)) ||
        Number(b.priority === "紧急") - Number(a.priority === "紧急") ||
        (a.due || "9999").localeCompare(b.due || "9999"),
    );
  const tasks = data.tasks.filter((t) => t.status !== "已取消");
  const waiting = tasks.filter((t) => t.needs_assignment).length;
  const done = tasks.filter((t) => t.status === "已完成").length;
  const percent = tasks.length ? Math.round((done / tasks.length) * 100) : 0;
  const show = (id: string | null) => {
    pick(id);
    edit(false);
    history.replaceState(
      null,
      "",
      homeUrl(project) + "&view=tasks" + (id ? "&task=" + id : ""),
    );
  };
  const saved = async (id: string) => {
    await refetch();
    show(id);
  };
  return (
    <>
      <header>
        <h1>
          {data.title} <span>{tr("进度看板")}</span>
        </h1>
        <nav>
          <a href={homeUrl(project)}>{tr("← 分集管理")}</a>
          <a href={homeUrl(project) + "&view=desk"}>{tr("个人工作台")}</a>
          <a href={homeUrl(project) + "&view=schedule"}>{tr("团队排产")}</a>
          <a href={reviewUrl(project)}>{tr("回片审核")}</a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="teamPage">
        <div className="row teamHeading">
          <h2>
            {tr("制作进度")}{" "}
            <small>
              {tr(role)}　/　{quantity(data.members.length, "位成员")}
            </small>
          </h2>
          {can && (
            <button
              className="primary"
              onClick={() => {
                pick(null);
                edit(true);
              }}
            >
              {tr("＋ 分配任务")}
            </button>
          )}
        </div>
        <section className="rollup">
          <div>
            <div className="row">
              <span>{tr("任务完成率")}</span>
              <b>{tasks.length ? percent + "%" : "—"}</b>
            </div>
            <div className="track">
              <div style={{ width: percent + "%" }} />
            </div>
            <small>
              {tasks.length
                ? tr("已完成") +
                  " " +
                  done +
                  " / " +
                  quantity(tasks.length, "项")
                : tr("尚未定义范围")}
            </small>
          </div>
          {[
            ["制作中", tasks.filter((t) => t.status === "进行中").length],
            ["待验收", tasks.filter((t) => t.status === "待验收").length],
            [
              "待处理返工",
              tasks.filter((t) => t.version_id && active(t)).length,
            ],
            ["已逾期", tasks.filter(late).length],
          ].map(([title, count]) => (
            <div key={title}>
              <small>{tr(String(title))}</small>
              <strong>{count}</strong>
            </div>
          ))}
        </section>
        <nav className="taskFilters tabs">
          {[
            "全部",
            "我的任务",
            ...(can ? ["待接手"] : []),
            "被阻塞",
            "已逾期",
            "已取消",
          ].map((x) => (
            <button
              key={x}
              aria-pressed={scopeFilter === x}
              className={scopeFilter === x ? "on" : ""}
              onClick={() => {
                tab(x);
                who("");
                if (x === "待接手") {
                  filter("");
                  change("");
                  search("");
                }
              }}
            >
              {tr(x)}
              {x === "待接手" && waiting > 0 && (
                <span className="handoffCount">{waiting}</span>
              )}
            </button>
          ))}
          <select
            aria-label={tr("筛选负责人")}
            value={person}
            onChange={(e) => {
              who(e.target.value);
              if (scopeFilter === "我的任务" || scopeFilter === "待接手")
                tab("全部");
            }}
          >
            <option value="">{tr("全部成员")}</option>
            {data.members.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
          <select
            aria-label={tr("筛选分集")}
            value={ep}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">{tr("全部分集")}</option>
            {data.episodes.map((e) => (
              <option key={e.id} value={e.id}>
                {episodeLabel(e.number)}
              </option>
            ))}
          </select>
          <select
            aria-label={tr("筛选环节")}
            value={stage}
            onChange={(e) => change(e.target.value)}
          >
            <option value="">{tr("全部环节")}</option>
            {[...stages, "返工"].map((x) => (
              <option key={x} value={x}>
                {stageName(x)}
              </option>
            ))}
          </select>
          <input
            type="search"
            aria-label={tr("搜索任务")}
            value={q}
            onChange={(e) => search(e.target.value)}
            placeholder={tr("查任务、镜号、成员")}
          />
        </nav>
        <section className="kanban">
          {(scopeFilter === "已取消" ? ["已取消"] : columns).map((status) => {
            const cards = list.filter((t) => t.status === status);
            return (
              <section key={status} className="lane">
                <div className="row">
                  <h3>{tr(status)}</h3>
                  <span>{cards.length}</span>
                </div>
                {cards.map((t) => (
                  <button
                    key={t.id}
                    className="ticket"
                    onClick={() => show(t.id)}
                  >
                    <div className="row">
                      <span className="label">{stageName(t.stage)}</span>
                      {active(t) && t.blockers.length > 0 && (
                        <span
                          className="warn"
                          title={t.blockers.map(tr).join(" · ")}
                        >
                          {tr("被阻塞")}
                        </span>
                      )}
                      {t.priority === "紧急" && (
                        <span className="warn">{tr("紧急")}</span>
                      )}
                    </div>
                    <h3>{taskTitle(t)}</h3>
                    <small>
                      {scope(data, t)}
                      {t.delivery && (
                        <>
                          {" "}
                          · V{t.delivery.number} · {tr(t.delivery.review)}
                        </>
                      )}
                    </small>
                    <div className="row">
                      <span className={t.needs_assignment ? "warn" : ""}>
                        {nameOf(data, t)}
                      </span>
                      <small className={late(t) ? "warn" : ""}>
                        {late(t) ? tr("逾期 ·") + " " : ""}
                        {t.due || tr("无截止日")}
                      </small>
                    </div>
                  </button>
                ))}
                {!cards.length && (
                  <div className="vacant">
                    {status === "待开始" && can && !data.tasks.length ? (
                      <button className="plain" onClick={() => edit(true)}>
                        {tr("＋ 分配首个任务")}
                      </button>
                    ) : (
                      tr("暂无任务")
                    )}
                  </div>
                )}
              </section>
            );
          })}
        </section>
        {can && editing ? (
          <Editor
            task={chosen}
            data={data}
            path={path}
            close={() => show(null)}
            saved={saved}
          />
        ) : (
          chosen && (
            <Detail
              key={chosen.id}
              task={chosen}
              data={data}
              project={project}
              path={path}
              edit={() => edit(true)}
              close={() => show(null)}
              saved={saved}
            />
          )
        )}
      </main>
    </>
  );
}
