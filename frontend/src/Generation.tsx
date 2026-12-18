import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { boardUrl, homeUrl, read, write, reviewUrl, requestId } from "./api";
import { tr, episodeLabel, quantity } from "./i18n";
import { UserMenu } from "./Identity";
import { Icon } from "./Navigation";
import { Actions, Modal, useSave } from "./ui";
import {
  Accounts,
  Balance,
  CostInput,
  amount,
  cost,
  unitLabel,
  units,
  when,
  type Unit,
} from "./GenerationLedger";
import "./generation.css";

type Shot = {
  id: string;
  episode: number;
  board: string;
  code: string;
  scene: string;
  action: string;
  dialogue: string;
  prompt: string;
  seconds: number;
  revision: number;
  inputs: string;
  refs: string[];
};
type Job = {
  id: string;
  group: string;
  shot_id: string;
  code: string;
  episode: number;
  stage: "draft" | "final";
  index: number;
  seed: number;
  seconds: number;
  unit: Unit;
  quote: number | null;
  actual: number | null;
  prompt: string;
  dialogue: string;
  executor: string;
  mode: string;
  submission_id: string;
  refs: string[];
  external_id: string;
  revision: number;
  state: string;
  detail: string;
  creator: string;
  approver: string;
  created: string;
  expires: string | null;
  token_active: boolean;
  changed: boolean;
  parent_id: string | null;
  retry_of: string | null;
  fingerprint: string;
  checksum: string;
  version_id: string | null;
  history: { at: string; by: string; action: string; reason: string }[];
};
type Studio = {
  title: string;
  archived: boolean;
  make: boolean;
  check: boolean;
  manage: boolean;
  executor: {
    mode: "local" | "http";
    name: string;
    enabled: boolean;
    lookup: boolean;
  };
  shots: Shot[];
  jobs: Job[];
};
const tabs = { preview: "镜头预演", queue: "生成任务", accounts: "预算与对账" };
const actions = {
  drafts: "预估三版费用",
  refine: "选为精制",
  retry: "单项补做",
  approve: "批准并执行",
  quote: "重新报价",
  reject: "驳回申请",
  cancel: "取消任务",
  query: "查询原单",
  reconcile: "人工核账",
  absent: "确认未接单",
  fetch: "重新取回",
  revoke: "撤销回调授权",
  deliver: "提交回片审核",
};
type Action = keyof typeof actions;
type DialogState =
  | { action: "drafts"; shot: Shot }
  | { action: Exclude<Action, "drafts">; jobs: Job[] };
type Work = {
  project: string;
  path: string;
  data: Studio;
  open: (id: string) => void;
  ask: (step: DialogState) => void;
};
const active = ["排队中", "提交中", "生成中", "取回中"];
const pending = ["待报价", "待复核", "待审批"];
const attention = ["待核账", "取回失败", "失败"];
const variant = (job: Job) => ["A", "B", "C"][job.index - 1];
const name = (job: Job) =>
  tr(job.stage === "final" ? "精制" : "低清候选") + " " + variant(job);
const label = (job: Job) =>
  [episodeLabel(job.episode), job.code, name(job)].join(" · ");
const eligible = (job: Job) =>
  job.state === "待审批" && job.quote !== null && !job.changed;
const total = (jobs: Job[]) => jobs.reduce((sum, j) => sum + (j.quote ?? 0), 0);
const playable = (job: Job) => job.state === "成功" && !!job.checksum;
const finalInProgress = (job: Job) =>
  job.stage === "final" && !["失败", "已取消", "已驳回"].includes(job.state);
const videoUrl = (path: string, job: Job) =>
  "/api/v1" + path + "/" + job.id + "/video";

function Badge({ job }: { job: Job }) {
  return (
    <span
      className={
        "genBadge " +
        (attention.includes(job.state) || job.changed
          ? "genWarn"
          : playable(job)
            ? "genMint"
            : "")
      }
    >
      {tr(job.version_id ? "已送审" : job.state)}
    </span>
  );
}

export function Generation({ project }: { project: string }) {
  const initial = new URLSearchParams(location.search).get("job");
  const [tab, navigate] = useState<keyof typeof tabs>(
    initial ? "queue" : "preview",
  );
  const [jobId, select] = useState(initial);
  const [dialog, ask] = useState<DialogState>();
  const [current, setCurrent] = useState("");
  const [picks, pick] = useState<Record<string, string>>({});
  function choose(shot: string, take: string) {
    setCurrent(shot);
    if (take) pick((old) => ({ ...old, [shot]: take }));
  }
  const path = "/projects/" + project + "/generation";
  const client = useQueryClient();
  const { data, error, refetch, isFetching } = useQuery({
    queryKey: ["generation", project],
    queryFn: () => read<Studio>(path),
    refetchInterval: (q) =>
      q.state.data?.jobs.some((j) => active.includes(j.state)) ? 2000 : 15000,
    retry: false,
  });
  function visit(next: keyof typeof tabs, id: string | null = null) {
    navigate(next);
    select(id);
    history.replaceState(
      null,
      "",
      homeUrl(project) +
        "&view=generation" +
        (id ? "&job=" + encodeURIComponent(id) : ""),
    );
  }
  async function refresh() {
    await Promise.all([
      refetch(),
      client.invalidateQueries({ queryKey: ["generationLedger", path] }),
    ]);
  }
  function complete(id?: string) {
    if (dialog?.action === "drafts" && id) choose(dialog.shot.id, id);
    else if (id) visit("queue", id);
    ask(undefined);
  }
  const open = (id: string) => visit("queue", id);
  const work = data && { project, path, data, open, ask };
  return (
    <>
      <header className="deskHeader genHead">
        <h1>
          {data?.title} <span>{tr("AI 生成")}</span>
        </h1>
        <nav>
          <a href={homeUrl(project)}>{tr("← 项目空间")}</a>
          <a href={reviewUrl(project)}>{tr("回片审核")}</a>
          <a href={homeUrl(project) + "&view=inputs"}>{tr("参考依赖")}</a>
          <UserMenu project={project} />
        </nav>
      </header>
      <main className="genPage genStack">
        {error && (
          <p role="alert">
            {error.message} <button onClick={refresh}>{tr("刷新")}</button>
          </p>
        )}
        {!error && data && work && (
          <>
            <div className="row genBar">
              <nav>
                {(Object.keys(tabs) as (keyof typeof tabs)[]).map(
                  (k) =>
                    (k !== "accounts" || data.manage) && (
                      <button
                        key={k}
                        aria-pressed={k === tab}
                        onClick={() => visit(k)}
                      >
                        {tr(tabs[k])}
                      </button>
                    ),
                )}
              </nav>
              <nav>
                <small
                  className={data.executor.mode === "http" ? "genWarn" : ""}
                >
                  {data.archived
                    ? tr("已归档")
                    : !data.executor.enabled
                      ? tr("执行器已停用")
                      : data.executor.mode === "local"
                        ? tr("本地模拟 · 不会实际扣费")
                        : tr(data.executor.name) +
                          " · " +
                          tr("外部服务可能产生费用")}
                </small>
                <button
                  className="plain"
                  disabled={isFetching}
                  onClick={refresh}
                >
                  {tr("刷新")}
                </button>
              </nav>
            </div>
            {tab === "preview" && (
              <Preview
                {...work}
                current={current}
                picks={picks}
                choose={choose}
              />
            )}
            {tab === "queue" && <Queue {...work} id={jobId} />}
            {tab === "accounts" && data.manage && (
              <Accounts
                path={path}
                archived={data.archived}
                items={new Map(data.jobs.map((j) => [j.id, label(j)]))}
                open={open}
              />
            )}
            {dialog && (
              <Confirm
                {...work}
                dialog={dialog}
                refresh={refresh}
                done={complete}
              />
            )}
          </>
        )}
      </main>
    </>
  );
}

// Keep dialogue in the browser. Never send a line to a cloud speech voice.
function Player({
  path,
  job,
  speak,
  sequence,
  end,
}: {
  path: string;
  job: Job;
  speak?: boolean;
  sequence?: boolean;
  end?: () => void;
}) {
  const [failed, setFailed] = useState(false);
  const [playing, setPlaying] = useState(false);
  const dialogue = job.dialogue;
  useEffect(() => {
    if (!speak || !playing || !dialogue) return;
    const voice = speechSynthesis
      .getVoices()
      .find(
        (v) =>
          v.localService &&
          v.lang.startsWith(/[\u3400-\u9fff]/.test(dialogue) ? "zh" : "en"),
      );
    if (!voice) return;
    const line = new SpeechSynthesisUtterance(dialogue);
    line.voice = voice;
    speechSynthesis.speak(line);
    return () => speechSynthesis.cancel();
  }, [playing, speak, dialogue]);
  return (
    <div className="genMonitor">
      <video
        controls
        playsInline
        preload="metadata"
        aria-label={label(job)}
        src={videoUrl(path, job)}
        autoPlay={sequence}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={end}
        onError={() => setFailed(true)}
      />
      {failed ? (
        <p role="alert">{tr("视频读取失败，请刷新或检查播放权限。")}</p>
      ) : (
        dialogue && <p className="genCaption">{dialogue}</p>
      )}
    </div>
  );
}

function Preview({
  path,
  data,
  open,
  ask,
  current,
  picks,
  choose,
}: Work & {
  current: string;
  picks: Record<string, string>;
  choose: (shot: string, take: string) => void;
}) {
  const [search, find] = useState("");
  const [speak, voice] = useState(false);
  const [voices, enableVoices] = useState(false);
  const [sequence, play] = useState<Job[]>([]);
  useEffect(() => {
    if (!window.speechSynthesis) return;
    const available = () =>
      enableVoices(speechSynthesis.getVoices().some((v) => v.localService));
    available();
    speechSynthesis.addEventListener("voiceschanged", available);
    return () =>
      speechSynthesis.removeEventListener("voiceschanged", available);
  }, []);
  if (!data.shots.length)
    return <p className="genBlank">{tr("请先在分集管理中添加分镜。")}</p>;
  const ep =
    data.shots.find((s) => s.id === current)?.episode ?? data.shots[0].episode;
  const shots = data.shots.filter((s) => s.episode === ep);
  const visible = shots.filter((s) =>
    [s.code, s.action, s.scene]
      .join(" ")
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  );
  const drafts = new Map<string, Job[]>();
  // A previously approved choice is a useful default when reopening the project.
  const selected = new Map(
    data.jobs.filter(finalInProgress).map((j) => [j.group, j.parent_id]),
  );
  const replaced = new Set(data.jobs.map((j) => j.retry_of));
  for (const job of data.jobs) {
    if (job.stage !== "draft" || job.episode !== ep || replaced.has(job.id))
      continue;
    if (!drafts.has(job.shot_id)) drafts.set(job.shot_id, []);
    drafts.get(job.shot_id)!.push(job);
  }
  const shot = shots.find((s) => s.id === current) ?? shots[0];
  const blocked = ["缺参考", "待复核"].includes(shot.inputs);
  const takes = drafts.get(shot.id) ?? [];
  const groups = [...new Set(takes.map((j) => j.group))];
  const group = takes.find((j) => j.id === picks[shot.id])?.group ?? groups[0];
  const batch = takes
    .filter((j) => j.group === group)
    .sort((a, b) => a.index - b.index);
  const job =
    batch.find((j) => j.id === picks[shot.id]) ??
    batch.find((j) => j.id === selected.get(group)) ??
    batch.find(playable) ??
    batch[0];
  const selectable = batch.filter(eligible);
  const finals = job
    ? data.jobs.filter((j) => j.group === group && j.stage === "final")
    : [];
  const reel = shots.flatMap((s) => {
    const playableTakes = drafts.get(s.id)?.filter(playable) ?? [];
    const id = picks[s.id];
    return (
      playableTakes.find((j) => j.id === id) ??
      playableTakes.find(
        (j) => j.id === selected.get(playableTakes[0].group),
      ) ??
      playableTakes[0] ??
      []
    );
  });
  function jump(shotId: string, take = "", next: Job[] = []) {
    play(next);
    choose(shotId, take);
  }
  function run(next: Job[]) {
    if (!next.length) play([]);
    else jump(next[0].shot_id, next[0].id, next);
  }
  return (
    <div className="genLayout">
      <section className="genRail genStack">
        <div className="row">
          <select
            aria-label={tr("分集")}
            value={ep}
            onChange={(e) => {
              jump(
                data.shots.find((s) => s.episode === Number(e.target.value))!
                  .id,
              );
              find("");
            }}
          >
            {[...new Set(data.shots.map((s) => s.episode))].map((n) => (
              <option key={n} value={n}>
                {episodeLabel(n)}
              </option>
            ))}
          </select>
          <small>{quantity(shots.length, "镜")}</small>
        </div>
        <input
          type="search"
          placeholder={tr("搜索镜号或动作")}
          value={search}
          onChange={(e) => find(e.target.value)}
        />
        <div className="genList">
          {visible.map((s) => (
            <button
              key={s.id}
              aria-current={s.id === shot.id}
              onClick={() => jump(s.id, picks[s.id])}
            >
              <div className="row">
                <b>{s.code}</b>
                <small>{s.seconds} s</small>
              </div>
              <span>{s.action || s.scene}</span>
              {drafts.has(s.id) && (
                <small className="genMint">
                  {quantity(drafts.get(s.id)!.filter(playable).length, "项")} ·{" "}
                  {tr("可播放")}
                </small>
              )}
            </button>
          ))}
          {!visible.length && <small>{tr("没有匹配的分镜")}</small>}
        </div>
      </section>
      <section className="genStack">
        <div className="row">
          <div>
            <small>
              {episodeLabel(ep)} · {shot.scene}
            </small>
            <h2>
              {shot.code}{" "}
              <a href={boardUrl(shot.board)}>{tr("分镜审片台")} ↗</a>
            </h2>
          </div>
          <nav>
            <button
              disabled={!reel.length}
              onClick={() => run(sequence.length ? [] : reel)}
            >
              <Icon name="review" />
              {sequence.length
                ? tr("结束连看")
                : tr("逐镜连看") + " · " + reel.length}
            </button>
            {!data.archived && data.make && (
              <button
                className="primary"
                disabled={!data.executor.enabled || blocked}
                onClick={() => ask({ action: "drafts", shot })}
              >
                <Icon name="plus" />
                {tr("新建三版候选")}
              </button>
            )}
          </nav>
        </div>
        {blocked && (
          <p className="genWarn">
            {tr(shot.inputs)} · {tr("请先核对镜头的参考依赖")}
          </p>
        )}
        <div className="genStage">
          <div className="genStack">
            {job && playable(job) ? (
              <Player
                key={job.id + String(!!sequence.length)}
                job={job}
                path={path}
                speak={speak}
                sequence={!!sequence.length}
                end={() => run(sequence.slice(1))}
              />
            ) : (
              <div className="genMonitor genWaiting">
                <Icon name={job ? "scene" : "shot"} />
                <h3>{job ? tr(job.state) : tr("尚无低清候选")}</h3>
                <p>
                  {job
                    ? job.detail
                      ? tr(job.detail)
                      : pending.includes(job.state)
                        ? tr("审批通过后才会执行")
                        : tr("在生成任务中查看进度和处理记录")
                    : tr("先预估三版费用，再由制片审批执行。")}
                </p>
              </div>
            )}
            {batch.length > 0 && (
              <div className="genTakes">
                {batch.map((t) => (
                  <button
                    key={t.id}
                    aria-pressed={t === job}
                    onClick={() => jump(shot.id, t.id)}
                  >
                    <b>{name(t)}</b>
                    <Badge job={t} />
                    <small>
                      {t.seconds} s · {amount(t.unit, t.quote)}
                    </small>
                  </button>
                ))}
              </div>
            )}
            <div className="row">
              <small>{tr("连看采用每镜点选的候选，跳过未出片镜头。")}</small>
              {voices && (
                <label className="genSpeak">
                  <input
                    type="checkbox"
                    checked={speak}
                    onChange={(e) => voice(e.target.checked)}
                  />
                  {tr("本地朗读")}
                </label>
              )}
            </div>
          </div>
          <div className="genStack genPanel">
            {job ? (
              <>
                <div className="row">
                  <h3>{name(job)}</h3>
                  {groups.length > 1 && (
                    <select
                      aria-label={tr("候选批次")}
                      value={group}
                      onChange={(e) =>
                        jump(
                          shot.id,
                          takes.find((j) => j.group === e.target.value)?.id,
                        )
                      }
                    >
                      {groups.map((g, i) => (
                        <option key={g} value={g}>
                          {tr("批次")} {groups.length - i}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
                <p className="genCopy">{job.prompt}</p>
                <div>
                  <small>{tr("临时对白")}</small>
                  <p className="genCopy">{job.dialogue || "—"}</p>
                </div>
                <div className="row">
                  <small>
                    {tr("随机种子")} · {job.seed}
                  </small>
                  <button className="plain" onClick={() => open(job.id)}>
                    {tr("任务详情")} ↗
                  </button>
                </div>
                {job.changed && (
                  <p className="genWarn">
                    {tr("分镜或参考已变化，请复核当前输入。")}
                  </p>
                )}
                {data.manage && !data.archived && selectable.length > 0 && (
                  <button
                    className="primary"
                    onClick={() => ask({ action: "approve", jobs: selectable })}
                  >
                    {tr("审批候选")} · {amount(job.unit, total(selectable))}
                  </button>
                )}
                {playable(job) &&
                  !data.archived &&
                  data.check &&
                  !finals.some(finalInProgress) && (
                    <button
                      className="primary"
                      disabled={!data.executor.enabled || blocked}
                      onClick={() => ask({ action: "refine", jobs: [job] })}
                    >
                      {tr(actions.refine)}
                    </button>
                  )}
                {finals.map((f) => (
                  <button key={f.id} onClick={() => open(f.id)}>
                    {name(f)} · {tr(f.version_id ? "已送审" : f.state)} ↗
                  </button>
                ))}
              </>
            ) : (
              <>
                <h3>{tr("分镜内容")}</h3>
                <p className="genCopy">{shot.action || shot.prompt || "—"}</p>
                <div>
                  <small>{tr("临时对白")}</small>
                  <p className="genCopy">{shot.dialogue || "—"}</p>
                </div>
                <div>
                  <small>{tr("参考依赖")}</small>
                  <p className="genCopy">{shot.refs.join(" · ") || "—"}</p>
                </div>
              </>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}

function Queue({
  project,
  path,
  data,
  open,
  ask,
  id,
}: Work & { id: string | null }) {
  const [state, filter] = useState("");
  const [search, find] = useState("");
  const list = data.jobs.filter(
    (j) =>
      (!state || j.state === state) &&
      [label(j), j.id, j.external_id, j.creator, j.submission_id]
        .join(" ")
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  );
  const job =
    list.find((j) => j.id === id) ??
    (!id || state || search ? list[0] : undefined);
  const buttons: Exclude<Action, "drafts">[] = [];
  if (job && !data.archived) {
    const hasFinal = data.jobs.some(
      (j) => j.group === job.group && finalInProgress(j),
    );
    if (eligible(job) && data.manage) buttons.push("approve");
    if (playable(job)) {
      if (
        job.stage === "draft" &&
        data.check &&
        !hasFinal &&
        data.executor.enabled
      )
        buttons.push("refine");
      if (job.stage === "final" && !job.version_id && data.make)
        buttons.push("deliver");
    }
    if (
      data.make &&
      job.state === "失败" &&
      !job.changed &&
      (job.stage === "draft" || !hasFinal) &&
      !data.jobs.some((j) => j.retry_of === job.id)
    )
      buttons.push("retry");
    if (data.make && job.state === "取回失败") buttons.push("fetch");
    if (
      data.manage &&
      data.executor.lookup &&
      job.mode === "http" &&
      ["待核账", "生成中", "取回失败"].includes(job.state)
    )
      buttons.push("query");
    if (job.state === "待核账" && data.manage) {
      buttons.push("reconcile");
      if (!job.external_id) buttons.push("absent");
    }
    if (pending.includes(job.state)) {
      if (data.manage || (data.make && !(job.stage === "final" && job.changed)))
        buttons.push("quote");
      if (data.manage) buttons.push("reject");
    }
    if (
      (data.make || data.manage) &&
      (pending.includes(job.state) || job.state === "排队中")
    )
      buttons.push("cancel");
    if (data.manage && job.token_active) buttons.push("revoke");
  }
  return (
    <div className="genLayout genQueue">
      <section className="genRail genStack">
        <div className="row">
          <h3>
            {tr("生成任务")} · {list.length}
          </h3>
          <select
            aria-label={tr("任务状态")}
            value={state}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">{tr("全部状态")}</option>
            {[...new Set(data.jobs.map((j) => j.state))].map((s) => (
              <option value={s} key={s}>
                {tr(s)}
              </option>
            ))}
          </select>
        </div>
        <input
          type="search"
          placeholder={tr("搜索镜号、发起人或单号")}
          value={search}
          onChange={(e) => find(e.target.value)}
        />
        <div className="genList">
          {list.map((j) => (
            <button
              key={j.id}
              aria-current={j.id === job?.id}
              onClick={() => open(j.id)}
            >
              <div className="row">
                <b>
                  {j.code} · {name(j)}
                </b>
                <Badge job={j} />
              </div>
              <small>
                {episodeLabel(j.episode)} · {when(j.created)}
              </small>
            </button>
          ))}
          {!list.length && <small>{tr("暂无匹配任务")}</small>}
        </div>
      </section>
      {job ? (
        <div className="genStack">
          <div className="row">
            <h2>{label(job)}</h2>
            <Badge job={job} />
          </div>
          <section className="genPanel genStack">
            <div className="row genStats">
              <div>
                <small>{tr("预估费用")}</small>
                <p>{amount(job.unit, job.quote)}</p>
              </div>
              <div>
                <small>
                  {job.state === "待核账" ? tr("执行器报账") : tr("实际费用")}
                </small>
                <p>{amount(job.unit, job.actual)}</p>
              </div>
              <div>
                <small>{tr("发起人")}</small>
                <p>{job.creator}</p>
              </div>
              <div>
                <small>{tr("审批人")}</small>
                <p>{job.approver || "—"}</p>
              </div>
              <div>
                <small>{tr("执行器")}</small>
                <p>{tr(job.executor)}</p>
              </div>
            </div>
            {job.detail && <p className="genWarn">{tr(job.detail)}</p>}
            {job.changed && (
              <p className="genWarn">
                {tr("分镜或参考已变化，请复核当前输入。")}
              </p>
            )}
            {job.state === "待核账" && (
              <p className="genWarn">
                {tr("先核对服务商原单。费用未确认前，请勿重新生成。")}
              </p>
            )}
            {job.expires && job.token_active && (
              <small>
                {tr("回调授权有效期至")} {when(job.expires)}
              </small>
            )}
            {(buttons.length > 0 || job.version_id) && (
              <nav>
                {buttons.map((action) => (
                  <button
                    key={action}
                    className={
                      ["approve", "refine", "deliver"].includes(action)
                        ? "primary"
                        : ""
                    }
                    onClick={() => ask({ action, jobs: [job] })}
                  >
                    {tr(actions[action])}
                  </button>
                ))}
                {job.version_id && (
                  <a
                    className="primary"
                    href={reviewUrl(project, job.shot_id, job.version_id)}
                  >
                    {tr("查看回片")} ↗
                  </a>
                )}
              </nav>
            )}
          </section>
          <div className="genStage">
            <div className="genStack">
              {job.checksum && <Player key={job.id} job={job} path={path} />}
              <h3>{tr("输入快照")}</h3>
              <small>
                {job.seconds} s · {tr("随机种子")} {job.seed} ·{" "}
                {when(job.created)}
              </small>
              <p className="genCopy">{job.prompt}</p>
              {job.refs.length > 0 && (
                <p>
                  {tr("参考依赖")} · {job.refs.join(" · ")}
                </p>
              )}
              {job.dialogue && (
                <p>
                  {tr("临时对白")} · {job.dialogue}
                </p>
              )}
              <nav>
                {job.parent_id && (
                  <button
                    className="plain"
                    onClick={() => open(job.parent_id!)}
                  >
                    {tr("查看源候选")} ↗
                  </button>
                )}
                {job.retry_of && (
                  <button className="plain" onClick={() => open(job.retry_of!)}>
                    {tr("查看原任务")} ↗
                  </button>
                )}
              </nav>
              <details className="genDetails">
                <summary>{tr("任务标识与校验值")}</summary>
                <dl>
                  {[
                    [tr("任务 ID"), job.id],
                    [tr("请求 ID"), job.submission_id],
                    [tr("外部单号"), job.external_id],
                    [tr("输入摘要"), job.fingerprint],
                    [tr("结果摘要"), job.checksum],
                  ].map(([key, v]) => (
                    <div key={key}>
                      <dt>{key}</dt>
                      <dd>{v || "—"}</dd>
                    </div>
                  ))}
                </dl>
              </details>
            </div>
            <div className="genStack">
              <h3>{tr("处理记录")}</h3>
              <ol className="genHistory">
                {job.history.map((event, i) => (
                  <li key={i}>
                    <b>{tr(event.action)}</b> · {event.by}
                    <p>
                      <small>{when(event.at)}</small>
                    </p>
                    {event.reason && <p>{tr(event.reason)}</p>}
                  </li>
                ))}
              </ol>
            </div>
          </div>
        </div>
      ) : (
        <p className="genBlank">
          {tr(id ? "未找到该生成任务" : "暂无匹配任务")}
        </p>
      )}
    </div>
  );
}

const notes: Record<Action, string> = {
  drafts: "一次预估三版低清候选。临时对白仅供预演，审批后才执行任务。",
  refine: "沿用选中候选的提示词和种子。先获取精制报价，单独审批后执行。",
  retry: "仅为这项失败任务创建新报价，原任务和账单保留。",
  approve: "确认后立即预留预算并执行。请核对每项输入与费用。",
  quote: "重新获取费用预估。报价变化后需再次审批。",
  reject: "驳回后本次申请不再执行。",
  cancel: "取消后停止本次任务并释放对应预留。",
  query: "仅向执行器查询这笔订单，不会重复下单。",
  reconcile:
    "请先向服务商确认订单已结束和实际费用。无结果时将以失败结案，未完成订单请勿核账。",
  absent:
    "只有向执行器核实未接单且未扣费，才能释放预算。确认后任务将标记为失败，可单项补做。",
  fetch: "仅取回本次生成结果，不会重新下单。",
  revoke: "撤销后该任务的回调将被拒绝。服务商可能仍在执行并计费。",
  deliver: "生成结果将作为新视频版本送审，由审片人决定是否采用。",
};

function Confirm({
  dialog,
  path,
  data,
  refresh,
  done,
}: Work & {
  dialog: DialogState;
  refresh: () => Promise<unknown>;
  done: (id?: string) => void;
}) {
  // Pin revisions, prices and the idempotency key to the open confirmation.
  const [request] = useState(requestId);
  const { busy, error, run } = useSave();
  const { action } = dialog;
  const jobs = dialog.action === "drafts" ? [] : dialog.jobs;
  const job = jobs[0];
  const shot =
    dialog.action === "drafts"
      ? dialog.shot
      : data.shots.find((s) => s.id === job.shot_id);
  const close = () => done();
  const changed = job?.changed && (action === "quote" || action === "refine");
  const requestQuote = ["drafts", "refine", "retry", "quote"].includes(action);
  const needsReason =
    changed || ["reject", "reconcile", "absent"].includes(action);
  async function submit(form: FormData) {
    const reason = String(form.get("reason") ?? "").trim();
    if (needsReason && !reason) throw new Error(tr("请填写原因。"));
    const unit = form.get("unit");
    let id: string | undefined;
    if (dialog.action === "drafts") {
      const result = await write(
        path + "/drafts",
        {
          request_id: request,
          shot_id: dialog.shot.id,
          revision: dialog.shot.revision,
          unit,
          seconds: Number(form.get("seconds")),
          prompt: form.get("prompt"),
          dialogue: form.get("dialogue"),
        },
        "POST",
      );
      id = result.id;
    } else if (action === "approve") {
      await write(
        path + "/approve",
        { jobs: jobs.map(({ id, revision }) => ({ id, revision })) },
        "POST",
      );
    } else {
      const result = await write(
        path + "/" + job.id + "/" + action,
        {
          revision: job.revision,
          ...(reason ? { reason } : {}),
          ...(action === "refine" || action === "retry"
            ? { request_id: request }
            : {}),
          ...(action === "refine" ? { unit } : {}),
          ...(action === "reconcile"
            ? {
                actual: cost(form, job.unit),
                external_id: String(form.get("external_id")).trim(),
              }
            : {}),
        },
        "POST",
      );
      if (action === "refine" || action === "retry") id = result.id;
    }
    await refresh();
    done(id);
  }
  return (
    <Modal title={tr(actions[action])} close={close} busy={busy}>
      <form
        className="genForm"
        onSubmit={(e) => {
          e.preventDefault();
          const values = new FormData(e.currentTarget);
          void run(async () => {
            try {
              await submit(values);
            } catch (e) {
              await refresh();
              throw e;
            }
          });
        }}
      >
        <div className="formGrid">
          <div className="full genStack">
            <b>
              {job
                ? jobs.length > 1
                  ? episodeLabel(job.episode) + " · " + job.code
                  : label(job)
                : episodeLabel(shot!.episode) + " · " + shot!.code}
            </b>
            <p>{tr(notes[action])}</p>
            {(requestQuote || action === "approve") && (
              <small className={data.executor.mode === "http" ? "genWarn" : ""}>
                {data.executor.mode === "http"
                  ? tr("外部执行器将接收任务输入，执行可能产生实际费用。")
                  : tr("本地模拟 · 不会实际扣费")}
              </small>
            )}
            {changed && (
              <p className="genWarn">
                {tr("分镜或参考已变化，请复核当前输入。")}
              </p>
            )}
            {(changed || action === "drafts") && shot && (
              <>
                {(changed || shot.action !== shot.prompt) && (
                  <p>{shot.action}</p>
                )}
                <small>
                  {tr("参考依赖")} · {shot.refs.join(" · ") || "—"}
                </small>
              </>
            )}
          </div>
          {action === "drafts" && shot && (
            <>
              <label className="full">
                {tr("生成提示词")}
                <textarea
                  required
                  rows={4}
                  name="prompt"
                  maxLength={2000}
                  defaultValue={shot.prompt || shot.action}
                />
              </label>
              <label className="full">
                {tr("临时对白")}
                <textarea
                  rows={2}
                  name="dialogue"
                  maxLength={1000}
                  defaultValue={shot.dialogue}
                />
              </label>
              <label>
                {tr("每版秒数")}
                <input
                  required
                  name="seconds"
                  type="number"
                  min={2}
                  max={10}
                  defaultValue={Math.min(
                    10,
                    Math.max(2, Math.round(shot.seconds)),
                  )}
                />
              </label>
            </>
          )}
          {(action === "drafts" || action === "refine") && (
            <label>
              {tr("计费单位")}
              <select name="unit" defaultValue={job?.unit ?? "CNY"}>
                {units.map((u) => (
                  <option key={u} value={u}>
                    {unitLabel(u)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {(action === "approve" || action === "refine" || changed) && (
            <div className="full genStack">
              <p className="genCopy">{job.prompt}</p>
              {job.refs.length > 0 && (
                <small>
                  {tr("参考依赖")} · {job.refs.join(" · ")}
                </small>
              )}
              {jobs.map((item) => (
                <div className="row" key={item.id}>
                  <span>
                    {name(item)} · {item.seconds} s · {tr("随机种子")}{" "}
                    {item.seed}
                  </span>
                  {action === "approve" && (
                    <b>{amount(item.unit, item.quote)}</b>
                  )}
                </div>
              ))}
              {action === "approve" && (
                <>
                  <div className="row genTotal">
                    <span>{tr("审批总额")}</span>
                    <strong>{amount(job.unit, total(jobs))}</strong>
                  </div>
                  <Balance path={path} unit={job.unit} total={total(jobs)} />
                </>
              )}
            </div>
          )}
          {action === "reconcile" && (
            <>
              <CostInput
                label={tr("确认实付")}
                unit={job.unit}
                initial={job.actual}
              />
              <label>
                {tr("外部单号")}
                <input
                  name="external_id"
                  defaultValue={job.external_id}
                  required
                  maxLength={128}
                />
              </label>
            </>
          )}
          {needsReason && (
            <label className="full">
              {tr(
                changed
                  ? "复核原因"
                  : action === "absent"
                    ? "核实依据"
                    : "处理原因",
              )}
              <textarea name="reason" required maxLength={500} rows={3} />
            </label>
          )}
        </div>
        <Actions
          busy={busy}
          error={error}
          close={close}
          label={tr(
            action === "approve"
              ? "确认批准"
              : action === "refine"
                ? "获取精制报价"
                : actions[action],
          )}
        />
      </form>
    </Modal>
  );
}
