import { tr } from "./i18n";
import {
  useState,
  useRef,
  useId,
  useEffect,
  type ComponentPropsWithoutRef,
  type ReactNode,
} from "react";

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
type NumberFieldProps = Omit<ComponentPropsWithoutRef<"input">, "type"> & {
  label: string;
};

export function NumberField({ label, onChange, ...props }: NumberFieldProps) {
  const field = useRef<HTMLInputElement>(null);
  const generatedId = useId();
  const id = props.id ?? generatedId;
  const [draft, setDraft] = useState(props.defaultValue ?? "");
  const value = props.value ?? draft;
  const n = value === "" ? NaN : Number(value);

  function step(up: boolean) {
    const input = field.current;
    if (!input) return;
    const previous = input.value;
    // Keep decimal precision and step alignment native, including negative offsets.
    if (up) input.stepUp();
    else input.stepDown();
    if (input.value !== previous)
      input.dispatchEvent(new Event("input", { bubbles: true }));
  }

  return (
    <div className="numberField">
      <label id={id + "-label"} htmlFor={id}>
        {label}
      </label>
      <div className="numberControl">
        <input
          {...props}
          ref={field}
          id={id}
          type="number"
          onChange={(e) => {
            if (props.value === undefined) setDraft(e.currentTarget.value);
            onChange?.(e);
          }}
        />
        <div className="numberSteps">
          {[false, true].map((up) => {
            const action = up ? tr("增加数值") : tr("减少数值");
            const atLimit = up
              ? n >= Number(props.max)
              : n <= Number(props.min);
            return (
              <button
                key={action}
                type="button"
                aria-label={action}
                aria-controls={id}
                aria-describedby={id + "-label"}
                disabled={props.disabled || props.readOnly || atLimit}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => step(up)}
              >
                <svg
                  width="16"
                  height="16"
                  viewBox="0 0 16 16"
                  fill="none"
                  aria-hidden="true"
                >
                  <path
                    d={up ? "M3 8h10M8 3v10" : "M3 8h10"}
                    stroke="currentColor"
                    strokeWidth="1.6"
                    strokeLinecap="round"
                  />
                </svg>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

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
