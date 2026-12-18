import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { read } from "./api";
import { tr, locale } from "./i18n";
import { Modal } from "./ui";

type Entry = {
  id: number;
  by: string;
  action: string;
  target: string;
  created: string;
  details: {
    code?: string;
    count?: number;
    number?: number;
    slot?: string;
    name?: string;
    previous?: string;
    role?: string;
    can_sign?: boolean;
    was_signer?: boolean;
    scope?: string;
    personal?: boolean;
    key_id?: string;
    event?: number;
    version?: string;
    active?: boolean;
  };
};

function describe({ details: d, action }: Entry) {
  const parts: string[] = [];
  if (d.name) parts.push(d.name);
  if (action === "变更项目角色")
    parts.push(
      tr(d.previous || "无访问权限") + " → " + tr(d.role || "无访问权限"),
    );
  if (d.can_sign !== d.was_signer)
    parts.push(tr(d.can_sign ? "已授予签发资格" : "已收回签发资格"));
  if (d.scope) parts.push(tr(d.scope === "deliver" ? "制作交付" : "只读"));
  if (d.count !== undefined) parts.push("× " + d.count);
  if (d.code) parts.push(d.code);
  if (d.slot)
    parts.push(
      tr(
        (
          { video: "视频", audio: "音频", S: "首帧", E: "尾帧" } as Record<
            string,
            string
          >
        )[d.slot] || d.slot,
      ),
    );
  if (d.number) parts.push("V" + d.number);
  if (d.active) parts.push(tr("工作采用"));
  if (d.personal) parts.push(tr("单人审核"));
  if (d.key_id) parts.push(tr("项目密钥") + " " + d.key_id.slice(0, 8));
  return parts.join(" · ");
}

export function Activity({
  project,
  close,
}: {
  project: string;
  close: () => void;
}) {
  const [pages, setPages] = useState<number[]>([]);
  const before = pages.at(-1);
  const { data, error, isFetching } = useQuery({
    queryKey: ["activity", project, before],
    queryFn: () =>
      read<Entry[]>(
        "/projects/" +
          project +
          "/activity" +
          (before ? "?before=" + before : ""),
      ),
  });
  return (
    <Modal title={tr("生产记录")} close={close} wide>
      <p className="sub">
        {tr(
          "查看成员授权、镜头变更、回片决定与工作采用。任务交接历史可在任务详情查看。",
        )}
      </p>
      {error && <p role="alert">{error.message}</p>}
      {data?.length === 0 && <p className="empty">{tr("暂无更多记录")}</p>}
      <div className="activityList" key={before || 0} aria-busy={isFetching}>
        {data?.map((entry) => (
          <article key={entry.id}>
            <time dateTime={entry.created}>
              {new Date(entry.created).toLocaleString(locale(), {
                month: "short",
                day: "numeric",
                hour: "2-digit",
                minute: "2-digit",
                second: "2-digit",
                hour12: false,
              })}
            </time>
            <div>
              <strong>{tr(entry.action)}</strong>　{describe(entry)}
              <div className="sub">
                {entry.by}　·　#{entry.id}
                {entry.details.event &&
                  "　·　" + tr("审核记录") + " #" + entry.details.event}
              </div>
              {entry.details.version && (
                <details>
                  <summary>{tr("版本标识")}</summary>
                  {entry.details.previous && (
                    <code>{entry.details.previous} → </code>
                  )}
                  <code>{entry.details.version}</code>
                </details>
              )}
            </div>
          </article>
        ))}
      </div>
      {(pages.length > 0 || data?.length === 50) && (
        <div className="row activityPages">
          <button
            disabled={!pages.length || isFetching}
            onClick={() => setPages((p) => p.slice(0, -1))}
          >
            {tr("上一页")}
          </button>
          <button
            disabled={data?.length !== 50 || isFetching}
            onClick={() => {
              if (data?.length) setPages([...pages, data[data.length - 1].id]);
            }}
          >
            {tr("更早记录")}
          </button>
        </div>
      )}
    </Modal>
  );
}
