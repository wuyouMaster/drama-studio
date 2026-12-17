import { tr, isEnglish, locale } from "./i18n";
import { VideoPlayer } from "./VideoPlayer";
import { useState } from "react";
import {
  assetUrl,
  reviewUrl,
  loadBoard,
  write,
  type Shot,
  type Board,
  type Version,
  type Slot,
} from "./api";
import { Modal, useSave } from "./ui";

const names = { S: "首帧", E: "尾帧", video: "视频", audio: "音频" };
export function Preview({ item: v }: { item: Version }) {
  const url = assetUrl(v.asset);
  if (v.slot === "video") return <VideoPlayer key={v.id} item={v} />;
  if (v.slot === "audio")
    return <audio controls preload="metadata" src={url} />;
  return (
    <a href={url} target="_blank" rel="noreferrer">
      <img src={assetUrl(v.preview)} alt={v.name} />
    </a>
  );
}

export function MediaPanel({
  board,
  shot,
  close,
}: {
  board: Board;
  shot: Shot;
  close: () => void;
}) {
  const [latest, setLatest] = useState(board);
  const [slot, setSlot] = useState<Slot>("S");
  const [chosen, pick] = useState<string>();
  const { busy, error, run } = useSave();
  const all = latest.rows.find((r) => r.id === shot.id)?.versions ?? [];
  const versions = all.filter((v) => v.slot === slot);
  const current = versions.find((v) => v.active);
  const selected =
    versions.find((v) => v.id === chosen) ??
    versions.find((v) => !v.active) ??
    current;
  const prefix = "/episodes/" + board.id + "/shots/" + shot.id + "/versions";
  const refresh = async (id?: string) => {
    setLatest(await loadBoard(board.id));
    pick(id);
  };
  const exit = () => {
    if (latest.revision !== board.revision) location.reload();
    else close();
  };
  const adopt = (v: Version) =>
    run(async () => {
      await write(
        prefix +
          "/" +
          v.id +
          "?revision=" +
          latest.revision +
          "&active=" +
          !v.active,
      );
      await refresh(v.active ? v.id : current?.id);
    });
  const image = slot === "S" || slot === "E";
  const formats = image
    ? ".png,.jpg,.jpeg,.webp"
    : slot === "video"
      ? ".mp4,.webm"
      : ".mp3,.wav,.m4a,.ogg";
  return (
    <Modal
      title={tr("素材版本 ·") + " " + shot.镜号}
      close={exit}
      busy={busy}
      wide
    >
      <section className="mediaPanel">
        <div className="tabs">
          {(Object.keys(names) as Slot[]).map((k) => (
            <button
              key={k}
              disabled={busy}
              className={slot === k ? "on" : ""}
              onClick={() => {
                setSlot(k);
                pick(undefined);
              }}
            >
              {tr(names[k])} · {all.filter((v) => v.slot === k).length}
            </button>
          ))}
        </div>
        {!!versions.length && (
          <div
            className={
              "compare" + (!current || selected === current ? " single" : "")
            }
          >
            {[current, selected !== current ? selected : undefined].map(
              (v) =>
                v && (
                  <figure key={v.id}>
                    <figcaption>
                      {v.active ? tr("当前采用") : tr("候选对比")} · V{v.number}
                      　
                      <a href={assetUrl(v.asset)} download={v.name}>
                        {tr("下载")}
                      </a>
                    </figcaption>
                    <Preview item={v} />
                  </figure>
                ),
            )}
          </div>
        )}
        {versions.map((v) => (
          <div
            className={
              "versionRow" + (v === selected && !v.active ? " choice" : "")
            }
            key={v.id}
          >
            <button type="button" className="plain" onClick={() => pick(v.id)}>
              <span className="mono">V{v.number}</span>　{v.name}
              <small>
                {new Date(v.created).toLocaleString(locale())}　{v.note}
              </small>
            </button>
            {v.active ? (
              <span className="label">{tr("已采用")}</span>
            ) : (
              <button onClick={() => pick(v.id)} disabled={busy}>
                {selected === v ? tr("预览中") : tr("对比")}
              </button>
            )}
            {slot === "video" && (
              <a href={reviewUrl(board.project!, shot.id, v.id)}>
                {tr(v.review ?? "")} ↗
              </a>
            )}
            {(slot !== "video" || v.review === "已通过" || v.active) && (
              <button disabled={busy} onClick={() => adopt(v)}>
                {v.active ? tr("取消采用") : tr("采用")}
              </button>
            )}
          </div>
        ))}
        {!versions.length && (
          <p className="empty">
            {tr("还没有")}
            {tr(names[slot])}
            {tr("版本")}
          </p>
        )}
        {slot === "video" &&
        versions.some((v) => v.review === "待返工" || v.review === "返工中") ? (
          <p className="notice">
            {tr("此镜有未完成的返工，请点击上方返工版本进入审核页重交。")}
          </p>
        ) : (
          <form
            key={slot}
            className="upload"
            onSubmit={(event) => {
              event.preventDefault();
              const body = new FormData(event.currentTarget);
              const form = event.currentTarget;
              run(async () => {
                const result = await write(
                  prefix + "?revision=" + latest.revision + "&slot=" + slot,
                  body,
                  "POST",
                );
                await refresh(result.version);
                form.reset();
              });
            }}
          >
            <label>
              {tr("添加")}
              {tr(names[slot])}
              {isEnglish() ? " version" : "版本"}
              <input type="file" name="file" required accept={formats} />
            </label>
            <label>
              {tr("版本备注")}
              <input
                name="note"
                maxLength={500}
                placeholder={tr("模型、修改点或拍摄说明")}
              />
            </label>
            <button className="primary" disabled={busy}>
              {busy ? tr("处理中…") : tr("上传新版本")}
            </button>
          </form>
        )}
        <small>
          {formats.replaceAll(",", " / ")} {tr("· 最大")}{" "}
          {image ? 32 : slot === "video" ? 1024 : 64} MB。
          {slot === "video"
            ? tr("视频先送审，审核通过后可采用。")
            : tr("首版自动采用，后续版本可对比后手动采用。")}
        </small>
        {error && <p role="alert">{error}</p>}
      </section>
    </Modal>
  );
}
