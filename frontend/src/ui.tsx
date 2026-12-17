import { tr } from "./i18n";
import { useState, useRef, useEffect, type ReactNode } from "react";

export const duration = (frames: number) => {
  const seconds = Math.floor(frames / 24);
  return [
    Math.floor(seconds / 3600),
    Math.floor(seconds / 60) % 60,
    seconds % 60,
  ]
    .map((n) => String(n).padStart(2, "0"))
    .slice(seconds >= 3600 ? 0 : 1)
    .join(":");
};
export function Modal({
  title,
  close,
  children,
  wide = false,
  busy = false,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
  wide?: boolean;
  busy?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      aria-label={title}
      ref={ref}
      className={wide ? "wide" : ""}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <div className="row dialogHeading">
        <h2>{title}</h2>
        <button
          type="button"
          aria-label={tr("关闭")}
          disabled={busy}
          onClick={close}
        >
          ×
        </button>
      </div>
      {children}
    </dialog>
  );
}
export function useSave() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(fn: () => Promise<void>) {
    if (busy) return;
    setError("");
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : tr("操作失败，请重试"));
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}
export function Actions({
  busy,
  error,
  close,
  label = tr("保存"),
  children,
}: {
  busy: boolean;
  error: string;
  close: () => void;
  label?: string;
  children?: ReactNode;
}) {
  return (
    <footer>
      {error && <p role="alert">{tr(error)}</p>}
      <div className="row">
        {children}
        <button
          type="button"
          className="cancel"
          disabled={busy}
          onClick={close}
        >
          {tr("取消")}
        </button>
        <button className="primary" type="submit" disabled={busy}>
          {busy ? tr("保存中…") : label}
        </button>
      </div>
    </footer>
  );
}
