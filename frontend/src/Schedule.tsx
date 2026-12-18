import { useLayoutEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  assetUrl,
  boardUrl,
  homeUrl,
  read,
  reviewUrl,
  write,
  requestId,
} from "./api";
import { episodeLabel, isEnglish, locale, quantity, tr } from "./i18n";
import { Icon } from "./Navigation";
import { useAccess, UserMenu } from "./Identity";
import {
  active,
  assignees,
  dependencyValues,
  DependencyFields,
  late,
  nameOf,
  stageName,
  stages,
  taskTitle,
  type Data,
  type Episode,
  type ScheduledShot,
  type Task,
} from "./Tasks";
import { Modal, useSave } from "./ui";
import "./schedule.css";

type Line = ScheduledShot & { episode: Episode; jobs: Task[] };
type Batch =
  | { kind: "shots"; episode: string; scene: string }
  | { kind: "tasks"; group: Line[]; stage: string }
  | { kind: "required"; group: Line[]; required: boolean };
type Preview = {
  preview: string;
  existing: number;
  created: number;
  ready: number;
  blocked: number;
  rows: {
    code: string;
    existing: boolean;
    id: string | null;
    blockers?: string[];
  }[];
};
const params = new URLSearchParams(location.search);
type Position = {
  project: string;
  actor: string;
  week?: boolean;
  first?: string;
  matrix?: {
    stage: string;
    ep: string;
    scene: string;
    filter: string;
    query: string;
    focus: string | null;
    checked: string[];
    page: number;
  };
  scroll?: { top: number; left: number; windowY: number };
};

// Each browser history entry owns its own place. Keep search text and shot IDs
// out of shared URLs, and never restore another account's or project's context.
function usePosition(project: string) {
  const { user } = useAccess(project);
  const [initial] = useState<Position>(() => {
    const old = history.state?.schedule;
    return old?.project === project && old?.actor === user.id
      ? old
      : { project, actor: user.id };
  });
  function store(patch: Partial<Position>) {
    const old = history.state?.schedule;
    const entry =
      old?.project === project && old?.actor === user.id ? old : initial;
    history.replaceState(
      { ...history.state, schedule: { ...entry, ...patch } },
      "",
    );
  }
  return { initial, store };
}

const taskUrl = (project: string, id: string) =>
  homeUrl(project) + "&view=tasks&task=" + id;
const today = () => {
  const d = new Date();
  return (
    d.getFullYear() +
    "-" +
    String(d.getMonth() + 1).padStart(2, "0") +
    "-" +
    String(d.getDate()).padStart(2, "0")
  );
};
const dateLabel = (iso: string) =>
  new Date(iso + "T12:00:00").toLocaleDateString(locale(), {
    month: "short",
    day: "numeric",
  });
const blocked = (t: Task) => active(t) && t.blockers.length > 0;

// Keep the producer's preview and the exact confirmation request together. Repeating
// a confirmation after a lost response reuses the same request ID and shot list.
function BatchDialog({
  project,
  data,
  batch,
  close,
  saved,
}: {
  project: string;
  data: Data;
  batch: Batch;
  close: () => void;
  saved: (message: string) => Promise<void>;
}) {
  const path = "/projects/" + project + "/planning/" + batch.kind;
  const [start, setStart] = useState(today());
  const [episode, setEpisode] = useState(
    batch.kind === "shots" ? batch.episode : "",
  );
  const ep = data.episodes.find((e) => e.id === episode);
  const [scene, setScene] = useState(batch.kind === "shots" ? batch.scene : "");
  const [preview, show] = useState<{
    result: Preview;
    body: object;
    owner?: string;
    range?: string;
  } | null>(null);
  const [skip, skipExisting] = useState(false);
  const { busy, error, run } = useSave();
  const title =
    batch.kind === "shots"
      ? tr(isEnglish() ? "按编号批量建镜" : "批量建镜")
      : batch.kind === "tasks"
        ? tr("批量派工")
        : tr("调整必交范围");
  const result = preview?.result;
  const confirm =
    result?.created && (batch.kind === "tasks" || !result.existing || skip);
  return (
    <Modal title={title} close={close} busy={busy}>
      <form
        className="planBatch"
        onSubmit={(e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          run(async () => {
            if (batch.kind === "required") {
              await write(path, {
                shot_ids: batch.group.map((s) => s.id),
                required: batch.required,
              });
              await saved(
                tr("已更新必交范围") +
                  " · " +
                  quantity(batch.group.length, "镜"),
              );
              return;
            }
            if (preview) {
              if (!confirm) return;
              const receipt = await write<Preview>(path, preview.body, "POST");
              await saved(
                batch.kind === "shots"
                  ? tr("已创建") + " " + quantity(receipt.created, "镜")
                  : tr("已派工") + " · " + quantity(receipt.created, "项"),
              );
              return;
            }
            const body =
              batch.kind === "shots"
                ? {
                    board_id: episode,
                    scene: scene || String(form.get("new_scene")).trim(),
                    ...(scene ? {} : { scene_title: form.get("scene_title") }),
                    first: String(form.get("first")).trim(),
                    count: Number(form.get("count")),
                    step: Number(form.get("step")),
                    frames: Number(form.get("frames")),
                    required: form.has("required"),
                  }
                : {
                    shot_ids: batch.group.map((s) => s.id),
                    stage: batch.stage,
                    owner_id: form.get("owner_id"),
                    start_date: start || null,
                    due: form.get("due") || null,
                    priority: form.get("priority"),
                    details: form.get("details"),
                    ...dependencyValues(form),
                  };
            const result = await write<Preview>(path, body, "POST");
            skipExisting(false);
            show({
              result,
              body: {
                ...body,
                preview: result.preview,
                request_id: requestId(),
                ...(batch.kind === "shots" ? { skip_existing: true } : {}),
              },
              owner: data.members.find((m) => m.id === form.get("owner_id"))
                ?.name,
              range: [start, form.get("due")].filter(Boolean).join(" → "),
            });
          });
        }}
      >
        <fieldset hidden={!!preview} disabled={busy || !!preview}>
          {batch.kind === "shots" ? (
            <div className="formGrid">
              <label className="full">
                {tr("分集")}
                <select
                  value={episode}
                  required
                  onChange={(e) => {
                    setEpisode(e.target.value);
                    setScene("");
                  }}
                >
                  {data.episodes
                    .filter((e) => !e.archived)
                    .map((e) => (
                      <option value={e.id} key={e.id}>
                        {episodeLabel(e.number)} · {e.title}
                      </option>
                    ))}
                </select>
              </label>
              <label className="full">
                {tr("场次")}
                <select
                  value={scene}
                  onChange={(e) => setScene(e.target.value)}
                >
                  <option value="">{tr("新建场次")}</option>
                  {ep?.scenes.map((s) => (
                    <option key={s.code} value={s.code}>
                      {s.code} · {s.title}
                    </option>
                  ))}
                </select>
              </label>
              {!scene && (
                <>
                  <label>
                    {tr("场号")}
                    <input
                      name="new_scene"
                      required
                      pattern="[a-zA-Z0-9_\-]+"
                      maxLength={32}
                      placeholder="SQ01"
                    />
                  </label>
                  <label>
                    {tr("场次名称")}
                    <input name="scene_title" required maxLength={100} />
                  </label>
                </>
              )}
              <label>
                {tr("起始镜号")}
                <input
                  name="first"
                  placeholder="B010"
                  required
                  pattern="[a-zA-Z0-9_\-]*[0-9]+"
                  maxLength={32}
                />
              </label>
              <label>
                {tr("镜头数量")}
                <input
                  name="count"
                  type="number"
                  required
                  defaultValue={3}
                  min={1}
                  max={300}
                />
              </label>
              <label>
                {tr("编号步长")}
                <input
                  name="step"
                  type="number"
                  required
                  min={1}
                  max={999999}
                  defaultValue={10}
                />
              </label>
              <label>
                {tr("每镜净帧")}
                <input
                  name="frames"
                  type="number"
                  required
                  min={1}
                  max={86400}
                  defaultValue={120}
                />
              </label>
              <small className="full">
                {tr(
                  "保留数字位数。以 B010 起号、步长为 10，会生成 B010、B020、B030。",
                )}
              </small>
              <label className="taskCheck full">
                <input type="checkbox" name="required" defaultChecked />
                {tr("计入必交镜头")}
              </label>
            </div>
          ) : batch.kind === "tasks" ? (
            <div className="formGrid">
              <div className="planIntro full">
                <b>
                  {stageName(batch.stage)} ·{" "}
                  {quantity(batch.group.length, "镜")}
                </b>
                <p>
                  {tr("只补缺项。已有同工序任务的镜头将跳过，阻塞项仍会分配。")}
                </p>
              </div>
              <label>
                {tr("负责人")}
                <select name="owner_id" required>
                  <option value="">{tr("选择项目成员")}</option>
                  {assignees(data, batch.stage === "视频").map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name} · {m.username}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {tr("优先级")}
                <select name="priority">
                  <option value="普通">{tr("普通")}</option>
                  <option value="紧急">{tr("紧急")}</option>
                </select>
              </label>
              <label>
                {tr("计划开始")}
                <input
                  type="date"
                  name="start_date"
                  value={start}
                  onChange={(e) => setStart(e.target.value)}
                />
              </label>
              <label>
                {tr("截止日期")}
                <input type="date" name="due" min={start || undefined} />
              </label>
              <DependencyFields
                stage={batch.stage}
                data={data}
                hasShot
                checkDefault={batch.stage === "视频"}
              />
              <label className="full">
                {tr("制作要求")}
                <textarea name="details" rows={2} maxLength={4000} />
              </label>
            </div>
          ) : (
            <div className="formGrid">
              <b className="full">
                {batch.required ? tr("计入必交镜头") : tr("移出必交范围")} ·{" "}
                {quantity(batch.group.length, "镜")}
              </b>
              <small className="full">
                {tr("仅改变画面就绪的统计范围，保留已有任务和素材。")}
              </small>
              <div className="planPreview full">
                {batch.group.map((s) => (
                  <div key={s.id}>
                    {episodeLabel(s.episode.number)} · {s.code}
                  </div>
                ))}
              </div>
            </div>
          )}
        </fieldset>
        {result && (
          <div className="formGrid" aria-live="polite">
            <div className="full planIntro">
              {batch.kind === "tasks" ? (
                <>
                  <b>
                    {stageName(batch.stage)} · {preview.owner}　{preview.range}
                  </b>
                  <div className="planSummary">
                    <span>
                      {tr("可开工")} {result.ready}
                    </span>
                    <span>
                      {tr("被阻塞")} {result.blocked}
                    </span>
                    <span>
                      {tr("已有")} {result.existing}
                    </span>
                  </div>
                </>
              ) : (
                <>
                  <b>
                    {ep && episodeLabel(ep.number)} · {scene || tr("新建场次")}
                  </b>
                  <div className="planSummary">
                    <span>
                      {tr("将新增")} {result.created}
                    </span>
                    <span>
                      {tr("镜号冲突")} {result.existing}
                    </span>
                  </div>
                </>
              )}
            </div>
            <div className="planPreview full">
              {result.rows.map((row) => (
                <div key={row.id || row.code}>
                  <b>
                    {batch.kind === "tasks"
                      ? episodeLabel(
                          batch.group.find((s) => s.id === row.id)!.episode
                            .number,
                        ) + " · "
                      : ""}
                    {row.code}
                  </b>
                  <span
                    className={
                      row.existing
                        ? "sub"
                        : row.blockers?.length
                          ? "warn"
                          : "label"
                    }
                  >
                    {row.existing
                      ? tr("已有，跳过")
                      : row.blockers?.length
                        ? row.blockers.map(tr).join(" · ")
                        : batch.kind === "tasks"
                          ? tr("可开工")
                          : tr("将新增")}
                  </span>
                </div>
              ))}
            </div>
            {batch.kind === "shots" &&
              result.existing > 0 &&
              result.created > 0 && (
                <label className="taskCheck full">
                  <input
                    type="checkbox"
                    checked={skip}
                    onChange={(e) => skipExisting(e.target.checked)}
                  />
                  {tr("跳过冲突，保留原镜头")}
                </label>
              )}
            {!result.created && (
              <small className="full">{tr("没有需要补齐的项目。")}</small>
            )}
          </div>
        )}
        <footer>
          {error && <p role="alert">{error}</p>}
          <div className="row">
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                if (preview) {
                  show(null);
                  run(async () => {});
                } else close();
              }}
            >
              {preview ? tr("返回修改") : tr("取消")}
            </button>
            <button
              type="submit"
              disabled={busy || (!!result && !confirm)}
              className="primary"
            >
              {busy
                ? tr("处理中…")
                : batch.kind === "required"
                  ? tr("确认修改")
                  : result
                    ? (batch.kind === "shots"
                        ? tr("确认建镜")
                        : tr("只补缺项")) +
                      " · " +
                      result.created
                    : batch.kind === "shots"
                      ? tr("预览镜号")
                      : tr("预览派工")}
            </button>
          </div>
        </footer>
      </form>
    </Modal>
  );
}

function offsetDate(iso: string, days: number) {
  const stamp = new Date(iso + "T00:00:00Z");
  stamp.setUTCDate(stamp.getUTCDate() + days);
  return stamp.toISOString().slice(0, 10);
}
function weekStart(iso: string) {
  return offsetDate(iso, -((new Date(iso + "T00:00:00Z").getUTCDay() + 6) % 7));
}
function Week({ data, project }: { data: Data; project: string }) {
  const { initial, store } = usePosition(project);
  const [first, setFirst] = useState(initial.first ?? weekStart(today()));
  useLayoutEffect(() => store({ first }), [first]);
  const [selection, select] = useState<{ id: string; day: string } | null>(
    null,
  );
  const days = Array.from({ length: 7 }, (_, i) => offsetDate(first, i));
  const current = today();
  const open = data.tasks.filter(active);
  const owners = [
    ...data.members.filter((m) => m.role !== "只读"),
    { id: "", name: tr("待接手") },
  ];
  const load = owners
    .map((member) => {
      const tasks = open.filter(
        (t) => member.id === (t.needs_assignment ? "" : t.owner_id),
      );
      const cells = [...days, ""].map((day) => ({
        day,
        items: tasks.filter((t) => {
          if (!day) return !t.start_date && !t.due;
          return (
            day >= (t.start_date || t.due || "9999") &&
            day <= (t.due || t.start_date || "")
          );
        }),
      }));
      return { ...member, tasks, cells };
    })
    .filter((m) => m.id || m.tasks.length);
  const selected = load.find((m) => m.id === selection?.id);
  const items = selected?.cells.find((c) => c.day === selection?.day)?.items;
  return (
    <>
      <div className="weekControl">
        <button
          onClick={() => setFirst(offsetDate(first, -7))}
          aria-label={tr("上一周")}
        >
          ‹
        </button>
        <input
          type="date"
          value={first}
          aria-label={tr("跳到日期")}
          min="0002-01-01"
          max="9998-12-31"
          onChange={(e) => {
            if (e.target.value && e.target.validity.valid)
              setFirst(weekStart(e.target.value));
          }}
        />
        <button
          onClick={() => setFirst(offsetDate(first, 7))}
          aria-label={tr("下一周")}
        >
          ›
        </button>
        <button onClick={() => setFirst(weekStart(current))}>
          {tr("本周")}
        </button>
        <small>
          {tr("全项目未完成任务，按起止日期逐日计数。仅填一端时计入当天。")}
        </small>
      </div>
      <div className="planGrid">
        <table className="crewWeek">
          <thead>
            <tr>
              <th>{tr("负责人")}</th>
              {days.map((day) => (
                <th key={day} className={current === day ? "planFocus" : ""}>
                  {new Date(day + "T12:00:00").toLocaleDateString(locale(), {
                    weekday: "short",
                  })}
                  <br />
                  {dateLabel(day)}
                </th>
              ))}
              <th>{tr("未排期")}</th>
            </tr>
          </thead>
          <tbody>
            {load.map((m) => (
              <tr key={m.id}>
                <th>
                  {m.name}
                  <small>{quantity(m.tasks.length, "项")}</small>
                </th>
                {m.cells.map(({ day, items }) => (
                  <td key={day} className={current === day ? "planFocus" : ""}>
                    {items.length ? (
                      <button
                        className={"planHeat heat" + Math.min(4, items.length)}
                        onClick={() => select({ id: m.id, day })}
                        aria-label={[
                          m.name,
                          day || tr("未排期"),
                          quantity(items.length, "项"),
                        ].join(" · ")}
                      >
                        {items.length}
                        {items.some(blocked) && (
                          <span title={tr("被阻塞")}>◆</span>
                        )}
                      </button>
                    ) : (
                      <span className="sub">—</span>
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <small className="weekLegend">
        <span>◆</span>
        {tr("含阻塞任务。点击数量查看具体任务。")}
      </small>
      {selected && items && selection && (
        <Modal
          title={selected.name + " · " + (selection.day || tr("未排期"))}
          close={() => select(null)}
        >
          <div className="weekList">
            {items.map((t) => (
              <a key={t.id} href={taskUrl(project, t.id)}>
                <b>{taskTitle(t)}</b>
                <small>
                  {stageName(t.stage)} · {tr(t.status)}　{t.start_date || "—"} →{" "}
                  {t.due || "—"}
                </small>
                {blocked(t) && (
                  <small className="warn">
                    {t.blockers.map(tr).join(" · ")}
                  </small>
                )}
              </a>
            ))}
          </div>
        </Modal>
      )}
    </>
  );
}

function Matrix({
  data,
  project,
  refresh,
}: {
  data: Data;
  project: string;
  refresh: () => Promise<unknown>;
}) {
  const { manage } = useAccess(project);
  const can = manage && !data.archived;
  const episodes = data.episodes.filter((ep) => !ep.archived);
  const [batch, open] = useState<Batch>();
  const [notice, notify] = useState("");
  const {
    initial: { matrix },
    store,
  } = usePosition(project);
  const [stage, setStage] = useState(
    matrix?.stage || stages.find((s) => s === params.get("stage")) || "视频",
  );
  const [ep, pickEpisode] = useState(matrix?.ep ?? params.get("episode") ?? "");
  const [scene, pickScene] = useState(matrix?.scene ?? "");
  const [filter, pickFilter] = useState(matrix?.filter ?? "");
  const [query, search] = useState(matrix?.query ?? "");
  const [focus, setFocus] = useState(
    matrix ? matrix.focus : params.get("shot"),
  );
  const [checked, check] = useState<string[]>(matrix?.checked ?? []);
  const [page, setPage] = useState(matrix?.page ?? 0);
  useLayoutEffect(() => {
    const save = () =>
      store({
        matrix: { stage, ep, scene, filter, query, focus, checked, page },
      });
    // Coalesce typing and selection changes, but flush before following a link.
    const timer = setTimeout(save, 150);
    const follow = (event: MouseEvent) => {
      if (event.target instanceof Element && event.target.closest("a[href]"))
        save();
    };
    document.addEventListener("click", follow, true);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("click", follow, true);
    };
  }, [stage, ep, scene, filter, query, focus, checked, page]);
  const episode = episodes.find((e) => e.id === ep);
  const grouped = new Map<string, Task[]>();
  const visibleStages = new Set([
    "分镜",
    "资产",
    "视频",
    "声音",
    "剪辑",
    "审核",
    stage,
  ]);
  for (const t of data.tasks) {
    if (!t.shot_id || t.status === "已取消") continue;
    visibleStages.add(t.stage);
    const jobs = grouped.get(t.shot_id) || [];
    jobs.push(t);
    grouped.set(t.shot_id, jobs);
  }
  const shownStages = [
    stage,
    ...[...stages, "返工"].filter((s) => s !== stage && visibleStages.has(s)),
  ];
  const shots = episodes
    .filter((e) => !ep || e.id === ep)
    .flatMap((e) =>
      e.shots.map((s) => ({ ...s, episode: e, jobs: grouped.get(s.id) ?? [] })),
    );
  const lines = shots.filter((s) => {
    if ((focus && s.id !== focus) || (scene && s.scene !== scene)) return false;
    if (filter === "未派工" && s.jobs.some((t) => t.stage === stage))
      return false;
    if (filter === "被阻塞" && !s.jobs.some(blocked)) return false;
    if (filter === "已逾期" && !s.jobs.some(late)) return false;
    if (filter === "缺少参考" && s.inputs.ready) return false;
    if (filter === "必交待就绪" && (!s.required || s.ready_video)) return false;
    if (filter === "非必交" && s.required) return false;
    const text = query.trim().toLowerCase();
    return (
      !text ||
      [s.action, s.code, ...s.jobs.map((t) => nameOf(data, t))]
        .join(" ")
        .toLowerCase()
        .includes(text)
    );
  });
  // Render one page at a time. Batch previews always cover the filtered or
  // checked scope, including choices on other pages.
  const size = 60;
  const pages = Math.ceil(lines.length / size);
  const current = Math.max(0, Math.min(page, pages - 1));
  const displayed = lines.slice(current * size, (current + 1) * size);
  const selected = new Set(checked);
  const picked = lines.filter((s) => selected.has(s.id));
  const scope = selected.size ? picked : lines;
  const selectPage = lines.length > 300;
  const selectable = selectPage ? displayed : lines;
  const selectedCount = selectable.filter((s) => selected.has(s.id)).length;
  const empty = scope.length === 0;
  const limit = scope.length > 300;
  const gaps = scope.filter(
    (s) => !s.jobs.some((t) => t.stage === stage),
  ).length;
  const change = () => {
    check([]);
    notify("");
    setFocus(null);
    setPage(0);
  };
  const clear = () => {
    change();
    pickEpisode("");
    pickScene("");
    pickFilter("");
    search("");
  };
  const choose = (s: Line, on: boolean) =>
    check((v) => (on ? [...v, s.id] : v.filter((id) => id !== s.id)));
  const setWork = (s: Line, phase: string) =>
    open({ kind: "tasks", stage: phase, group: [s] });
  const filters = !!(ep || scene || filter || query || focus);
  const addShots = () => {
    const target = episode || episodes[0];
    open({
      kind: "shots",
      episode: target.id,
      scene: scene || target.scenes[0]?.code || "",
    });
  };
  return (
    <>
      <div className="planFilters">
        <select
          value={ep}
          aria-label={tr("筛选分集")}
          onChange={(e) => {
            change();
            pickEpisode(e.target.value);
            pickScene("");
          }}
        >
          <option value="">{tr("全部分集")}</option>
          {episodes.map((e) => (
            <option key={e.id} value={e.id}>
              {episodeLabel(e.number)} · {e.title}
            </option>
          ))}
        </select>
        <select
          value={scene}
          aria-label={tr("筛选场次")}
          onChange={(e) => {
            change();
            pickScene(e.target.value);
          }}
          disabled={!episode}
        >
          <option value="">{tr("全部场次")}</option>
          {episode?.scenes.map((s) => (
            <option key={s.code} value={s.code}>
              {s.code} · {s.title}
            </option>
          ))}
        </select>
        <label>
          <span>{tr("工序")}</span>
          <select
            value={stage}
            aria-label={tr("排产工序")}
            onChange={(e) => {
              change();
              setStage(e.target.value);
            }}
          >
            {stages.map((s) => (
              <option key={s} value={s}>
                {stageName(s)}
              </option>
            ))}
          </select>
        </label>
        <select
          value={filter}
          aria-label={tr("排产筛选")}
          onChange={(e) => {
            change();
            pickFilter(e.target.value);
          }}
        >
          <option value="">{tr("全部镜头")}</option>
          {[
            "未派工",
            "被阻塞",
            "已逾期",
            "缺少参考",
            "必交待就绪",
            "非必交",
          ].map((f) => (
            <option value={f} key={f}>
              {f === "未派工" ? stageName(stage) + " · " : ""}
              {tr(f)}
            </option>
          ))}
        </select>
        <input
          type="search"
          value={query}
          onChange={(e) => {
            change();
            search(e.target.value);
          }}
          placeholder={tr("查镜号、动作或成员")}
          aria-label={tr("搜索排产")}
        />
        {filters && (
          <button className="plain" onClick={clear}>
            {tr("重置筛选")}
          </button>
        )}
        {can && !!episodes.length && (
          <button className="planAdd" onClick={addShots}>
            <Icon name="plus" />
            {tr(isEnglish() ? "按编号批量建镜" : "批量建镜")}
          </button>
        )}
      </div>
      {notice && (
        <p className="planNotice" role="status">
          {notice}
          <button
            className="plain"
            onClick={() => notify("")}
            aria-label={tr("关闭")}
          >
            ×
          </button>
        </p>
      )}
      <div className="planBar">
        <div>
          <b>
            {selected.size ? tr("已选") : tr("当前筛选")}{" "}
            {quantity(scope.length, "镜")}
          </b>
          <small>
            {stageName(stage)} · {tr("未派工")} {gaps}
          </small>
          {selected.size > 0 && (
            <button className="plain" onClick={() => check([])}>
              {tr("取消选择")}
            </button>
          )}
        </div>
        {can && !!lines.length && (
          <div>
            {limit && (
              <small className="warn">
                {tr("单次最多 300 镜，请勾选或缩小范围。")}
              </small>
            )}
            {picked.length > 0 && (
              <select
                value=""
                aria-label={tr("调整必交范围")}
                disabled={limit}
                onChange={(e) => {
                  if (e.target.value)
                    open({
                      kind: "required",
                      group: picked,
                      required: e.target.value === "yes",
                    });
                }}
              >
                <option value="">{tr("必交范围")}</option>
                <option value="yes">{tr("计入必交镜头")}</option>
                <option value="no">{tr("移出必交范围")}</option>
              </select>
            )}
            <button
              className="primary"
              disabled={limit || empty}
              onClick={() => open({ kind: "tasks", group: scope, stage })}
            >
              <Icon name="assign" />
              {picked.length ? tr("批量派工") : tr("按筛选派工")}
            </button>
          </div>
        )}
      </div>
      {!lines.length ? (
        <div className="empty">
          {!episodes.length ? (
            <a href={homeUrl(project)}>{tr("请先创建分集")} ↗</a>
          ) : filters ? (
            <button className="plain" onClick={clear}>
              {tr("没有匹配的镜头，重置筛选")}
            </button>
          ) : (
            tr("还没有镜头。")
          )}
        </div>
      ) : (
        <div className="planGrid" key={current}>
          <table className="shotMatrix">
            <thead>
              <tr>
                <th>
                  {can && (
                    <input
                      type="checkbox"
                      aria-label={tr(selectPage ? "选择本页" : "选择筛选结果")}
                      title={tr(selectPage ? "选择本页" : "选择筛选结果")}
                      checked={selectedCount === selectable.length}
                      ref={(el) => {
                        if (el)
                          el.indeterminate =
                            selectedCount > 0 &&
                            selectedCount < selectable.length;
                      }}
                      onChange={(e) => {
                        const ids = new Set(selectable.map((s) => s.id));
                        check(
                          e.target.checked
                            ? [...new Set([...selected, ...ids])]
                            : checked.filter((id) => !ids.has(id)),
                        );
                      }}
                    />
                  )}
                  {tr("镜头")}
                </th>
                <th>{tr("资产依赖")}</th>
                {shownStages.map((s) => (
                  <th className={s === stage ? "planFocus" : ""} key={s}>
                    {stageName(s)}
                  </th>
                ))}
                <th>{tr("画面就绪")}</th>
              </tr>
            </thead>
            <tbody>
              {displayed.map((s) => {
                const completed = s.jobs.filter(
                  (t) => t.status === "已完成",
                ).length;
                return (
                  <tr
                    key={s.id}
                    className={selected.has(s.id) ? "planPicked" : ""}
                  >
                    <th>
                      <div className="shotLead">
                        {can && (
                          <input
                            type="checkbox"
                            aria-label={
                              tr("选择镜头") +
                              " " +
                              episodeLabel(s.episode.number) +
                              " " +
                              s.code
                            }
                            checked={selected.has(s.id)}
                            onChange={(e) => choose(s, e.target.checked)}
                          />
                        )}
                        {s.poster ? (
                          <img loading="lazy" src={assetUrl(s.poster)} alt="" />
                        ) : (
                          <div className="planNoFrame">
                            <Icon name="shot" />
                          </div>
                        )}
                        <a
                          href={boardUrl(s.episode.id) + "#" + s.code}
                          title={s.action}
                        >
                          <b>{s.code}</b>
                          <small>
                            {episodeLabel(s.episode.number)} · {s.scene}
                          </small>
                          {s.jobs.length > 0 && (
                            <span
                              className="planMeter"
                              title={
                                tr("已完成") +
                                " " +
                                completed +
                                "/" +
                                s.jobs.length
                              }
                            >
                              <span
                                style={{
                                  width:
                                    (100 * completed) / s.jobs.length + "%",
                                }}
                              />
                            </span>
                          )}
                        </a>
                      </div>
                    </th>
                    <td>
                      <a
                        className={
                          "planInputs " + (s.inputs.ready ? "" : "wait")
                        }
                        href={homeUrl(project) + "&view=inputs&shot=" + s.id}
                        title={s.inputs.missing.map(tr).join(" · ")}
                      >
                        {tr(s.inputs.status)} ↗
                        {!!s.inputs.total && (
                          <small>
                            {s.inputs.done} / {s.inputs.total}
                          </small>
                        )}
                      </a>
                    </td>
                    {shownStages.map((phase) => {
                      const jobs = s.jobs.filter((t) => t.stage === phase);
                      return (
                        <td
                          key={phase}
                          className={phase === stage ? "planFocus" : ""}
                        >
                          {jobs.length ? (
                            jobs.map((t) => (
                              <a
                                key={t.id}
                                href={taskUrl(project, t.id)}
                                title={[
                                  taskTitle(t),
                                  t.start_date,
                                  t.due,
                                  ...t.blockers.map(tr),
                                ]
                                  .filter(Boolean)
                                  .join(" · ")}
                                className={
                                  "planJob " +
                                  (blocked(t) || late(t) || t.needs_assignment
                                    ? "hold"
                                    : t.status === "已完成"
                                      ? "done"
                                      : t.status === "进行中"
                                        ? "doing"
                                        : t.status === "待验收"
                                          ? "reviewing"
                                          : "")
                                }
                              >
                                <b>{nameOf(data, t)}</b>
                                <small>
                                  {blocked(t) ? tr("被阻塞") : tr(t.status)}
                                  {t.due && " · " + t.due.slice(5)}
                                </small>
                              </a>
                            ))
                          ) : can && phase !== "返工" ? (
                            <button
                              className="planVacancy"
                              aria-label={[
                                tr("派工"),
                                episodeLabel(s.episode.number),
                                s.code,
                                stageName(phase),
                              ].join(" ")}
                              onClick={() => setWork(s, phase)}
                            >
                              <Icon name="plus" />
                            </button>
                          ) : (
                            <span className="sub">—</span>
                          )}
                        </td>
                      );
                    })}
                    <td>
                      <a href={reviewUrl(project, s.id)}>
                        {tr(s.ready_video ? "已采用" : "待采用")} ↗
                      </a>
                      <small>{tr(s.required ? "必交" : "非必交")}</small>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {pages > 1 && (
        <div className="planPages">
          <button disabled={current === 0} onClick={() => setPage(current - 1)}>
            {tr("上一页")}
          </button>
          <small>
            {current + 1} / {pages}
          </small>
          <button
            disabled={current >= pages - 1}
            onClick={() => setPage(current + 1)}
          >
            {tr("下一页")}
          </button>
        </div>
      )}
      {batch && (
        <BatchDialog
          batch={batch}
          data={data}
          project={project}
          close={() => open(undefined)}
          saved={async (message) => {
            await refresh();
            check([]);
            notify(message);
            open(undefined);
          }}
        />
      )}
    </>
  );
}

export function Schedule({ project }: { project: string }) {
  const { data, error, refetch } = useQuery({
    queryKey: ["tasks", project],
    queryFn: () => read<Data>("/projects/" + project + "/tasks"),
    refetchInterval: 20000,
    retry: false,
  });
  const { initial, store } = usePosition(project);
  const [week, showWeek] = useState(
    initial.week ?? params.get("tab") === "week",
  );
  const main = useRef<HTMLElement>(null);
  const loaded = !!data;
  useLayoutEffect(() => {
    if (!loaded) return;
    const grid = () =>
      main.current?.querySelector<HTMLElement>(".planGrid:not([hidden] *)");
    if (initial.scroll) {
      grid()?.scrollTo(initial.scroll.left, initial.scroll.top);
      window.scrollTo(0, initial.scroll.windowY);
    }
    // Capture both axes of the active grid just before leaving this document.
    const save = () => {
      const el = grid();
      store({
        scroll: {
          left: el?.scrollLeft ?? 0,
          top: el?.scrollTop ?? 0,
          windowY: window.scrollY,
        },
      });
    };
    const follow = (e: MouseEvent) => {
      if (e.target instanceof Element && e.target.closest("a[href]")) save();
    };
    document.addEventListener("click", follow, true);
    let timer: number;
    const scroll = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(save, 150);
    };
    document.addEventListener("scroll", scroll, true);
    return () => {
      document.removeEventListener("click", follow, true);
      window.clearTimeout(timer);
      document.removeEventListener("scroll", scroll, true);
    };
  }, [loaded]);
  useLayoutEffect(() => store({ week }), [week]);
  if (!data)
    return (
      <main className="status">
        {error?.message || tr("载入排产…")}{" "}
        <a href={homeUrl(project)}>{tr("返回项目空间")}</a>
      </main>
    );
  return (
    <>
      <header className="scheduleHead">
        <h1>
          {data.title} <span>{tr("团队排产")}</span>
        </h1>
        <nav>
          <a href={homeUrl(project)}>{tr("← 分集管理")}</a>
          <a href={homeUrl(project) + "&view=desk"}>{tr("个人工作台")}</a>
          <a href={homeUrl(project) + "&view=tasks"}>{tr("进度看板")}</a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main ref={main} className="teamPage planPage">
        <div className="row teamHeading">
          <h2>{week ? tr("成员负荷") : tr("镜头工序表")}</h2>
          <div className="planTabs">
            <button aria-pressed={!week} onClick={() => showWeek(false)}>
              <Icon name="scene" />
              {tr("镜头排产")}
            </button>
            <button aria-pressed={week} onClick={() => showWeek(true)}>
              <Icon name="team" />
              {tr("成员周历")}
            </button>
          </div>
        </div>
        {error && <p role="alert">{error.message}</p>}
        <div hidden={week}>
          <Matrix data={data} project={project} refresh={refetch} />
        </div>
        {week && <Week data={data} project={project} />}
      </main>
    </>
  );
}
