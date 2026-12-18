import { tr, quantity, subtitle, isEnglish } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { Actions, Modal, useSave } from "./ui";
import {
  boardUrl,
  reviewUrl,
  revisionQuery,
  write,
  type Board,
  type Slot,
  type Shot,
} from "./api";

const photo = ".png,.jpg,.jpeg,.webp";
const specs = {
  video: ["视频", ".mp4,.webm", 1024],
  S: ["首帧", photo, 32],
  E: ["尾帧", photo, 32],
  audio: ["音频", ".mp3,.wav,.m4a,.ogg", 64],
} as const;
type Mode = "新建镜头" | "已有镜头" | "批量建镜";
type Files = Partial<Record<Slot, File>>;
type Clip = { file: File; code: string; frames: number; done?: boolean };
const validCode = /^[A-Za-z0-9_-]{1,32}$/;
function codeFor(scene: string, used: Set<string>) {
  const prefix = scene.length <= 26 ? scene : "S";
  let i = 1;
  while (used.has(prefix + String(i).padStart(3, "0"))) i++;
  return prefix + String(i).padStart(3, "0");
}
function Picker({
  slot,
  file,
  multiple = false,
  select,
}: {
  slot: Slot;
  file?: File;
  multiple?: boolean;
  select: (files: File[]) => void;
}) {
  const [label, accept, size] = specs[slot];
  const title = tr(label);
  const [over, hover] = useState(false);
  const [url, preview] = useState("");
  useEffect(() => {
    if (!file) {
      preview("");
      return;
    }
    const link = URL.createObjectURL(file);
    preview(link);
    return () => URL.revokeObjectURL(link);
  }, [file]);
  return (
    <div className="pickFile">
      <label
        className={(over ? "over " : "") + (file ? "selected" : "")}
        onDragOver={(e) => {
          e.preventDefault();
          hover(true);
        }}
        onDragLeave={() => hover(false)}
        onDrop={(e) => {
          e.preventDefault();
          hover(false);
          select(Array.from(e.dataTransfer.files));
        }}
      >
        <input
          type="file"
          aria-label={multiple ? tr("选择多个视频") : tr("选择") + title}
          accept={accept}
          multiple={multiple}
          onChange={(e) => {
            select(Array.from(e.target.files ?? []));
            e.target.value = "";
          }}
        />
        {url && file && accept === photo ? (
          <img src={url} alt={title} />
        ) : (
          <span className="upIcon">{file ? "✓" : "↑"}</span>
        )}
        <span>
          <b>
            {multiple
              ? tr("拖入或选择多个视频")
              : file
                ? title
                : tr("选择") + title}
          </b>
          <small>
            {file
              ? file.name + " · " + (file.size / 1048576).toFixed(2) + " MB"
              : accept
                  .replaceAll(".", "")
                  .replaceAll(",", " / ")
                  .toUpperCase() +
                " · " +
                size +
                " MB"}
          </small>
        </span>
      </label>
      {file && (
        <button
          type="button"
          className="clearFile"
          aria-label={tr("移除") + (isEnglish() ? " " : "") + title}
          onClick={() => select([])}
        >
          ×
        </button>
      )}
    </div>
  );
}
function measure(file: File, apply: (n: number) => void, finish: () => void) {
  const video = document.createElement("video");
  const url = URL.createObjectURL(file);
  const release = () => {
    video.onerror = null;
    video.onloadedmetadata = null;
    clearTimeout(timeout);
    finish();
    URL.revokeObjectURL(url);
  };
  const timeout = window.setTimeout(release, 3500);
  video.preload = "metadata";
  video.onloadedmetadata = () => {
    const frames = Math.round(video.duration * 24);
    if (frames > 0 && frames <= 86400) apply(frames);
    release();
  };
  video.onerror = release;
  video.src = url;
}
export function UploadShots({
  board: initialBoard,
  shot,
  initial,
  close,
}: {
  board: Board;
  shot?: Shot;
  initial: Mode;
  close: () => void;
}) {
  const { busy, error, run } = useSave();
  const [board] = useState(initialBoard);
  const [mode, choose] = useState<Mode>(initial);
  const batch = mode === "批量建镜";
  const existing = mode === "已有镜头";
  const [uid, pick] = useState(shot?.id ?? board.rows[0]?.id ?? "");
  const selected = board.rows.find((r) => r.id === uid);
  const [scene, setScene] = useState(shot?.场 ?? board.allScenes?.[0]?.k ?? "");
  const [newScene, create] = useState(board.allScenes?.length ? "" : "A");
  const [title, setTitle] = useState(
    board.allScenes?.length ? "" : tr("第一场"),
  );
  const prefix = scene || newScene;
  const used = new Set([
    ...board.rows.map((s) => s.镜号),
    ...(board.removed ?? []).map((s) => s.code),
  ]);
  const [code, setCode] = useState<string>();
  const nextCode = code ?? codeFor(prefix, used);
  const [frames, setFrames] = useState(96);
  const [description, describe] = useState("");
  const [files, setFiles] = useState<Files>({});
  const [clips, setClips] = useState<Clip[]>([]);
  const [warning, warn] = useState("");
  const [revision, setRevision] = useState(board.revision!);
  const [progress, show] = useState("");
  const [note, remark] = useState("");
  const done = clips.filter((c) => c.done);
  const pending = clips.filter((c) => !c.done);
  const rework =
    existing &&
    selected?.versions?.some(
      (v) =>
        v.slot === "video" && ["待返工", "返工中"].includes(v.review || ""),
    );
  const go = (value: string) => {
    history.replaceState(null, "", boardUrl(board.id) + "#" + value);
    location.reload();
  };
  function cancel() {
    if (
      (pending.length || Object.keys(files).length) &&
      !confirm(tr("放弃未上传的文件选择？已经上传的镜头会保留。"))
    )
      return;
    if (done.length) go(done[0].code);
    else close();
  }
  const latestVideo = useRef<File | undefined>(undefined);
  const edited = useRef(new WeakSet<File>());
  const [reading, count] = useState(0);
  function probe(file: File, apply: (n: number) => void) {
    count((n) => n + 1);
    measure(
      file,
      (n) => {
        if (!edited.current.has(file)) apply(n);
      },
      () => count((n) => n - 1),
    );
  }
  function attach(slot: Slot, items: File[]) {
    warn("");
    if (!batch && items.length > 1) {
      warn(tr("每个位置只能放一个文件。多个视频请用「批量建镜」。"));
      return;
    }
    const [label, extensions, limit] = specs[slot];
    for (const f of items) {
      if (
        !extensions.split(",").some((e) => f.name.toLowerCase().endsWith(e)) ||
        !f.size ||
        f.size > limit * 1048576
      ) {
        warn(f.name + " " + tr("不符合") + tr(label) + tr("格式或大小限制。"));
        return;
      }
    }
    if (batch) {
      const taken = new Set([...used, ...clips.map((c) => c.code)]);
      const added = items.map((file) => {
        const stem = file.name.replace(/\.[^.]+$/, "");
        const code =
          validCode.test(stem) && !taken.has(stem)
            ? stem
            : codeFor(prefix, taken);
        taken.add(code);
        probe(file, (n) =>
          setClips((list) =>
            list.map((c) =>
              c.file === file && !c.done ? { ...c, frames: n } : c,
            ),
          ),
        );
        return { file, code, frames: 96 };
      });
      setClips((prev) => [...prev, ...added]);
      return;
    }
    const updated = { ...files };
    const file = items[0];
    if (file) updated[slot] = file;
    else delete updated[slot];
    setFiles(updated);
    if (slot === "video" && file)
      probe(file, (n) => {
        if (latestVideo.current === file) setFrames(n);
      });
    if (slot === "video") latestVideo.current = file;
  }
  function modify(file: File, patch: Partial<Clip>) {
    if (patch.frames !== undefined) edited.current.add(file);
    setClips((list) =>
      list.map((c) => (c.file === file ? { ...c, ...patch } : c)),
    );
  }
  async function submit() {
    if (reading > 0) return;
    if (existing && !selected) throw Error(tr("请选择已有镜头"));
    if (existing && files.video && rework)
      throw Error(tr("本镜有返工任务，请从回片审核页重交视频。"));
    if (!existing && (!validCode.test(prefix) || (!scene && !title.trim())))
      throw Error(tr("请填写有效的场号和场名。"));
    if (!existing && !scene && board.allScenes?.some((s) => s.k === newScene))
      throw Error(tr("这个场号已存在，请选择已有场次。"));
    const rows = batch
      ? pending.map((c) => ({
          code: c.code,
          frames: c.frames,
          assets: { video: c.file } as Files,
        }))
      : [{ code: existing ? selected!.镜号 : nextCode, frames, assets: files }];
    if (!rows.length || !Object.keys(rows[0].assets).length)
      throw Error(tr("请先选择要上传的文件。"));
    const reserved = new Set([...used, ...done.map((c) => c.code)]);
    for (const row of rows) {
      if (!validCode.test(row.code))
        throw Error(tr("镜号为 1 至 32 位字母、数字、下划线或短横线。"));
      if (!existing && reserved.has(row.code))
        throw Error(
          row.code + " " + tr("镜号重复，请换一个镜号或选择「已有镜头」。"),
        );
      reserved.add(row.code);
    }
    let rev = revision;
    for (const [i, row] of rows.entries()) {
      const form = new FormData();
      const info = existing
        ? { uid }
        : {
            shot: {
              镜号: row.code,
              场: prefix,
              净帧: row.frames,
              动作: batch ? "" : description,
              场次: scene || done.length || i ? undefined : { title },
            },
          };
      form.append("metadata", JSON.stringify({ ...info, note }));
      for (const [k, f] of Object.entries(row.assets)) form.append(k, f);
      show(tr("上传") + " " + row.code + " · " + (i + 1) + " / " + rows.length);
      try {
        const result = await write(
          "/episodes/" +
            board.id +
            "/uploads" +
            revisionQuery(rev, existing ? selected : undefined),
          form,
          "POST",
        );
        rev = result.revision!;
        setRevision(rev);
        if (batch) modify(row.assets.video!, { done: true });
      } catch (e) {
        throw Error(
          row.code + " · " + (e instanceof Error ? e.message : tr("上传失败")),
        );
      }
    }
    go(done[0]?.code ?? rows[0].code);
  }
  return (
    <Modal
      wide
      title={tr("上传镜头 ·") + " " + subtitle(board.subtitle)}
      close={cancel}
      busy={busy}
    >
      <form
        className="shotUpload"
        onSubmit={(e) => {
          e.preventDefault();
          warn("");
          run(submit);
        }}
      >
        <fieldset disabled={busy}>
          <div className="tabs">
            {(["新建镜头", "已有镜头", "批量建镜"] as const).map((m) => (
              <button
                type="button"
                key={m}
                className={mode === m ? "on" : ""}
                disabled={
                  !!done.length || (m === "已有镜头" && !board.rows.length)
                }
                onClick={() => {
                  choose(m);
                  warn("");
                }}
              >
                {tr(m)}
              </button>
            ))}
          </div>
          {existing ? (
            <label>
              {tr("上传到")}
              <select value={uid} onChange={(e) => pick(e.target.value)}>
                {board.rows.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.镜号}　{s.场名} · {s.动作.slice(0, 28)}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <>
              <div className="uploadFields">
                <label>
                  {tr("所属场次")}
                  <select
                    disabled={!!done.length}
                    value={scene}
                    onChange={(e) => setScene(e.target.value)}
                  >
                    {board.allScenes?.map((s) => (
                      <option key={s.k} value={s.k}>
                        {s.k} · {s.title}
                      </option>
                    ))}
                    <option value="">{tr("＋ 新建场次")}</option>
                  </select>
                </label>
                {!scene && (
                  <>
                    <label>
                      {tr("场号")}
                      <input
                        required
                        value={newScene}
                        maxLength={32}
                        disabled={!!done.length}
                        onChange={(e) => create(e.target.value)}
                      />
                    </label>
                    <label>
                      {tr("场名")}
                      <input
                        required
                        value={title}
                        maxLength={100}
                        disabled={!!done.length}
                        onChange={(e) => setTitle(e.target.value)}
                      />
                    </label>
                  </>
                )}
              </div>
              {!batch && (
                <div className="uploadFields">
                  <label>
                    {tr("镜号")}
                    <input
                      name="code"
                      maxLength={32}
                      value={nextCode}
                      onChange={(e) => setCode(e.target.value)}
                    />
                  </label>
                  <label>
                    {tr("净帧 ·")} {(frames / 24).toFixed(2)} {tr("秒")}
                    <input
                      type="number"
                      name="frames"
                      min={1}
                      max={86400}
                      required
                      value={frames || ""}
                      onChange={(e) => {
                        latestVideo.current = undefined;
                        setFrames(Number(e.target.value));
                      }}
                    />
                  </label>
                  <label>
                    {tr("画面描述")}
                    <input
                      value={description}
                      onChange={(e) => describe(e.target.value)}
                      maxLength={12000}
                      placeholder={tr("选填，可稍后编辑分镜")}
                    />
                  </label>
                </div>
              )}
            </>
          )}
          {batch ? (
            <>
              <p className="sub">
                {tr(
                  "一个视频新建一镜，依次上传。可修改建议镜号和时长，已成功的镜头会保留。",
                )}
              </p>
              <Picker
                slot="video"
                multiple
                select={(f) => attach("video", f)}
              />
              {clips.map((c, i) => (
                <div className="clipLine" key={i}>
                  <span>{c.file.name}</span>
                  <label>
                    {tr("镜号")}
                    <input
                      maxLength={32}
                      value={c.code}
                      disabled={c.done}
                      onChange={(e) => modify(c.file, { code: e.target.value })}
                    />
                  </label>
                  <label>
                    {tr("净帧")}
                    <input
                      type="number"
                      required
                      min="1"
                      max="86400"
                      value={c.frames || ""}
                      disabled={c.done}
                      onChange={(e) =>
                        modify(c.file, { frames: Number(e.target.value) })
                      }
                    />
                  </label>
                  {c.done ? (
                    <small>{tr("已上传")}</small>
                  ) : (
                    <button
                      type="button"
                      onClick={() =>
                        setClips((list) => list.filter((x) => x !== c))
                      }
                    >
                      {tr("移除")}
                    </button>
                  )}
                </div>
              ))}
            </>
          ) : (
            <>
              <p className="sub">
                {tr("选择或拖入至少一个文件。")}
                {existing
                  ? tr("上传后保留历史版本。")
                  : tr("各类素材都可单独上传，场次和镜头随文件一起保存。")}
              </p>
              {rework && (
                <a href={reviewUrl(board.project!, uid, "") + "&filter=rework"}>
                  {tr("此镜有返工任务，前往回片审核重交视频 →")}
                </a>
              )}
              <div className="fileGrid">
                {(Object.keys(specs) as Slot[]).map((k) => (
                  <Picker
                    key={k}
                    slot={k}
                    file={files[k]}
                    select={(f) => attach(k, f)}
                  />
                ))}
              </div>
            </>
          )}
          <label>
            {tr("版本备注")}
            <input
              name="note"
              value={note}
              onChange={(e) => remark(e.target.value)}
              maxLength={500}
              placeholder={tr("选填，如拍摄日期、版本差异")}
            />
          </label>
          <small>
            {tr("视频上传后进入待审核。")}
            {!existing &&
              tr("时长按 24 帧/秒换算，无法读取时默认 96 帧，可手动修改。")}
          </small>
        </fieldset>
        <Actions
          busy={busy || reading > 0}
          error={warning || error}
          close={cancel}
          label={
            batch
              ? tr("上传") + " " + quantity(pending.length, "镜")
              : existing
                ? tr("上传新版本")
                : tr("创建并上传")
          }
        >
          {reading > 0 && (
            <small role="status">{tr("正在读取视频时长…")}</small>
          )}
          {busy && <small role="status">{progress}</small>}
        </Actions>
      </form>
    </Modal>
  );
}
