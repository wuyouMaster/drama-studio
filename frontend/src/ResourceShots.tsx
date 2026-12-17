import { tr, quantity, episodeLabel, isEnglish } from "./i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { assetUrl, homeUrl, read, write, type Resource } from "./api";
import { Actions, Modal, useSave } from "./ui";

type Target = {
  id: string;
  board: string;
  revision: number;
  number: number;
  title: string;
  scene: string;
  location: string | null;
  code: string;
  poster: string | null;
  action: string;
  basis: string | null;
};

export function ResourceShots({
  item,
  project,
  close,
  refresh,
}: {
  item: Resource;
  project: string;
  close: () => void;
  refresh: () => void;
}) {
  const path = "/projects/" + project + "/resources/" + item.id + "/shots";
  const { data, error } = useQuery({
    queryKey: ["resourceTargets", path],
    queryFn: () => read<Target[]>(path),
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  });
  const { busy, error: issue, run } = useSave();
  const [ep, episode] = useState("");
  const [scene, setScene] = useState("");
  const [q, search] = useState("");
  const [only, limit] = useState(false);
  const [delta, change] = useState(new Set<string>());
  const rows = data ?? [];
  const episodes = [...new Map(rows.map((s) => [s.board, s])).values()];
  const inEpisode = rows.filter((s) => !ep || ep === s.board);
  const sceneKey = (s: Target) => s.board + "/" + s.scene;
  const scenes = [...new Map(inEpisode.map((s) => [sceneKey(s), s])).values()];
  const linked = (s: Target) => Boolean(s.basis) !== delta.has(s.id);
  const visible = inEpisode.filter(
    (s) =>
      (!scene || sceneKey(s) === scene) &&
      (!only || linked(s)) &&
      [s.code, s.scene, s.location, s.action, s.title]
        .join(" ")
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  );
  const edits = rows.filter((s) => delta.has(s.id));
  const add = edits.filter((s) => !s.basis).map((s) => s.id);
  const remove = edits.filter((s) => s.basis).map((s) => s.id);
  const cancel = () => {
    if (!delta.size || confirm(tr("放弃尚未保存的分镜关联？"))) close();
  };
  function toggle(list: Target[], on: boolean) {
    const next = new Set(delta);
    for (const s of list) {
      if (Boolean(s.basis) === on) next.delete(s.id);
      else next.add(s.id);
    }
    change(next);
  }
  return (
    <Modal
      wide
      title={tr("关联分镜 ·") + " " + item.name}
      close={cancel}
      busy={busy}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!edits.length) return close();
          run(async () => {
            await write(path + "?revision=" + item.revision, {
              add,
              remove,
              revisions: Object.fromEntries(
                edits.map((s) => [s.board, s.revision]),
              ),
            });
            refresh();
            close();
          });
        }}
      >
        <fieldset className="resourceTargets" disabled={busy}>
          <div className="targetFilters">
            <select
              aria-label={tr("选择分集")}
              value={ep}
              onChange={(e) => {
                episode(e.target.value);
                setScene("");
              }}
            >
              <option value="">{tr("全部分集")}</option>
              {episodes.map((e) => (
                <option key={e.board} value={e.board}>
                  {episodeLabel(e.number)} · {e.title}
                </option>
              ))}
            </select>
            <select
              aria-label={tr("选择场次")}
              value={scene}
              onChange={(e) => setScene(e.target.value)}
            >
              <option value="">{tr("全部场次")}</option>
              {scenes.map((s) => (
                <option key={sceneKey(s)} value={sceneKey(s)}>
                  {!ep &&
                    (isEnglish() ? episodeLabel(s.number) : s.number + " 集") +
                      " ·" +
                      " "}
                  {s.scene} · {s.location}
                </option>
              ))}
            </select>
            <input
              aria-label={tr("搜索分镜")}
              placeholder={tr("搜索镜号、场名或画面描述")}
              type="search"
              value={q}
              onChange={(e) => search(e.target.value)}
            />
          </div>
          <div className="row">
            <button
              type="button"
              className={only ? "on" : ""}
              aria-pressed={only}
              onClick={() => limit(!only)}
            >
              {tr("只看已选 ·")} {rows.filter(linked).length}
            </button>
            <nav>
              <button
                type="button"
                className="plain"
                disabled={!visible.length}
                onClick={() => toggle(visible, true)}
              >
                {tr("全选当前结果 ·")} {visible.length}
              </button>
              <button
                type="button"
                className="plain"
                disabled={!visible.some(linked)}
                onClick={() => toggle(visible, false)}
              >
                {tr("取消当前结果")}
              </button>
            </nav>
          </div>
          <div className="shotTargets">
            {visible.map((s) => (
              <button
                key={s.id}
                type="button"
                aria-pressed={linked(s)}
                onClick={() => toggle([s], !linked(s))}
              >
                {s.poster ? (
                  <img src={assetUrl(s.poster)} loading="lazy" alt="" />
                ) : (
                  <span className="noPoster">{s.code}</span>
                )}
                <span>
                  <b>
                    {isEnglish() ? episodeLabel(s.number) : s.number + " 集"} ·{" "}
                    {s.code}
                  </b>
                  <small>
                    {s.location || s.scene}　{s.action || tr("暂无画面描述")}
                  </small>
                  {s.basis && <small>{tr(s.basis)}</small>}
                </span>
                <em>{linked(s) ? "✓" : "＋"}</em>
              </button>
            ))}
          </div>
          {!data ? (
            <p>{error?.message || tr("载入分镜…")}</p>
          ) : !rows.length ? (
            <p>
              {tr("项目中还没有可用的分镜。")}
              <a href={homeUrl(project)}>{tr("去分集管理添加镜头 →")}</a>
            </p>
          ) : (
            !visible.length && <p>{tr("没有匹配的分镜，可调整筛选条件。")}</p>
          )}
        </fieldset>
        <Actions
          label={edits.length ? tr("保存关联") : tr("完成")}
          close={cancel}
          busy={busy}
          error={issue}
        >
          <small style={{ marginRight: "auto" }}>
            {isEnglish()
              ? `Link ${quantity(add.length, "镜")} · Unlink ${quantity(remove.length, "镜")}`
              : `新增 ${add.length} 镜　解除 ${remove.length} 镜`}
          </small>
        </Actions>
      </form>
    </Modal>
  );
}
