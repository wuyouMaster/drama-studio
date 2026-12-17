import { tr, quantity } from "./i18n";
import { useEffect, useState } from "react";
import { type Kind, type Resource, write } from "./api";
import { Actions, Modal, useSave } from "./ui";

export const kinds: Kind[] = ["人物", "场景", "道具"];
type Entry = { file: File; kind: Kind; name: string; code: string };
const placeholder = { 人物: "角色名", 场景: "场景名称", 道具: "道具名称" };

function LocalPhoto({ file }: { file: File }) {
  const [src, set] = useState("");
  useEffect(() => {
    const url = URL.createObjectURL(file);
    set(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return src ? <img src={src} alt={file.name} /> : null;
}

export function ResourceForm({
  project,
  item,
  kind,
  batch = false,
  photosOnly = false,
  close,
  saved,
}: {
  project: string;
  item?: Resource;
  kind: Kind;
  batch?: boolean;
  photosOnly?: boolean;
  close: () => void;
  saved: (id: string) => void | Promise<void>;
}) {
  const { run, error, busy } = useSave();
  const [type, changeKind] = useState(item?.kind ?? kind);
  const [entries, set] = useState<Entry[]>([]);
  const [cover, choose] = useState<File | null>(null);
  const [over, hover] = useState(false);
  const [warning, warn] = useState("");
  const url = "/projects/" + project + "/resources";
  const title = batch
    ? tr("批量建档")
    : photosOnly
      ? tr("上传参考图 ·") + " " + item!.name
      : item
        ? tr("编辑资产")
        : tr("新增资产");
  const chosen = cover ?? (!item?.cover ? entries[0]?.file : null);
  const cancel = () => {
    if (!entries.length || confirm(tr("放弃本次选择的参考图？"))) close();
  };
  function add(files: File[]) {
    if (!files.length) return;
    const invalid = files.find(
      (f) =>
        !f.size ||
        f.size > 32 * 1024 ** 2 ||
        !/[.](png|jpe?g|webp)$/i.test(f.name),
    );
    if (invalid) {
      warn(invalid.name + " " + tr("格式或大小不符合要求，请重新选择。"));
      return;
    }
    const all = [
      ...entries,
      ...files.map((file) => ({
        file,
        kind: type,
        name: file.name.replace(/\.[^.]+$/, "").slice(0, 100),
        code: "",
      })),
    ];
    if (
      all.length > 50 ||
      all.reduce((sum, x) => sum + x.file.size, 0) > 256 * 1024 ** 2
    ) {
      warn(tr("一次最多 50 张，共计不超过 256 MB。请分批添加。"));
      return;
    }
    warn("");
    set(all);
  }
  function edit(idx: number, changes: Partial<Entry>) {
    set((prev) => prev.map((e, i) => (i === idx ? { ...e, ...changes } : e)));
  }
  return (
    <Modal wide title={title} close={cancel} busy={busy}>
      <form
        className="resourceForm"
        onSubmit={(e) => {
          e.preventDefault();
          const fields = Object.fromEntries(new FormData(e.currentTarget));
          warn("");
          run(async () => {
            if ((photosOnly || batch) && !entries.length)
              throw Error(tr("请先选择参考图。"));
            const body = new FormData();
            const data = batch
              ? entries.map((x) => ({
                  kind: x.kind,
                  name: x.name,
                  code: x.code.trim() || null,
                }))
              : photosOnly
                ? {
                    kind: item!.kind,
                    name: item!.name,
                    code: item!.code,
                    description: item!.description,
                    continuity: item!.continuity,
                  }
                : { ...fields, code: String(fields.code).trim() || null };
            body.append("metadata", JSON.stringify(data));
            const ordered = batch
              ? entries
              : [...entries].sort(
                  (a, b) =>
                    Number(b.file === chosen) - Number(a.file === chosen),
                );
            for (const entry of ordered) body.append("image", entry.file);
            if (item?.cover && !chosen) body.append("keep_cover", "true");
            const path = batch
              ? url + "/batch"
              : item
                ? url + "/" + item.id + "?revision=" + item.revision
                : url;
            const result = await write(path, body, item ? "PUT" : "POST");
            await saved(result.id);
          });
        }}
      >
        <fieldset disabled={busy}>
          {batch ? (
            <div className="batchHeader">
              <label>
                {tr("默认类型")}
                <select
                  value={type}
                  onChange={(e) => {
                    const value = e.target.value as Kind;
                    changeKind(value);
                    set(entries.map((x) => ({ ...x, kind: value })));
                  }}
                >
                  {kinds.map((k) => (
                    <option key={k} value={k}>
                      {tr(k)}
                    </option>
                  ))}
                </select>
              </label>
              <p>
                {tr("每张图创建一项资产，名称和类型可逐项调整。")}
                <br />
                <small>
                  {tr(
                    "同一人物、场景或道具的多张图，请用「新增资产」或「上传参考图」。",
                  )}
                </small>
              </p>
            </div>
          ) : (
            !photosOnly && (
              <>
                <div className="resourceBasics">
                  <label>
                    {tr("类型")}
                    <select
                      name="kind"
                      value={type}
                      onChange={(e) => changeKind(e.target.value as Kind)}
                    >
                      {kinds.map((k) => (
                        <option key={k} value={k}>
                          {tr(k)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    {tr("名称")}
                    <input
                      name="name"
                      maxLength={100}
                      required
                      defaultValue={item?.name}
                      placeholder={tr(placeholder[type])}
                    />
                  </label>
                  <label>
                    {tr("资产编号")}
                    <input
                      name="code"
                      maxLength={32}
                      required={!!item}
                      defaultValue={item?.code}
                      placeholder={tr("留空自动编号")}
                    />
                  </label>
                </div>
                <div className="resourceNotes">
                  <label>
                    {type === "人物"
                      ? tr("人物设定与声音")
                      : type === "场景"
                        ? tr("空间、光线与气氛")
                        : tr("外观、材质与用途")}
                    <textarea
                      name="description"
                      rows={3}
                      maxLength={12000}
                      defaultValue={item?.description}
                    />
                  </label>
                  <label>
                    {tr("连戏要求")}
                    <textarea
                      name="continuity"
                      rows={3}
                      maxLength={12000}
                      defaultValue={item?.continuity}
                    />
                  </label>
                </div>
              </>
            )
          )}
          <div className="row">
            <h3>
              {batch ? tr("批量选择图片") : tr("参考图")}{" "}
              <small>
                {entries.length
                  ? tr("已选") + " " + quantity(entries.length, "张")
                  : !batch && !photosOnly
                    ? tr("可稍后添加")
                    : ""}
              </small>
            </h3>
            {!!entries.length && (
              <button
                type="button"
                className="plain"
                onClick={() => {
                  set([]);
                  choose(null);
                  warn("");
                }}
              >
                {tr("清空本次选择")}
              </button>
            )}
          </div>
          <label
            className={"photoDrop" + (over ? " over" : "")}
            onDragOver={(e) => {
              e.preventDefault();
              hover(true);
            }}
            onDragLeave={() => hover(false)}
            onDrop={(e) => {
              e.preventDefault();
              hover(false);
              if (!busy) add([...e.dataTransfer.files]);
            }}
          >
            <input
              multiple
              type="file"
              aria-label={tr("选择参考图")}
              accept=".jpg,.jpeg,.webp,.png"
              onChange={(e) => {
                add(Array.from(e.target.files ?? []));
                e.target.value = "";
              }}
            />
            <b>
              ↑　
              {entries.length
                ? tr("继续添加参考图")
                : tr("点击选择或拖入多张图片")}
            </b>
            <small>
              {tr(
                "PNG、JPEG、WebP · 单张 ≤ 32 MB · 每次 ≤ 50 张，共计 ≤ 256 MB",
              )}
            </small>
          </label>
          {!batch && (
            <div className="row">
              <small>
                {item?.cover
                  ? tr("默认保留原封面，点击新图可改选。")
                  : tr("多张图片归入同一资产，点击缩略图可选封面。")}
              </small>
              {item?.cover && chosen && (
                <button
                  type="button"
                  className="plain"
                  onClick={() => choose(null)}
                >
                  {tr("保留原封面")}
                </button>
              )}
            </div>
          )}
          <div className={batch ? "batchRows" : "pendingPhotos"}>
            {entries.map(({ file, kind, name, code }, i) => (
              <div key={i} className={batch ? "batchEntry" : "pendingPhoto"}>
                {batch ? (
                  <>
                    <LocalPhoto file={file} />
                    <label>
                      {tr("类型")}
                      <select
                        value={kind}
                        onChange={(e) =>
                          edit(i, { kind: e.target.value as Kind })
                        }
                      >
                        {kinds.map((k) => (
                          <option key={k} value={k}>
                            {tr(k)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      {tr("名称")}
                      <input
                        value={name}
                        maxLength={100}
                        required
                        onChange={(e) => edit(i, { name: e.target.value })}
                      />
                    </label>
                    <label>
                      {tr("编号")}
                      <input
                        maxLength={32}
                        value={code}
                        placeholder={tr("自动编号")}
                        onChange={(e) => edit(i, { code: e.target.value })}
                      />
                    </label>
                  </>
                ) : (
                  <button
                    type="button"
                    aria-label={tr("选择封面") + " " + file.name}
                    aria-pressed={chosen === file}
                    onClick={() => choose(file)}
                  >
                    <LocalPhoto file={file} />
                    {chosen === file && <b>{tr("封面")}</b>}
                    <small title={file.name}>{file.name}</small>
                  </button>
                )}
                <button
                  type="button"
                  className="removePending"
                  aria-label={tr("移除") + " " + file.name}
                  onClick={() => {
                    if (cover === file) choose(null);
                    set(entries.filter((_, j) => i !== j));
                    warn("");
                  }}
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        </fieldset>
        <Actions
          busy={busy}
          error={warning || error}
          close={cancel}
          label={
            batch
              ? tr("创建") + " " + quantity(entries.length, "项资产")
              : photosOnly
                ? tr("上传") + " " + quantity(entries.length, "张参考图")
                : item
                  ? tr("保存修改")
                  : tr("创建资产")
          }
        />
      </form>
    </Modal>
  );
}
