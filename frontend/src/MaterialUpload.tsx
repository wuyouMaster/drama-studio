import { useState } from "react";
import { useAccess } from "./Identity";
import { Icon } from "./Navigation";
import { episodeLabel, isEnglish, quantity, tr } from "./i18n";
import { write } from "./api";
import { Modal, Actions, useSave } from "./ui";
import type { MaterialsData } from "./projectIndex";

const say = (zh: string, en: string) => (isEnglish() ? en : zh);

export function MaterialUpload({
  project,
  data,
  onDone,
  shot,
}: {
  project: string;
  data: MaterialsData;
  onDone: () => void;
  shot?: string;
}) {
  const { make } = useAccess(project);
  const [open, setOpen] = useState(false);
  const [message, inform] = useState("");
  const [board, choose] = useState("");
  const [selected, select] = useState("");
  const [count, setCount] = useState(0);
  const { busy, error, run } = useSave();
  if (!make || data.archived) return null;
  function start() {
    const target = data.shots.find((s) => s.id === shot);
    choose(target?.board ?? "");
    select(target?.id ?? "");
    setCount(0);
    inform("");
    setOpen(true);
  }
  const close = () => setOpen(false);
  return (
    <>
      <button className="primary productionUpload" onClick={start}>
        <Icon name="upload" />
        {tr("上传制作文件")}
      </button>
      {message && (
        <span className="sub" role="status">
          {message}
        </span>
      )}
      {open && (
        <Modal title={tr("上传制作文件")} busy={busy} close={close}>
          <form
            className="productionBatch"
            onSubmit={(e) => {
              e.preventDefault();
              const form = new FormData(e.currentTarget);
              if (board) form.set("board", board);
              if (selected) form.set("shot", selected);
              void run(async () => {
                const result = await write<{ created: number }>(
                  `/projects/${encodeURIComponent(project)}/materials`,
                  form,
                  "POST",
                );
                inform(
                  result.created === 0
                    ? tr("本批没有新增文件，相同的文件已收录。")
                    : say(
                        "新增 " +
                          result.created +
                          " 份，重复 " +
                          (count - result.created) +
                          " 份",
                        result.created +
                          " added · " +
                          (count - result.created) +
                          " duplicates",
                      ),
                );
                close();
                onDone();
              });
            }}
          >
            <p className="sub">
              {say(
                "收录制作资料，保留原有版本与采用状态。提交新回片请从分镜台上传。",
                "Store supporting files without changing selected versions. Submit new takes from the shot editor.",
              )}
            </p>
            <div className="productionTarget">
              <label>
                {tr("分集")}
                <select
                  value={board}
                  disabled={busy}
                  onChange={(e) => {
                    choose(e.target.value);
                    select("");
                  }}
                >
                  <option value="">{say("项目级文件", "Project files")}</option>
                  {data.episodes.map((e) => (
                    <option key={e.id} value={e.id}>
                      {episodeLabel(e.number)} · {e.title}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {tr("镜号")}
                <select
                  value={selected}
                  disabled={busy || !board}
                  onChange={(e) => select(e.target.value)}
                >
                  <option value="">
                    {say("不指定镜头", "No specific shot")}
                  </option>
                  {data.shots
                    .filter((s) => s.board === board)
                    .map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.code}
                      </option>
                    ))}
                </select>
              </label>
            </div>
            <label>
              {say("分类标签", "Category label")}
              <input
                name="label"
                maxLength={64}
                placeholder={say(
                  "如 审片图、音效分轨",
                  "e.g. Review stills, audio stems",
                )}
                disabled={busy}
              />
            </label>
            <label>
              {say("选择文件", "Choose files")}
              <input
                type="file"
                multiple
                required
                name="files"
                disabled={busy}
                accept=".jpg,.jpeg,.png,.webp,.mp3,.m4a,.wav,.ogg,.mp4,.webm,.json,.csv,.tsv,.srt,.ass,.vtt,.txt,.md"
                onChange={(e) => setCount(e.target.files?.length ?? 0)}
              />
            </label>
            <p className="sub">
              {say(
                "每批最多 50 份、共 1 GiB。单份上限为图片 32 MiB、音频 64 MiB、视频 1 GiB、UTF-8 文档或 JSON 16 MiB。",
                "Up to 50 files and 1 GiB per batch. Per file: images 32 MiB, audio 64 MiB, video 1 GiB, UTF-8 text or JSON 16 MiB.",
              )}
            </p>
            <Actions
              busy={busy}
              close={close}
              label={
                say("收录文件", "Add files") +
                (count ? " · " + quantity(count, "份") : "")
              }
              error={error}
            />
          </form>
        </Modal>
      )}
    </>
  );
}
