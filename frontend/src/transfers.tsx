import { tr } from "./i18n";
import { md5 } from "@noble/hashes/legacy.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import { useSyncExternalStore } from "react";
import { createPortal } from "react-dom";

export const chunk = 4 * 1024 ** 2;
const endpoint = "/api/v1/storage/transfers";
type Entry = { file: File; slot: string | null };
type Part = {
  number: number;
  url: string | null;
  headers: Record<string, string>;
};
type Plan = { id: string; missing: Part[] };
type State = {
  name: string;
  stage: string;
  done: number;
  total: number;
  paused: boolean;
  detail: string;
};
let progress: State | null = null;
const listeners = new Set<() => void>();
function subscribe(fn: () => void) {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}
function update(next: Partial<State> | null) {
  progress = next ? { ...progress!, ...next } : null;
  listeners.forEach((f) => f());
}
let controller = new AbortController();
async function ready() {
  while (progress?.paused && !controller.signal.aborted)
    await new Promise((r) => setTimeout(r, 180));
  if (controller.signal.aborted)
    throw Error(tr("上传已停止，24 小时内重新选择相同文件可继续。"));
}
export function TransferProgress() {
  const s = useSyncExternalStore(subscribe, () => progress);
  if (!s) return null;
  const percent = Math.floor((100 * s.done) / s.total);
  return createPortal(
    <section className="partProgress" aria-label={tr("分片上传")}>
      <div className="row">
        <b>
          {s.paused ? tr("已暂停") : tr(s.stage)} · {percent}%
        </b>
        <nav>
          <button type="button" onClick={() => update({ paused: !s.paused })}>
            {s.paused ? tr("继续上传") : tr("暂停上传")}
          </button>
          <button
            type="button"
            onClick={() => {
              controller.abort();
              update({ paused: false });
            }}
          >
            {tr("停止")}
          </button>
        </nav>
      </div>
      <div className="partName">{s.name}</div>
      <progress max={s.total} value={s.done} />
      <small>
        {tr(s.detail)} {tr("· 24 小时内重选同一文件可续传")}
      </small>
    </section>,
    document.querySelector("dialog[open]") ?? document.body,
  );
}

async function post(path: string, body?: object) {
  const response = await fetch(endpoint + path, {
    method: "POST",
    signal: controller.signal,
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok)
    throw Error(
      typeof data.detail === "string"
        ? tr(data.detail)
        : tr("无法申请分片，请检查类型、大小和权限。"),
    );
  return data;
}
async function send(id: string, p: Part, blob: Blob) {
  const form = new FormData();
  form.append("file", blob, "part");
  const res = await (
    p.url
      ? fetch(p.url, {
          method: "PUT",
          signal: controller.signal,
          body: blob,
          headers: p.headers,
          credentials: "omit",
          referrerPolicy: "no-referrer",
          redirect: "error",
        })
      : fetch(endpoint + "/" + id + "/parts/" + p.number, {
          method: "POST",
          signal: controller.signal,
          body: form,
        })
  ).catch(() => null);
  if (res?.status === 507) throw Error(tr("服务器临时空间不足，请联系管理员"));
  return res?.ok;
}
async function upload(scope: object, { file, slot }: Entry, position: string) {
  const limit = slot === "video" ? 1024 : slot === "audio" ? 64 : 32;
  if (!file.size || file.size > limit * 1024 ** 2)
    throw Error(
      file.name + " " + tr("请选择非空文件，最大") + " " + limit + " MB。",
    );
  const slice = (i: number) => file.slice(i * chunk, (i + 1) * chunk);
  const hashes: string[] = [];
  const total = Math.ceil(file.size / chunk);
  update({
    stage: "校验文件",
    name: position + file.name,
    done: 0,
    total: file.size,
    paused: false,
    detail: "每片 4 MB",
  });
  for (let i = 0; i < total; i++) {
    await ready();
    hashes.push(bytesToHex(md5(new Uint8Array(await slice(i).arrayBuffer()))));
    update({ done: Math.min((i + 1) * chunk, file.size) });
  }
  const spec = {
    ...scope,
    file: { slot, name: file.name, size: file.size },
    md5: hashes,
  };
  let retries = 0;
  // Reconcile server-side parts and refresh short-lived OSS grants after interruptions.
  for (;;) {
    await ready();
    const plan: Plan = await post("", spec);
    let done = total - plan.missing.length;
    let bytes =
      file.size -
      plan.missing.reduce((sum, p) => sum + slice(p.number - 1).size, 0);
    update({
      stage: "分片上传",
      done: bytes,
      detail: done + " / " + total + " " + tr("片"),
    });
    for (const p of plan.missing) {
      await ready();
      if (!(await send(plan.id, p, slice(p.number - 1)))) break;
      retries = 0;
      done++;
      bytes += slice(p.number - 1).size;
      update({ done: bytes, detail: done + " / " + total + " " + tr("片") });
    }
    await ready();
    if (done === total) {
      update({ stage: "合并分片" });
      return (await post("/" + plan.id + "/complete")).ticket as string;
    }
    if (++retries > 2)
      throw Error(
        tr("分片上传失败，请检查网络和 OSS 跨域设置后重新提交，可从断点继续。"),
      );
    update({ stage: "正在重试" });
    await new Promise((r) => setTimeout(r, retries * 700));
  }
}
export async function stageParts(
  scope: object,
  files: Entry[],
  body: FormData,
) {
  if (progress) throw Error(tr("请等待当前上传结束。"));
  controller = new AbortController();
  const result = new FormData();
  for (const [field, value] of body)
    if (typeof value === "string") result.append(field, value);
  const tickets: string[] = [];
  try {
    for (const [i, entry] of files.entries()) {
      const position =
        files.length > 1 ? i + 1 + " / " + files.length + "　" : "";
      tickets.push(await upload(scope, entry, position));
      await ready();
    }
    result.append("staged", JSON.stringify(tickets));
    return result;
  } catch (e) {
    if (controller.signal.aborted)
      throw Error(tr("上传已停止，24 小时内重新选择相同文件可继续。"));
    if (e instanceof TypeError)
      throw Error(tr("连接中断，请恢复网络后重新提交，可从断点继续。"));
    throw e;
  } finally {
    update(null);
  }
}
