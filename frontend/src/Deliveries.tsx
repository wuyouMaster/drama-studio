import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { read, requestId, write, homeUrl, reviewUrl } from "./api";
import { tr, episodeLabel, locale } from "./i18n";
import { LanguageButton } from "./Identity";
import { Modal, useSave } from "./ui";
import { InputSummary, type InputsSnapshot } from "./Brief";
import type { DeskShot, DeskTask } from "./Desk";

type Row = {
  id: string;
  label: string;
  created: string;
  total: number;
  received: number;
};
type Item = {
  shot_id: string;
  episode: string;
  number: number;
  code: string;
  inputs: InputsSnapshot;
  receipt: null | { version: string; number: number; received: string };
  processing: string | null;
  review: string | null;
  input_check: boolean;
  changed: boolean;
};
type Batch = { id: string; label: string; items: Item[] };
type Props = {
  project: string;
  id: string;
  shots: DeskShot[];
  tasks: DeskTask[];
  open: (id: string | null) => void;
};
const rowName = (item: Item) => episodeLabel(item.number) + " · " + item.code;
export function Deliveries({ project, id, shots, tasks, open }: Props) {
  const path = "/projects/" + project + "/batches";
  const recent = useQuery({
    queryKey: ["deliveryBatches", project],
    queryFn: () => read<Row[]>(path),
    enabled: id === "new",
  });
  const batch = useQuery({
    queryKey: ["batch", project, id],
    queryFn: () => read<Batch>(path + "/" + id),
    enabled: id !== "new",
    refetchInterval: 10000,
    retry: 1,
  });
  const [label, name] = useState("");
  const [filter, search] = useState("");
  const [selected, select] = useState<
    Record<string, { task_id?: string; shot_revision: number }>
  >({});
  const [files, attach] = useState<Record<string, File>>({});
  const [issues, record] = useState<Record<string, string>>({});
  const [sending, highlight] = useState("");
  const attempt = useRef({ key: "", token: "" });
  const { run, busy, error } = useSave();
  const newBatch = id === "new";
  const visible = shots.filter((s) =>
    [s.code, episodeLabel(s.episode)]
      .join(" ")
      .toLowerCase()
      .includes(filter.trim().toLowerCase()),
  );
  const count = Object.keys(selected).length;
  const missing = batch.data?.items.filter((x) => !x.receipt) || [];
  const pending = missing.filter((x) => files[x.shot_id]);
  function prepare() {
    const body = {
      label: label.trim(),
      shots: Object.entries(selected).map(([shot_id, item]) => ({
        shot_id,
        ...item,
      })),
    };
    const key = JSON.stringify(body);
    if (attempt.current.key !== key)
      attempt.current = { key, token: requestId() };
    run(async () => {
      const result = await write<Batch>(
        path,
        { ...body, request_id: attempt.current.token },
        "POST",
      );
      select({});
      name("");
      search("");
      attempt.current = { key: "", token: "" };
      open(result.id);
    });
  }
  function send(items: Item[]) {
    run(async () => {
      for (const row of items) {
        const sid = row.shot_id;
        if (!files[sid] || row.receipt) continue;
        highlight(sid);
        record((m) => ({ ...m, [sid]: "" }));
        try {
          const body = new FormData();
          body.append("video", files[sid]);
          await write(path + "/" + id + "/" + sid, body, "POST");
        } catch (e) {
          record((m) => ({ ...m, [sid]: (e as Error).message }));
        } finally {
          highlight("");
        }
        // The response may have been lost after commit. Trust the persisted receipt.
        const latest = await batch.refetch();
        if (latest.error) throw Error(tr("连接中断，请刷新回执后仅补交缺项。"));
      }
    });
  }
  const back = () => {
    attach({});
    record({});
    open("new");
  };
  return (
    <Modal
      title={newBatch ? tr("批次交付") : batch.data?.label || tr("批次交付")}
      wide
      close={() => open(null)}
      busy={busy}
    >
      <div className="deliveryStudio">
        {newBatch ? (
          <>
            <p className="sub">
              {tr(
                "制作前保存镜头输入。每批最多 50 镜，每镜一份视频，断线后只补缺项。",
              )}
            </p>
            {recent.data && recent.data.length > 0 && (
              <details className="batchHistory" open={!count && !label}>
                <summary>
                  {tr("最近的批次")} · {recent.data.length}
                </summary>
                {recent.data.map((r) => (
                  <button key={r.id} disabled={busy} onClick={() => open(r.id)}>
                    <span>{r.label}</span>
                    <small>
                      {new Date(r.created).toLocaleDateString(locale())}　·　
                      {r.received} / {r.total} →
                    </small>
                  </button>
                ))}
              </details>
            )}
            <div className="batchFields">
              <label>
                {tr("新批次名称")}
                <input
                  value={label}
                  maxLength={80}
                  onChange={(e) => name(e.target.value)}
                  disabled={busy}
                />
              </label>
              <label>
                {tr("筛选镜头")}
                <input
                  type="search"
                  value={filter}
                  onChange={(e) => search(e.target.value)}
                />
              </label>
            </div>
            <section className="batchPick">
              {visible.map((s) => {
                const work = tasks.filter(
                  (t) =>
                    t.shot_id === s.id &&
                    t.video &&
                    !t.rework &&
                    t.status === "进行中" &&
                    !t.blockers.length,
                );
                return (
                  <div className="batchLine" key={s.id}>
                    <label>
                      <input
                        type="checkbox"
                        checked={!!selected[s.id]}
                        disabled={busy || (!selected[s.id] && count >= 50)}
                        onChange={(e) => {
                          const next = { ...selected };
                          if (e.target.checked)
                            next[s.id] = {
                              shot_revision: s.shot_revision,
                              task_id:
                                work.length === 1 ? work[0].id : undefined,
                            };
                          else delete next[s.id];
                          select(next);
                        }}
                      />
                      {episodeLabel(s.episode)} · {s.code}
                    </label>
                    {selected[s.id] && work.length > 0 ? (
                      <select
                        aria-label={s.code + " " + tr("关联任务")}
                        disabled={busy}
                        value={selected[s.id].task_id || ""}
                        onChange={(e) =>
                          select({
                            ...selected,
                            [s.id]: {
                              ...selected[s.id],
                              task_id: e.target.value || undefined,
                            },
                          })
                        }
                      >
                        <option value="">{tr("自由交付")}</option>
                        {work.map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.title}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <small>{tr(s.input_status)}</small>
                    )}
                  </div>
                );
              })}
              {!visible.length && (
                <p className="sub">{tr("当前范围暂无记录")}</p>
              )}
            </section>
            <div className="batchActions">
              <small>
                {tr("已选镜头")}　{count} / 50
              </small>
              <button
                className="primary"
                disabled={busy || !count || !label.trim()}
                onClick={prepare}
              >
                {tr("保存输入并建批")}
              </button>
            </div>
          </>
        ) : (
          batch.data && (
            <>
              <div className="batchActions">
                <button className="plain" disabled={busy} onClick={back}>
                  {tr("← 批次列表")}
                </button>
                <span className="sub">
                  {tr("已接收")} {batch.data.items.length - missing.length} /{" "}
                  {batch.data.items.length}
                </span>
                <LanguageButton />
              </div>
              <p className="sub">
                {tr("视频接收后自动送审。任务验收仍需明确选择交付版本。")}
              </p>
              <div className="batchItems">
                {batch.data.items.map((item) => (
                  <section className="batchTake" key={item.shot_id}>
                    <div className="batchLine">
                      <strong>{rowName(item)}</strong>
                      {item.receipt ? (
                        <a
                          href={reviewUrl(
                            project,
                            item.shot_id,
                            item.receipt.version,
                          )}
                        >
                          V{item.receipt.number} · {tr("已接收")} ↗
                        </a>
                      ) : (
                        <span className="warn">
                          {tr(sending === item.shot_id ? "上传中" : "待交片")}
                        </span>
                      )}
                    </div>
                    {item.input_check ? (
                      <div className="warn">{tr("旧输入待核对")}</div>
                    ) : (
                      item.changed &&
                      !item.receipt && (
                        <div className="warn">
                          {tr("输入已变更，按本批旧依据交付后须复核。")}
                        </div>
                      )
                    )}
                    <details>
                      <summary>{tr("查看制作输入")}</summary>
                      <InputSummary basis={item.inputs} compact />
                    </details>
                    {item.receipt ? (
                      <div className="batchLine">
                        <small>
                          {tr(item.processing || "排队中")}　·　
                          {tr(item.review || "待审核")}
                        </small>
                        {item.inputs.task_id && (
                          <a
                            href={
                              homeUrl(project) +
                              "&view=tasks&task=" +
                              item.inputs.task_id
                            }
                          >
                            {tr("打开任务")} ↗
                          </a>
                        )}
                      </div>
                    ) : (
                      <>
                        <div className="batchLine">
                          <input
                            disabled={busy}
                            type="file"
                            aria-label={rowName(item) + " " + tr("选择视频")}
                            accept=".mp4,.webm"
                            onChange={(e) => {
                              const file = e.target.files?.[0];
                              const next = { ...files };
                              if (file) next[item.shot_id] = file;
                              else delete next[item.shot_id];
                              attach(next);
                            }}
                          />
                          <button
                            disabled={busy || !files[item.shot_id]}
                            onClick={() => send([item])}
                          >
                            {tr("仅交本镜")}
                          </button>
                        </div>
                        {issues[item.shot_id] && (
                          <p role="alert">{issues[item.shot_id]}</p>
                        )}
                      </>
                    )}
                  </section>
                ))}
              </div>
              <div className="batchActions">
                <button
                  onClick={() => void batch.refetch()}
                  disabled={busy || batch.isFetching}
                >
                  {tr("刷新回执")}
                </button>
                {missing.length ? (
                  <button
                    className="primary"
                    disabled={busy || !pending.length || !!batch.error}
                    onClick={() => send(pending)}
                  >
                    {tr("交付所选视频")} · {pending.length}
                  </button>
                ) : (
                  <b>{tr("本批已全部接收")}</b>
                )}
              </div>
            </>
          )
        )}
        {(error || batch.error || recent.error) && (
          <p role="alert">
            {error || batch.error?.message || recent.error?.message}
          </p>
        )}
      </div>
    </Modal>
  );
}
