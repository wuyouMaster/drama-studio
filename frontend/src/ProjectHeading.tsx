import { useLayoutEffect, useRef, type KeyboardEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { homeUrl, projects, type Project } from "./api";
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
  const name = data?.title || tr("织光");
  const section =
    title + (data?.archived && view === "overview" ? " · " + tr("已归档") : "");

  if (!data || !choices || choices.length < 2)
    return (
      <h1 className="projectHeading">
        {name} <span>{section}</span>
      </h1>
    );

  return (
    <ProjectSwitch
      project={project}
      name={name}
      choices={choices}
      view={view}
      section={section}
    />
  );
}

type ProjectSwitchProps = {
  project: string;
  name: string;
  choices: Project[];
} & (
  | { view: "overview" | "materials"; section: string }
  | { view: "team"; onSelect: (id: string) => void }
);

export function ProjectSwitch(props: ProjectSwitchProps) {
  const { project, name, choices, view } = props;
  const { open, setOpen, id, container, button, close } = useFlyout();
  const selected = useRef<HTMLAnchorElement>(null);
  const label = view === "team" ? tr("选择项目") : tr("切换项目");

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

  const trigger = (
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
  );
  return (
    <div ref={container} className="projectSwitch" onKeyDown={navigate}>
      {props.view === "team" ? (
        trigger
      ) : (
        <h1
          className="projectHeading"
          aria-label={name + " · " + props.section}
        >
          {trigger}
          <span>{props.section}</span>
        </h1>
      )}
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
                onClick={(event) => {
                  if (
                    event.metaKey ||
                    event.ctrlKey ||
                    event.shiftKey ||
                    event.altKey
                  )
                    return;
                  if (!current && props.view !== "team") return;
                  event.preventDefault();
                  if (!current && props.view === "team")
                    props.onSelect(item.id);
                  close();
                }}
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
