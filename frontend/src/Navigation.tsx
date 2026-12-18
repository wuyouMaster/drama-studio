import { useEffect, useId, useRef, useState, type ReactNode } from "react";

const paths = {
  uninstall: "M4 6h16M9 6V3h6v3M6 6l1 14h10l1-14M10 10v6M14 10v6",
  plugin: "M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-14 0zM12 18v3",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4",
  refresh: "M20 5v5h-5M4 19v-5h5M19 9a8 8 0 0 0-14-1M5 15a8 8 0 0 0 14 1",
  projects: "M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v6H3zM14 15h7v6h-7z",
  team: "M15 20v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M12 7a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0M16 4a3.5 3.5 0 0 1 0 6.6M18 14.2a4 4 0 0 1 4 4V20",
  cloud: "M7 19a5 5 0 0 1-1-9.9 6 6 0 0 1 11.8 1.4A4.25 4.25 0 1 1 18 19Z",
  bell: "M5.5 10a6.5 6.5 0 0 1 13 0c0 5 2.2 5 2.2 7a1 1 0 0 1-1 1H4.3a1 1 0 0 1-1-1c0-2 2.2-2 2.2-7M10 21q2 2 4 0M12 2v1",
  down: "m6 9 6 6 6-6",
  check: "m5 12 4.5 4.5L19 7",
  back: "M20 12H4m7-7-7 7 7 7",
  plus: "M5 12h14M12 5v14",
  edit: "M12 20h9M4 16l12-12a2.8 2.8 0 0 1 4 4L8 20l-5 1zM14 6l4 4",
  scene:
    "M3 10h18v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10 2 6l17-4 1 4zM7 5l3 3m3-4 3 3",
  shot: "M3 9V5a2 2 0 0 1 2-2h4m6 0h4a2 2 0 0 1 2 2v4m0 6v4a2 2 0 0 1-2 2h-4M9 21H5a2 2 0 0 1-2-2v-4M8 12h8",
  assets: "M3 5h18v14H3zM3 17l5-5 4 4 4-5 5 6M10 9a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
  link: "m10 13 4-4m-2-2 3-3a4 4 0 0 1 6 6l-4 4a4 4 0 0 1-6 0m1 3-3 3a4 4 0 1 1-6-6l4-4a4 4 0 0 1 6 0",
  versions: "m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5",
  tasks: "M3 4h18v16H3zM8 8v8m4-8v4m4-4v6",
  review:
    "M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM10 8l6 4-6 4z",
  assign:
    "M16 20v-1a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v1M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M19 7v6m-3-3h6",
  removed: "M3 4v6h6M3 10a9 9 0 1 1 1.7 7M12 7v5l3 2",
  upload: "M12 16V3M7 8l5-5 5 5M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4",
  more: "M5 12h.01M12 12h.01M19 12h.01",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3",
  logout: "M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5",
};
export function Icon({ name }: { name: keyof typeof paths }) {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={name === "more" ? 3.5 : 1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}

export function useFlyout() {
  const [open, setOpen] = useState(false);
  const id = useId();
  const container = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const close = () => {
    setOpen(false);
    button.current?.focus();
  };
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: Event) => {
      if (!container.current?.contains(event.target as Node)) setOpen(false);
    };
    const resized = () => {
      if (!button.current?.getClientRects().length) setOpen(false);
    };
    window.addEventListener("resize", resized);
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    return () => {
      window.removeEventListener("resize", resized);
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
    };
  }, [open]);
  return { open, setOpen, id, container, button, close };
}

// Ordinary buttons and links inside the disclosure retain their native Tab order.
export function Flyout({
  label,
  className,
  trigger,
  onOpen,
  children,
}: {
  label: string;
  className: string;
  trigger: ReactNode;
  onOpen?: () => void;
  children: (close: () => void) => ReactNode;
}) {
  const { open, setOpen, id, container, button, close } = useFlyout();
  return (
    <div
      className={"flyout " + className}
      ref={container}
      onKeyDown={(event) => {
        if (open && event.key === "Escape") {
          event.stopPropagation();
          close();
        }
      }}
    >
      <button
        type="button"
        className="flyoutToggle"
        ref={button}
        aria-label={label}
        title={label}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => {
          if (!open) onOpen?.();
          setOpen(!open);
        }}
      >
        {trigger}
      </button>
      {open && (
        <div id={id} className="flyoutPanel">
          {children(close)}
        </div>
      )}
    </div>
  );
}
