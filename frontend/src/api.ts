import { tr } from "./i18n";
import { chunk, stageParts } from "./transfers";
export interface Scene {
  k: string;
  title: string;
  aim: string;
  axis: string;
  state: string;
  first: string;
  last: string;
  secs: number;
  ids: string[];
  count: number;
}
export interface Shot {
  shot_revision?: number;
  resources?: Reference[];
  draft?: string;
  draftCode?: string;
  versions?: Version[];
  id: string;
  镜号: string;
  章: number;
  章名: string;
  场: string;
  场名: string;
  全片入: string;
  全片出: string;
  净秒: number;
  净帧: number;
  景别与机位: string;
  运镜: string;
  首帧: string;
  动作: string;
  尾帧: string;
  角色: string;
  台词: string;
  录音方式: string;
  对白区间: string;
  声画偏移: string;
  声音切点: string;
  接法: string;
  参考编号: string;
  首尾图: string;
  核对: string;
  首图提示: string;
  尾图提示: string;
  H3提示: string;
  候选生成帧: number;
  随机种子: number;
  工作流: string | null;
  source: string;
  frames: Partial<
    Record<"S" | "E", { thumbnail: string; original: string }>
  > | null;
}
export interface Board {
  revision?: number;
  project?: string;
  sourceProject?: string;
  archived?: boolean;
  allScenes?: Scene[];
  removed?: { id: string; code: string; action: string }[];
  id: string;
  title: string;
  subtitle: string;
  pageTitle: string;
  fps: number;
  defaultShot: string;
  scenes: Scene[];
  rows: Shot[];
  documents: { label: string; asset: string }[];
  summary: { total: string; pics: number; trial: number };
}
export const assetUrl = (id: string) =>
  "/api/v1/assets/" + encodeURIComponent(id);
export async function loadBoard(id: string | null): Promise<Board> {
  if (!id) {
    const index = await fetch("/api/v1/boards");
    if (!index.ok) throw new Error(tr("审片服务不可用"));
    id = (await index.json())[0]?.id;
    if (!id) throw new Error(tr("还没有导入分镜数据。"));
  }
  const response = await fetch("/api/v1/boards/" + encodeURIComponent(id));
  if (!response.ok)
    throw new Error(
      response.status === 404
        ? tr("未找到该审片版本。")
        : tr("读取审片数据失败。"),
    );
  return response.json();
}

export type Slot = "S" | "E" | "video" | "audio";
export type Playback = {
  processing?: string | null;
  poster?: string | null;
  renditions?: {
    label: string;
    bandwidth?: number;
    asset: string;
    width: number;
    height: number;
  }[];
  can_retry?: boolean;
};
export interface Version extends Playback {
  id: string;
  review: string | null;
  replaces: string | null;
  slot: Slot;
  name: string;
  note: string;
  active: boolean;
  number: number;
  asset: string;
  preview: string;
  created: string;
}
export interface Episode {
  id: string;
  number: number;
  title: string;
  synopsis: string;
  archived: boolean;
  revision: number;
  shots: number;
  pairs: number;
  scenes: number;
  videos: number;
  frames: number;
  status: string;
  cover: string | null;
  banner: string | null;
  demo_guide?: boolean;
}
export interface Project {
  is_demo: boolean;
  tasks: number;
  finished: number;
  resources: number;
  reviews: Record<string, number>;
  id: string;
  title: string;
  description: string;
  archived: boolean;
  revision: number;
  original?: string | null;
  episodes: Episode[];
}
export const boardUrl = (id: string) => "/?board=" + encodeURIComponent(id);
export const homeUrl = (id: string) => "/?project=" + encodeURIComponent(id);

export async function projects(): Promise<Project[]> {
  const res = await fetch("/api/v1/projects");
  if (!res.ok) throw Error(tr("无法载入项目，请检查后端服务。"));
  return res.json();
}
export async function write<
  T = {
    id: string;
    code?: string;
    shot_revision?: number;
    event_id?: number;
    version?: string;
    episode?: string;
    revision?: number;
  },
>(path: string, body?: object, method = "PUT"): Promise<T> {
  const form = body instanceof FormData ? await directUpload(path, body) : null;
  const res = await fetch("/api/v1" + path, {
    method,
    headers: form ? {} : { "Content-Type": "application/json" },
    body: form ?? JSON.stringify(body),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    const message = Array.isArray(data.detail)
      ? tr("请检查填写内容、字段长度和数值范围。")
      : tr(data.detail || "保存失败，请检查服务后重试。");
    throw Object.assign(Error(message), { status: res.status });
  }
  return res.json();
}

export type Kind = "人物" | "场景" | "道具";
export interface Reference {
  id: string;
  code: string;
  kind: Kind;
  name: string;
  archived: boolean;
  cover: string | null;
  basis?: string;
}
export interface Resource extends Reference {
  description: string;
  continuity: string;
  revision: number;
  photos: { id: string; name: string }[];
  uses: {
    board: string;
    number: number;
    scene: string;
    code: string;
    basis: string;
  }[];
}
export type Catalog = { title: string; archived: boolean; items: Resource[] };
export const libraryUrl = (project: string, item?: string) =>
  homeUrl(project) + "&view=assets" + (item ? "&item=" + item : "");
export const reviewUrl = (project: string, shot?: string, version?: string) =>
  homeUrl(project) +
  "&view=reviews" +
  (shot ? "&shot=" + shot : "") +
  (version ? "&version=" + version : "");
export async function read<T>(path: string): Promise<T> {
  const res = await fetch("/api/v1" + path);
  if (!res.ok) throw Error(tr("加载失败，请检查项目和服务。"));
  return res.json();
}

type Grant = { url: string; fields: Record<string, string>; ticket: string };
async function directUpload(path: string, body: FormData) {
  // Project attachments can mix documents, images and audio in one atomic batch.
  // The staging protocol below is reserved for slot-based media and references.
  if (/^\/projects\/[^/]+\/materials$/.test(path)) return body;
  const match = path.match(/^\/(projects|episodes)\/([^/?]+)\//);
  if (!match) return body;
  const slot = new URL(path, location.origin).searchParams.get("slot");
  const files = [...body.entries()].flatMap(([field, file]) =>
    file instanceof File && file.name ? [{ field, file }] : [],
  );
  if (!files.length) return body;
  if (files.some(({ file }) => file.size > chunk)) {
    return stageParts(
      {
        [match[1] === "episodes" ? "episode" : "project"]: decodeURIComponent(
          match[2],
        ),
      },
      files.map(({ field, file }) => ({
        file,
        slot: field === "file" ? slot : field,
      })),
      body,
    );
  }
  const res = await fetch("/api/v1/storage/uploads", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      [match[1] === "episodes" ? "episode" : "project"]: decodeURIComponent(
        match[2],
      ),
      files: files.map(({ field, file }) => ({
        slot: field === "file" ? slot : field,
        name: file.name,
        size: file.size,
      })),
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok)
    throw Error(
      typeof data.detail === "string"
        ? tr(data.detail)
        : tr("无法申请上传，请检查文件名、大小和权限"),
    );
  const grants: Grant[] = data.uploads;
  if (!grants.length) return body;
  const result = new FormData();
  for (const [field, value] of body)
    if (typeof value === "string") result.append(field, value);
  for (let start = 0; start < grants.length; start += 3) {
    await Promise.all(
      grants.slice(start, start + 3).map(async (grant, i) => {
        const { file } = files[start + i];
        const post = new FormData();
        for (const [name, value] of Object.entries(grant.fields))
          post.append(name, value);
        post.append("file", file);
        const sent = await fetch(grant.url, {
          method: "POST",
          body: post,
          credentials: "omit",
          referrerPolicy: "no-referrer",
          redirect: "error",
        }).catch(() => null);
        if (!sent?.ok)
          throw Error(
            file.name +
              " " +
              tr("直传失败，请检查 OSS 跨域设置、上传授权和网络。"),
          );
      }),
    );
  }
  result.append("staged", JSON.stringify(grants.map((g) => g.ticket)));
  return result;
}

export function revisionQuery(revision: number | undefined, shot?: Shot) {
  return (
    "?revision=" +
    revision +
    (shot?.shot_revision ? "&shot_revision=" + shot.shot_revision : "")
  );
}

export function requestId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  // randomUUID is unavailable over plain HTTP on local networks.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  return Array.from(
    bytes,
    (b, i) =>
      ([4, 6, 8, 10].includes(i) ? "-" : "") + b.toString(16).padStart(2, "0"),
  ).join("");
}
