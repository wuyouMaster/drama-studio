import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { tr } from "./i18n";
import { Modal } from "./ui";
import "./markers.css";

type Props = { versionId: string; code: string; number: number };
type Preview = {
  count: number;
  through: number;
  fps: string;
  embedded: string;
  start: string;
  media: string;
  warning: string;
  samples: {
    event_id: number;
    source_tc: string;
    time_ms: number;
    message: string;
    action: string;
  }[];
};

function rate(fps: string) {
  const [n, d = 1] = fps.split("/").map(Number);
  return d === 1 ? String(n) : (n / d).toFixed(2);
}

async function request(
  versionId: string,
  format: string,
  start: string,
  signal: AbortSignal,
  through?: number,
) {
  const query = new URLSearchParams({ format, start });
  if (through) query.set("through", String(through));
  const res = await fetch(
    "/api/v1/versions/" + versionId + "/markers?" + query,
    { signal },
  );
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(
      typeof body.detail === "string"
        ? body.detail
        : "导出失败，请检查项目权限和服务。",
    );
  }
  return res;
}

function MarkerDialog({
  versionId,
  code,
  number,
  close,
}: Props & { close: () => void }) {
  const [data, setData] = useState<Preview>();
  const [value, edit] = useState("");
  const [applied, setApplied] = useState("");
  const [error, fail] = useState("");
  const [loading, busy] = useState("");
  const running = useRef<AbortController | null>(null);
  async function load(format: string, start: string, through?: number) {
    running.current?.abort();
    const op = new AbortController();
    running.current = op;
    fail("");
    busy(format);
    try {
      const res = await request(versionId, format, start, op.signal, through);
      if (format === "preview") {
        const result: Preview = await res.json();
        if (op.signal.aborted) return;
        setData(result);
        edit(start);
        setApplied(start);
      } else {
        const file = await res.blob();
        if (op.signal.aborted) return;
        const a = document.createElement("a");
        a.href = URL.createObjectURL(file);
        a.download = "markers-" + versionId + "-V" + number + "." + format;
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.setTimeout(() => URL.revokeObjectURL(a.href), 30000);
      }
    } catch (e) {
      if (!op.signal.aborted)
        fail(
          e instanceof Error ? e.message : "导出失败，请检查项目权限和服务。",
        );
    } finally {
      if (!op.signal.aborted) busy("");
    }
  }

  useEffect(() => {
    void load("preview", "");
    return () => running.current?.abort();
  }, [versionId]);

  const pending = value !== applied;
  const locked = !!loading || pending;
  return (
    <Modal title={tr("导出剪辑标记")} close={close}>
      <section className="markerPanel">
        <div className="markerMeta">
          <b>
            {code} · V{number}
          </b>
          {!!data?.count && (
            <small>
              {tr("时间标记")} {data.count}{" "}
              {data.fps && "　/　" + rate(data.fps) + " fps"}{" "}
              {data.start && (data.start.includes(";") ? "DF" : "NDF")}
            </small>
          )}
        </div>
        {loading === "preview" && (
          <p role="status">{tr("正在核对原片时间戳…")}</p>
        )}
        {data?.count === 0 && <p>{tr("此版本暂无带时间的审核记录。")}</p>}
        {data && data.count > 0 && (
          <>
            {data.fps && (
              <>
                <form
                  className="markerClock"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (pending && !loading) void load("preview", value);
                  }}
                >
                  <label>
                    {tr("原片起始时码")}
                    <input
                      maxLength={11}
                      placeholder={data.embedded || "00:00:00:00"}
                      value={value}
                      spellCheck={false}
                      disabled={!!loading}
                      onChange={(e) => {
                        edit(e.target.value);
                        fail("");
                      }}
                    />
                  </label>
                  <button type="submit" disabled={!pending || !!loading}>
                    {tr("更新预览")}
                  </button>
                </form>
                <small>
                  {tr(data.embedded ? "留空沿用内嵌时码" : "留空从零计时")}
                  {["30000/1001", "60000/1001"].includes(data.fps) &&
                    " · " + tr("分号表示丢帧，冒号表示非丢帧")}
                </small>
              </>
            )}
            {data.warning && (
              <p className="markerWarning">{tr(data.warning)}</p>
            )}
            {!pending && (
              <ol className="markerSamples" aria-label={tr("标记预览")}>
                {data.samples.map((sample) => (
                  <li key={sample.event_id}>
                    <code>{sample.source_tc || sample.time_ms + " ms"}</code>
                    <span>{sample.message || tr(sample.action)}</span>
                  </li>
                ))}
              </ol>
            )}
            {pending ? (
              <p>{tr("请先更新预览再导出。")}</p>
            ) : (
              !data.warning && (
                <p>
                  {tr(
                    "导入 OTIO 时，将文件与签发包中的原片放在同一目录，或手动重连。",
                  )}
                  <code className="markerMedia">{data.media}</code>
                </p>
              )
            )}
          </>
        )}
        {error && <p role="alert">{tr(error)}</p>}
        {!data && !loading && (
          <button type="button" onClick={() => void load("preview", "")}>
            {tr("重试")}
          </button>
        )}
      </section>
      {!!data?.count && (
        <footer>
          <div className="row">
            <button
              type="button"
              disabled={locked}
              onClick={() => void load("csv", applied, data.through)}
            >
              {tr("导出 CSV")}
            </button>
            <button
              type="button"
              disabled={locked || !!data.warning}
              className="primary"
              onClick={() => void load("otio", applied, data.through)}
            >
              {tr("导出 OTIO")}
            </button>
          </div>
        </footer>
      )}
    </Modal>
  );
}

export function MarkerExport(props: Props) {
  const [open, show] = useState(false);
  return (
    <>
      <button type="button" aria-haspopup="dialog" onClick={() => show(true)}>
        <svg
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.7"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M5 3h14v18l-7-5-7 5zM12 6v7m-3-3 3 3 3-3" />
        </svg>
        {tr("导出标记")}
      </button>
      {open &&
        createPortal(
          <MarkerDialog
            {...props}
            key={props.versionId}
            close={() => show(false)}
          />,
          document.body,
        )}
    </>
  );
}
