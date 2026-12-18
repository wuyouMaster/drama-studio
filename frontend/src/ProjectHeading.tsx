import { useLayoutEffect, useRef, type KeyboardEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { homeUrl, projects } from "./api";
import { tr } from "./i18n";
import { Icon, useFlyout } from "./Navigation";

export function ProjectHeading({
  project,
  data,
  view,
  title,
}: {
  project: string;
  data?: { title: string; archived: boolean };
  view: "overview" | "materials";
  title: string;
}) {
  const { data: choices } = useQuery({
    queryKey: ["projects"],
    queryFn: projects,
  });
  const { open, setOpen, id, container, button, close } = useFlyout();
  const selected = useRef<HTMLAnchorElement>(null);
  const label = tr("切换项目");
  const name = data?.title || tr("织光");
  const section =
    title + (data?.archived && view === "overview" ? " · " + tr("已归档") : "");

  useLayoutEffect(() => {
    if (!open) return;
    if (button.current?.matches(":focus-visible")) selected.current?.focus();
    else selected.current?.scrollIntoView({ block: "nearest" });
  }, [open, button]);

  function navigate(event: KeyboardEvent<HTMLDivElement>) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const key = event.key;
    if (!open) {
      if (key === "ArrowDown" || key === "ArrowUp") {
        event.preventDefault();
        setOpen(true);
      }
      return;
    }
    if (key === "Escape") {
      event.stopPropagation();
      close();
      return;
    }
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(key)) return;
    event.preventDefault();
    const links = Array.from(event.currentTarget.querySelectorAll("a"));
    const current = links.findIndex((a) => a === event.target);
    if (key === "Home") links[0]?.focus();
    else if (key === "End") links.at(-1)?.focus();
    else if (current === -1) selected.current?.focus();
    else
      links[
        (current + (key === "ArrowDown" ? 1 : -1) + links.length) % links.length
      ].focus();
  }

  if (!data || !choices || choices.length < 2)
    return (
      <h1 className="projectHeading">
        {name} <span>{section}</span>
      </h1>
    );

  return (
    <div ref={container} className="projectSwitch" onKeyDown={navigate}>
      <h1 className="projectHeading" aria-label={name + " · " + section}>
        <button
          ref={button}
          type="button"
          className="flyoutToggle"
          title={name}
          aria-label={label}
          aria-describedby={id + "-name"}
          aria-expanded={open}
          aria-controls={open ? id : undefined}
          onClick={() => setOpen(!open)}
        >
          <b id={id + "-name"}>{name}</b>
          <Icon name="down" />
        </button>
        <span>{section}</span>
      </h1>
      {open && (
        <div
          id={id}
          className="flyoutPanel"
          role="navigation"
          aria-label={label}
        >
          {choices.map((item) => {
            const current = item.id === project;
            return (
              <a
                key={item.id}
                href={homeUrl(item.id) + "&view=" + view}
                ref={current ? selected : undefined}
                aria-current={current ? "page" : undefined}
                title={item.title}
                onClick={
                  current
                    ? (e) => {
                        e.preventDefault();
                        close();
                      }
                    : undefined
                }
              >
                <span>{item.title}</span>
                {item.archived && <small>{tr("已归档")}</small>}
                <Icon name="check" />
              </a>
            );
          })}
        </div>
      )}
    </div>
  );
}
