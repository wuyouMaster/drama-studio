import type { Shot } from "./api";

export const filters = {
  all: "全部镜头",
  pair: "有双帧",
  test: "可试拍",
  new: "新生成",
  wait: "待补图",
  fix: "只看走位",
};
export const draftFilters = {
  ...filters,
  pending: "回片待审",
  rework: "需返工",
  unverified: "道具待核",
  video: "已选视频",
  audio: "已选音频",
  multiple: "多版本",
  unpicked: "有未选素材",
};
export type Filter = keyof typeof draftFilters;
// Reused footage displays both frames but is not a separate pair in production counts.
export const hasPair = (x: Shot) =>
  !!(x.frames?.S && x.frames?.E) && (!!x.versions || x.首尾图 !== "复用原镜");
const match: Record<Filter, (x: Shot) => boolean> = {
  all: () => true,
  pending: (x) =>
    !!x.versions?.some((v) => ["待审核", "待复审"].includes(v.review || "")),
  rework: (x) =>
    !!x.versions?.some((v) => ["待返工", "返工中"].includes(v.review || "")),
  unverified: (x) => !!x.resources?.some((r) => r.basis?.endsWith("待核")),
  pair: hasPair,
  test: (x) => !!x.工作流,
  new: (x) => x.首尾图 === "新生成",
  wait: (x) => ["待出图", "走位参考", "待补齐"].includes(x.首尾图),
  fix: (x) => x.首尾图 === "走位参考",
  video: (x) => !!x.versions?.some((v) => v.active && v.slot === "video"),
  audio: (x) => !!x.versions?.some((v) => v.active && v.slot === "audio"),
  multiple: (x) =>
    new Set(x.versions?.map((v) => v.slot)).size < (x.versions?.length ?? 0),
  unpicked: (x) => !!x.versions?.some((v) => !v.active),
};
export function selectShots(rows: Shot[], filter: Filter, search: string) {
  const q = search.trim().toLowerCase();
  return rows.filter(
    (x) =>
      match[filter](x) &&
      (!q ||
        [
          x.镜号,
          x.场名,
          x.角色,
          x.台词,
          x.首帧,
          x.动作,
          x.尾帧,
          ...(x.resources?.flatMap((r) => [r.code, r.name]) ?? []),
          ...(x.versions?.flatMap((v) => [v.name, v.note]) ?? []),
        ]
          .join(" ")
          .toLowerCase()
          .includes(q)),
  );
}
