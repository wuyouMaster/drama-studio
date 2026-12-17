import { useState } from "react";
import { boardUrl, homeUrl, write, type Project } from "./api";
import { locale, tr } from "./i18n";
import { Icon } from "./Navigation";
import { Modal, useSave } from "./ui";

export function DemoEntry({ demo }: { demo?: Project }) {
  const { busy, error, run } = useSave();
  if (demo)
    return (
      <a
        className="demoEntry"
        href={homeUrl(demo.id) + (demo.archived ? "&archive=1" : "")}
      >
        <Icon name="scene" />
        {tr("打开演示项目")}
      </a>
    );

  function importDemo() {
    run(async () => {
      const { id } = await write("/demo", { locale: locale() }, "POST");
      location.href = homeUrl(id);
    });
  }
  return (
    <>
      <button
        className="demoEntry"
        disabled={busy}
        aria-live="polite"
        onClick={importDemo}
      >
        <Icon name="scene" />
        {busy ? tr("正在导入…") : tr("导入演示项目")}
      </button>
      {error && (
        <p className="demoError" role="alert">
          {error}
        </p>
      )}
    </>
  );
}

function ClearDemo({
  project,
  close,
}: {
  project: Project;
  close: () => void;
}) {
  const { busy, error, run } = useSave();
  function clear() {
    run(async () => {
      await write(
        "/demo/" + encodeURIComponent(project.id),
        undefined,
        "DELETE",
      );
      location.replace("/");
    });
  }
  return (
    <Modal title={tr("清除演示项目")} close={close} busy={busy}>
      <div className="formGrid">
        <b className="full demoTitle">{project.title}</b>
        <p className="full">
          {tr(
            "将永久删除此演示项目，包括体验期间的全部更改和上传的素材。其他项目不受影响。",
          )}
        </p>
      </div>
      <footer>
        {error && <p role="alert">{error}</p>}
        <div className="row">
          <button disabled={busy} onClick={close}>
            {tr("取消")}
          </button>
          <button
            className="demoConfirm"
            disabled={busy}
            aria-live="polite"
            onClick={clear}
          >
            {busy ? tr("正在清除…") : tr("确认清除")}
          </button>
        </div>
      </footer>
    </Modal>
  );
}

export function DemoGuide({
  project,
  admin,
}: {
  project: Project;
  admin: boolean;
}) {
  const [confirming, confirm] = useState(false);
  const first = project.episodes.find(
    (e) => e.number === 1 && !e.archived && e.demo_guide,
  );
  return (
    <div className="row demoGuide">
      {!project.archived && first && (
        <p>
          <a href={boardUrl(first.id) + "#B03"}>{tr("从第 1 集 B03 镜开始")}</a>
          {tr("，核对关联资产，再到回片审核对比两个版本。")}
        </p>
      )}
      {admin && (
        <button
          className="plain"
          aria-haspopup="dialog"
          onClick={() => confirm(true)}
        >
          {tr("清除演示项目")}
        </button>
      )}
      {admin && confirming && (
        <ClearDemo project={project} close={() => confirm(false)} />
      )}
    </div>
  );
}
