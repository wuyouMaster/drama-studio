import { useRef, useState } from "react";
import { requestId, reviewUrl, write } from "./api";
import { tr, locale } from "./i18n";
import { useAccess } from "./Identity";
import { useSave } from "./ui";
import type { Film, Take } from "./Screening";
import "./issues.css";

export type Issue = {
  event_id: number;
  status: string;
  open: boolean;
  self_reply_blocked: boolean;
  history: Entry[];
};
type Entry = {
  action: string;
  message: string;
  by: string;
  number: number;
  version: string;
  created: string;
  personal: boolean;
};
type Props = {
  project: string;
  shot: Take;
  film: Film;
  readonly: boolean;
  disabled: boolean;
  jump: (ms: number, event: Film["events"][number]) => void;
  pin: () => void;
  updated: (revision: number) => Promise<void>;
};
type Note = {
  event: Film["events"][number];
  source: Film;
  target: Film;
  issue?: Issue;
};
function stamp(ms: number) {
  return (
    String(Math.floor(ms / 60000)).padStart(2, "0") +
    ":" +
    ((ms % 60000) / 1000).toFixed(3).padStart(6, "0")
  );
}
function EntryRow({ entry }: { entry: Entry }) {
  return (
    <div className="issueUpdate">
      <small>
        <b>{tr(entry.action)}</b> · V{entry.number} · {entry.by} ·{" "}
        {new Date(entry.created).toLocaleString(locale())}
        {entry.personal && " · " + tr("单人审核")}
      </small>
      {!!entry.message && <p>{entry.message}</p>}
    </div>
  );
}
function Item({ note, context }: { note: Note; context: Props }) {
  const { project, shot, film, readonly, disabled, jump, pin, updated } =
    context;
  const { event, source, target, issue } = note;
  const { make, check } = useAccess(project);
  const { run, busy, error } = useSave();
  const [action, select] = useState("");
  const [message, edit] = useState("");
  const request = useRef<{ content: string; id: string } | null>(null);
  const history = issue?.history || [];
  const last = history.at(-1);
  const actions: string[] = [];
  if (!readonly && target.id === film.id) {
    if (!issue) {
      if (check) actions.push("列为阻塞");
    } else if (!issue.open) {
      if (check) actions.push("重开问题");
    } else {
      if (make) actions.push("回应问题");
      if (check) {
        const independent =
          !target.self_review_blocked && !issue.self_reply_blocked;
        if (issue.status === "已回应") {
          if (independent) actions.push("复核通过");
          actions.push("仍需修改");
        }
        if (independent) actions.push("豁免问题");
      }
    }
  }
  const needsMessage = action !== "复核通过" && action !== "列为阻塞";
  const valid = actions.includes(action);
  function submit() {
    if (!valid || disabled || busy) return;
    const body = { action, message: message.trim() };
    const content = JSON.stringify(body);
    if (request.current?.content !== content)
      request.current = { content, id: requestId() };
    const request_id = request.current.id;
    pin();
    void run(async () => {
      try {
        const result = await write<{ shot_revision: number }>(
          "/episodes/" +
            shot.board +
            "/shots/" +
            shot.id +
            "/versions/" +
            film.id +
            "/issues/" +
            event.id +
            "?revision=" +
            shot.revision +
            "&shot_revision=" +
            shot.shot_revision,
          { ...body, request_id },
          "POST",
        );
        await updated(result.shot_revision);
        select("");
        edit("");
        request.current = null;
      } catch (e) {
        if (e instanceof Error && "status" in e && e.status === 409)
          await updated(-1);
        throw e;
      }
    });
  }
  const origin = reviewUrl(project, shot.id, source.id);
  const cue = event.time_ms;
  return (
    <article className="issueItem" data-open={issue?.open}>
      <div className="issueLine">
        <span className="issueMark">
          #{event.id} · {tr(event.category)}
        </span>
        {source.id !== film.id ? (
          <a
            href={
              origin +
              (cue === null ? "" : "&atMs=" + cue) +
              (event.drawing ? "&ink=" + event.id : "")
            }
          >
            {event.drawing && tr("查看画批") + " · "}V{source.number}
            {cue !== null && " · " + stamp(cue)} ↗
          </a>
        ) : cue !== null ? (
          <button
            className="plain"
            type="button"
            onClick={() => jump(cue, event)}
          >
            {event.drawing && tr("查看画批") + " · "}V{source.number} ·{" "}
            {stamp(cue)}
          </button>
        ) : (
          <span>V{source.number}</span>
        )}
        <small>{event.reviewer || tr("本机")}</small>
        {issue && <b>{tr(issue.status)}</b>}
      </div>
      <p>{event.message}</p>
      {last && <EntryRow entry={last} />}
      {history.length > 1 && (
        <details>
          <summary>
            {tr("此前记录")} · {history.length - 1}
          </summary>
          {history.slice(0, -1).map((entry, n) => (
            <EntryRow key={n} entry={entry} />
          ))}
        </details>
      )}
      {target.id !== film.id && (
        <a href={reviewUrl(project, shot.id, target.id)}>
          {tr("转到对应版本")} · V{target.number} ↗
        </a>
      )}
      {!readonly &&
        issue?.open &&
        check &&
        (issue.self_reply_blocked || target.self_review_blocked) && (
          <small>{tr("本人回应或交付的问题请由其他审核人复核")}</small>
        )}
      {action ? (
        <form
          className="issueDraft"
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <label>
            {tr(action)} · V{target.number}
            <textarea
              autoFocus
              rows={2}
              value={message}
              required={needsMessage}
              maxLength={4000}
              disabled={busy}
              onChange={(e) => edit(e.target.value)}
              placeholder={tr(
                needsMessage ? "请填写回应或处理理由" : "可补充说明",
              )}
            />
          </label>
          {error && <div role="alert">{error}</div>}
          {!valid && (
            <div role="alert">{tr("问题状态已改变，请重新选择操作。")}</div>
          )}
          <div className="issueButtons">
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                select("");
                edit("");
              }}
            >
              {tr("取消")}
            </button>
            <button
              className="primary"
              disabled={
                busy || disabled || !valid || (needsMessage && !message.trim())
              }
            >
              {tr("确认")} · {tr(action)}
            </button>
          </div>
        </form>
      ) : (
        actions.length > 0 && (
          <div className="issueButtons">
            {actions.map((a) => (
              <button
                key={a}
                type="button"
                disabled={disabled || busy}
                onClick={() => {
                  pin();
                  select(a);
                }}
              >
                {tr(a)}
              </button>
            ))}
          </div>
        )
      )}
    </article>
  );
}

export function ReviewIssues(context: Props) {
  const { shot } = context;
  const [suggestions, showSuggestions] = useState(false);
  const issues = new Map(shot.issues.map((i) => [i.event_id, i]));
  // Replacements are returned newest first. Point each original note to its
  // latest descendant, even if the shot also has unrelated candidates.
  const targets = new Map<string, Film>();
  const notes: Note[] = [];
  const blockers: Note[] = [];
  for (const source of shot.videos) {
    const target = targets.get(source.id) || source;
    if (source.replaces) targets.set(source.replaces, target);
    for (const event of source.events) {
      if (!["意见", "退回返工"].includes(event.action)) continue;
      const issue = issues.get(event.id);
      const item = { event, source, target, issue };
      if (issue) blockers.push(item);
      else notes.push(item);
    }
  }
  if (!blockers.length && !notes.length) return null;
  const open = blockers.filter(({ issue }) => issue?.open).length;
  return (
    <section className="issueList" aria-label={tr("逐项复核")}>
      {!!blockers.length && (
        <>
          <div className="issueHeading">
            <h3>{tr("逐项复核")}</h3>
            <span className={open ? "issueOpen" : ""}>
              {open ? tr("未解除阻塞") + " · " + open : tr("阻塞已全部解除")}
            </span>
            <small>
              {blockers.length - open} / {blockers.length}
            </small>
          </div>
          {blockers.map((note) => (
            <Item key={note.event.id} context={context} note={note} />
          ))}
        </>
      )}
      {!!notes.length && (
        <>
          <button
            type="button"
            className="plain issueSuggest"
            aria-expanded={suggestions}
            onClick={() => showSuggestions(!suggestions)}
          >
            {suggestions ? "▾" : "▸"} {tr("未列为阻塞的意见")} · {notes.length}
          </button>
          {suggestions &&
            notes.map((note) => (
              <Item key={note.event.id} context={context} note={note} />
            ))}
        </>
      )}
    </section>
  );
}
