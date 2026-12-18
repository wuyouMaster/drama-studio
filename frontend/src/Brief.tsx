import { useQuery } from "@tanstack/react-query";
import { read, reviewUrl, homeUrl } from "./api";
import { shotFieldLabel, tr } from "./i18n";
import { useAccess } from "./Identity";
import { Modal } from "./ui";

type Ref = {
  resource_id: string;
  photo_id: string;
  name: string;
  number: number;
  checksum: string;
  kind: string;
};
export type InputsSnapshot = {
  fingerprint: string;
  shot_revision: number;
  task_id: string | null;
  script: Record<string, string | number>;
  references: Ref[];
  status: string;
  missing: string[];
};
type Origin = InputsSnapshot & {
  source: string;
  generation_id?: string;
  executor?: string;
  actor: string;
  job: string;
  batch_id: string | null;
  changed: boolean;
};
type BriefInfo = {
  current: InputsSnapshot;
  origin: Origin | null;
  notes: {
    version: string;
    number: number;
    action: string;
    message: string;
    time_ms: number | null;
  }[];
};

export function InputSummary({
  basis,
  compact = false,
}: {
  basis: InputsSnapshot;
  compact?: boolean;
}) {
  const keys = compact
    ? ["动作", "台词", "净帧"]
    : [
        "动作",
        "台词",
        "净帧",
        "首帧",
        "尾帧",
        "角色",
        "景别与机位",
        "运镜",
        "录音方式",
        "声画偏移",
        "声音切点",
        "接法",
        "核对",
        "参考编号",
        "首图提示",
        "尾图提示",
        "H3提示",
        "随机种子",
        "候选生成帧",
      ];
  return (
    <div className="inputSummary">
      <dl>
        {keys
          .filter((k) => basis.script[k])
          .map((k) => (
            <div key={k}>
              <dt>{shotFieldLabel(k)}</dt>
              <dd>{basis.script[k]}</dd>
            </div>
          ))}
      </dl>
      {basis.status && (
        <p className="sub">
          {tr("参考状态")} · {tr(basis.status)}
          {!!basis.missing?.length && " · " + basis.missing.join(" / ")}
        </p>
      )}
      {basis.references.map((ref) => (
        <a
          className="refStamp"
          target="_blank"
          rel="noreferrer"
          key={ref.resource_id}
          href={
            "/api/v1/resources/" + ref.resource_id + "/photos/" + ref.photo_id
          }
        >
          <b>
            {ref.name} · V{ref.number}
          </b>{" "}
          <code title={ref.checksum}>
            SHA-256 {ref.checksum.substring(0, 16)}…
          </code>{" "}
          ↗
        </a>
      ))}
      {!basis.references.length && <small>{tr("没有选定的参考图")}</small>}
      <div className="sub">
        {tr("输入摘要")}　
        <code title={basis.fingerprint}>{basis.fingerprint.slice(0, 20)}…</code>
      </div>
    </div>
  );
}

export function Brief({
  project,
  shot,
  version,
  close,
}: {
  project: string;
  shot: string;
  version?: string;
  close: () => void;
}) {
  const { data, error } = useQuery({
    queryKey: ["brief", project, shot, version],
    queryFn: () =>
      read<BriefInfo>(
        "/projects/" +
          project +
          "/shots/" +
          shot +
          "/brief" +
          (version ? "?version=" + version : ""),
      ),
  });
  const old = data?.origin;
  const { make, check } = useAccess(project);
  return (
    <Modal wide title={tr(version ? "交付依据" : "镜头任务包")} close={close}>
      <div className="deskBrief">
        {error ? (
          <p role="alert">{error.message}</p>
        ) : !data ? (
          <p>{tr("载入中…")}</p>
        ) : (
          <>
            {version &&
              (!old ? (
                <p className="notice">{tr("来源未记录")}</p>
              ) : (
                <>
                  <div className="row">
                    <span className="label">{tr(old.source)}</span>
                    <strong>{old.actor}</strong>
                    {old.job && <code>{old.job}</code>}
                    {old.generation_id && (make || check) && (
                      <a
                        href={
                          homeUrl(project) +
                          "&view=generation&job=" +
                          old.generation_id
                        }
                      >
                        {tr("生成任务")} · {tr(old.executor || "AI 生成")} ↗
                      </a>
                    )}
                    {old.task_id && (
                      <a
                        href={
                          homeUrl(project) + "&view=tasks&task=" + old.task_id
                        }
                      >
                        {tr("关联任务")} ↗
                      </a>
                    )}
                  </div>
                  {old.fingerprint !== data.current.fingerprint && (
                    <p className="notice">
                      {tr("与当前输入不同，请核对以下两份记录。")}
                    </p>
                  )}
                </>
              ))}
            <section className={old ? "deskCompare" : ""}>
              {old && (
                <article>
                  <h3>
                    {tr("交付时使用")} · R{old.shot_revision}
                  </h3>
                  <InputSummary basis={old} />
                </article>
              )}
              <article>
                <h3>
                  {tr("当前镜头")} · R{data.current.shot_revision}
                </h3>
                <InputSummary basis={data.current} />
              </article>
            </section>
            <a href={homeUrl(project) + "&view=inputs&shot=" + shot}>
              {tr("查看参考依赖")} ↗
            </a>
            {data.notes.length > 0 && <h3>{tr("最近审核意见")}</h3>}
            {data.notes.map((n, i) => (
              <p key={i}>
                <a href={reviewUrl(project, shot, n.version)}>
                  V{n.number} · {tr(n.action)} ↗
                </a>
                　{n.message}
              </p>
            ))}
          </>
        )}
      </div>
    </Modal>
  );
}
