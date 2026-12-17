import { tr } from "./i18n";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { read, write } from "./api";
import { Modal, useSave } from "./ui";
import "./storage.css";

type Key = "access_id" | "access_secret" | "cdn_key";
type Config = {
  mode: "oss" | "local";
  region: string;
  bucket: string;
  prefix: string;
  direct: boolean;
  cdn: boolean;
  domain: string;
  ttl: number;
  managed: Key[];
  configured: Record<Key, boolean>;
};
function StorageForm({
  initial,
  close,
}: {
  initial: Config;
  close: () => void;
}) {
  const { configured, managed, ...base } = initial;
  const [draft, set] = useState(base);
  const [checked, check] = useState("");
  const { busy, run, error } = useSave();
  const cloud = draft.mode === "oss";
  function secret(k: Key, label: string) {
    return (
      <label>
        {tr(label)}
        <input
          type="password"
          autoComplete="new-password"
          name={k}
          disabled={managed.includes(k)}
          placeholder={
            managed.includes(k)
              ? tr("已由环境变量提供")
              : configured[k]
                ? tr("已配置，留空保留")
                : tr("请输入凭据")
          }
        />
      </label>
    );
  }
  return (
    <Modal title={tr("存储与加速")} close={close} wide busy={busy}>
      <form
        autoComplete="off"
        onChange={() => check("")}
        onSubmit={(e) => {
          e.preventDefault();
          const testing =
            (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value") ===
            "probe";
          const data = {
            ...draft,
            ...Object.fromEntries(new FormData(e.currentTarget)),
          };
          run(async () => {
            if (testing) {
              await write("/storage/probe", data, "POST");
              check(
                "OSS 写入、分段读取和删除测试通过。浏览器跨域与 CDN 需另行验证。",
              );
            } else {
              await write("/storage", data);
              close();
            }
          });
        }}
      >
        <fieldset disabled={busy} className="storePanel">
          <div className="row">
            <h3>{tr("新上传的素材")}</h3>
            <small>
              {tr("全站设置 · 当前使用")}
              {initial.mode === "oss" ? tr("阿里云 OSS") : tr("本地磁盘")}
            </small>
          </div>
          <div className="storeChoice">
            {(["local", "oss"] as const).map((mode) => (
              <button
                type="button"
                key={mode}
                aria-pressed={draft.mode === mode}
                onClick={() => {
                  set({ ...draft, mode });
                  check("");
                }}
              >
                <b>{mode === "oss" ? tr("阿里云 OSS") : tr("本地磁盘")}</b>
                <small>
                  {mode === "oss"
                    ? tr("私有对象存储，可开启直传和 CDN 加速")
                    : tr("由制片台保存和分发，适合本机制作")}
                </small>
              </button>
            ))}
          </div>
          <p>
            {tr(
              "适用于分镜图、参考图、视频、音频和缩略图。切换只影响新文件，已有素材保留原位置。",
            )}
          </p>
          {cloud && (
            <>
              <section>
                <h3>{tr("私有存储空间")}</h3>
                <div className="storeGrid">
                  <label>
                    {tr("Bucket 名称")}
                    <input
                      required
                      value={draft.bucket}
                      placeholder="my-drama-media"
                      onChange={(e) =>
                        set({ ...draft, bucket: e.target.value.trim() })
                      }
                    />
                  </label>
                  <label>
                    {tr("地域 ID")}
                    <input
                      required
                      value={draft.region}
                      placeholder="cn-hangzhou"
                      onChange={(e) =>
                        set({ ...draft, region: e.target.value.trim() })
                      }
                    />
                  </label>
                  <label>
                    {tr("目录前缀")}
                    <input
                      required
                      value={draft.prefix}
                      onChange={(e) =>
                        set({ ...draft, prefix: e.target.value })
                      }
                    />
                  </label>
                  <label>
                    {tr("OSS 下载链接有效期（秒）")}
                    <input
                      type="number"
                      min="60"
                      max="86400"
                      required
                      value={draft.ttl || ""}
                      onChange={(e) =>
                        set({ ...draft, ttl: Number(e.target.value) })
                      }
                    />
                  </label>
                  {secret("access_id", "AccessKey ID")}
                  {secret("access_secret", "AccessKey Secret")}
                </div>
                <small>
                  {tr(
                    "优先使用服务端环境变量。手填凭据会明文存入服务端仅当前系统用户可读的配置文件，保存后不会回显。",
                  )}
                </small>
              </section>
              <section>
                <label className="storeToggle">
                  <input
                    type="checkbox"
                    checked={draft.direct}
                    onChange={(e) =>
                      set({ ...draft, direct: e.target.checked })
                    }
                  />
                  {tr("浏览器和 MCP 直传 OSS")}
                </label>
                <p>
                  {tr("开启后请为 Bucket 放行本站来源")}{" "}
                  <code>{location.origin}</code>{" "}
                  {tr(
                    "的 POST、PUT 请求和 Content-MD5 请求头。大于 4 MB 的文件会分片直传。请为",
                  )}{" "}
                  <code>{draft.prefix}/staging/</code>{" "}
                  {tr("设置临时对象和未合并分片的过期规则。")}
                </p>
              </section>
              <section>
                <label className="storeToggle">
                  <input
                    type="checkbox"
                    checked={draft.cdn}
                    onChange={(e) => set({ ...draft, cdn: e.target.checked })}
                  />
                  {tr("启用 CDN 下载与播放加速")}
                </label>
                {draft.cdn ? (
                  <>
                    <div className="storeGrid">
                      <label>
                        {tr("HTTPS 加速域名")}
                        <input
                          required
                          value={draft.domain}
                          placeholder="media.example.com"
                          onChange={(e) =>
                            set({
                              ...draft,
                              domain: e.target.value.trim().toLowerCase(),
                            })
                          }
                        />
                      </label>
                      {secret("cdn_key", "A 类 URL 鉴权密钥")}
                    </div>
                    <p>
                      {tr(
                        "请先在 CDN 控制台启用私有 OSS 回源、A 类鉴权和 Range 回源。HLS 播放需要 CDN 允许本站跨域 GET、HEAD 和 Range。CDN 链接有效期由控制台设置。",
                      )}
                    </p>
                  </>
                ) : (
                  <p>{tr("关闭时使用 OSS 临时签名链接。")}</p>
                )}
              </section>
            </>
          )}
        </fieldset>
        <footer>
          {error && <p role="alert">{error}</p>}
          {checked && (
            <p className="storeCheck" role="status">
              {tr(checked)}
            </p>
          )}
          <div className="row">
            {cloud && (
              <button type="submit" value="probe" disabled={busy}>
                {tr("测试 OSS 读写")}
              </button>
            )}
            <button type="button" disabled={busy} onClick={close}>
              {tr("取消")}
            </button>
            <button
              className="primary"
              disabled={busy}
              type="submit"
              value="save"
            >
              {busy ? tr("处理中…") : tr("保存配置")}
            </button>
          </div>
        </footer>
      </form>
    </Modal>
  );
}

export function Storage({ close }: { close: () => void }) {
  const { data, error } = useQuery({
    queryKey: ["storage"],
    queryFn: () => read<Config>("/storage"),
    gcTime: 0,
    retry: false,
  });
  if (!data)
    return (
      <Modal title={tr("存储与加速")} close={close}>
        <p className="storePanel">{error?.message || tr("正在读取配置…")}</p>
      </Modal>
    );
  return <StorageForm close={close} initial={data} />;
}
