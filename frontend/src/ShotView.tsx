import { tr, isEnglish } from "./i18n";
import { LinkedAssets } from "./Catalog";
import { Preview } from "./MediaPanel";
import { useEffect, useRef, useState } from "react";
import { reviewUrl, assetUrl, type Scene, type Shot } from "./api";

function Frame({
  shot,
  side,
  lit,
}: {
  shot: Shot;
  side: "S" | "E";
  lit: boolean;
}) {
  const label = side === "S" ? "首帧" : "尾帧";
  const image = shot.frames?.[side];
  const [failed, setFailed] = useState(false);
  return (
    <figure id={"fig" + side} className={lit ? "playing" : ""}>
      {image ? (
        <>
          <a
            className="shot"
            href={assetUrl(image.original)}
            target="_blank"
            rel="noreferrer"
          >
            {failed ? (
              <div className="blank">{tr("缩图不可用，点击查看原图")}</div>
            ) : (
              <img
                alt={shot.source + tr(label)}
                src={assetUrl(image.thumbnail)}
                onError={() => setFailed(true)}
              />
            )}
            <i>{`${tr(label)} · ${tr(shot.首尾图)}`}</i>
          </a>
          <figcaption>{shot[label]}</figcaption>
        </>
      ) : (
        <div className="shot">
          <div className="blank">
            <small>
              {isEnglish()
                ? tr(label) + " / Description · Awaiting image"
                : `${tr(label)} / 文字设计 · 待出图`}
            </small>
            {shot[label]}
          </div>
          <i>{tr(label)}</i>
        </div>
      )}
    </figure>
  );
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const field = document.createElement("textarea");
    field.value = text;
    document.body.append(field);
    field.select();
    try {
      return document.execCommand("copy");
    } catch {
      return false;
    } finally {
      field.remove();
    }
  }
}

const prompts = ["H3提示", "首图提示", "尾图提示"] as const;
export function ShotView({
  shot: x,
  project,
  scene,
  light,
}: {
  shot: Shot;
  project?: string;
  scene: Scene;
  light: "S" | "E" | null;
}) {
  const pending = x.versions?.find(
    (v) => v.slot === "video" && ["待审核", "待复审"].includes(v.review || ""),
  );
  const [message, setMessage] = useState("");
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  async function onCopy(name: (typeof prompts)[number]) {
    setMessage(
      (await copy(x[name]))
        ? tr("已复制") + " " + tr(name)
        : tr("请选中文字复制"),
    );
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setMessage(""), 1800);
  }
  return (
    <>
      <div className="row">
        <span className="mono">
          {`${x.镜号}   ${x.全片入} — ${x.全片出} · ${x.净秒} ${tr("秒")}`}
        </span>
        <span className="badge">
          {tr(x.首尾图)}
          {x.工作流 ? " " + tr("· 可试拍") : ""}
        </span>
      </div>
      {project && pending && (
        <a className="pendingClip" href={reviewUrl(project, x.id, pending.id)}>
          {tr("视频 V")}
          {pending.number} · {tr(pending.review ?? "")}　{pending.name}　
          {tr("查看回片 →")}
        </a>
      )}
      <div className="pair">
        <Frame shot={x} side="S" lit={light === "S"} />
        <Frame shot={x} side="E" lit={light === "E"} />
      </div>
      {project && <LinkedAssets shot={x} project={project} />}
      {x.versions
        ?.filter((v) => v.active && (v.slot === "video" || v.slot === "audio"))
        .map((v) => (
          <div key={v.id} className="adopted">
            <span className="label">
              {v.slot === "video" ? tr("视频") : tr("音频")} · V{v.number}　
              {v.name}
            </span>
            <Preview item={v} />
          </div>
        ))}
      <div className="block">
        <p>
          <small>{tr("动作")}</small>
          {x.动作}
        </p>
        <p>
          <small>{tr("摄影")}</small>
          {`${x.景别与机位}　${x.运镜}`}
        </p>
        {x.台词 ? (
          <>
            <p className="quote">{x.台词}</p>
            <p className="sub">
              {`${x.角色} · ${x.录音方式}　${x.对白区间 === "待校时" ? tr("待校时") : x.对白区间}　${x.声画偏移}`}
            </p>
          </>
        ) : (
          <p className="sub">{tr("无对白 · 保留现场声")}</p>
        )}
      </div>
      <div id="notice">{x.核对}</div>
      <div className="two">
        <div className="block">
          <p>
            <small>{tr("接法")}</small>
            {x.接法}
          </p>
          <p>
            <small>{tr("声点")}</small>
            {x.声音切点}
          </p>
        </div>
        <div className="block">
          <p>
            <small>{tr("轴线")}</small>
            {scene.axis}
          </p>
          <p>
            <small>{tr("连戏")}</small>
            {scene.state}
          </p>
        </div>
      </div>
      <div className="row">
        <div>{`${tr("参考")}　${x.参考编号}`}</div>
        <div className="sub">
          {`${tr("种子")} ${x.随机种子} · ${x.候选生成帧} ${tr("帧")}${x.工作流 ? "　" : ""}`}
          {x.工作流 && (
            <>
              <a href={assetUrl(x.工作流)}>{tr("试拍 API JSON")}</a>
            </>
          )}
        </div>
      </div>
      {prompts.map((name) => (
        <details key={name}>
          <summary>{`${tr(name)}　${tr("展开与复制")}`}</summary>
          <p>{x[name]}</p>
          <button data-copy={name} onClick={() => onCopy(name)}>
            {tr("复制")}
            {isEnglish() ? " " : ""}
            {tr(name)}
          </button>
        </details>
      ))}
      <div id="snack" className={message ? "visible" : ""} role="status">
        {message}
      </div>
    </>
  );
}
