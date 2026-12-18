export type EpisodeInfo = { id: string; number: number; title: string };
type IndexHeader = {
  title: string;
  archived: boolean;
  episodes: EpisodeInfo[];
};
type ShotKey = { id: string; board: string; code: string };
export type OverviewShot = ShotKey & {
  scene: string;
  sceneTitle: string;
  action: string;
  dialogue: string;
  role: string;
  frames: number;
  start: string | null;
  end: string | null;
  poster: string | null;
  videos: number;
  audios: number;
  versions: number;
  review: string | null;
  adopted: boolean;
  extras: number;
};
export type OverviewData = IndexHeader & { shots: OverviewShot[] };
export type MaterialItem = {
  id: string;
  name: string;
  kind: "image" | "video" | "audio" | "workflow" | "document";
  source: "version" | "reference" | "original" | "supplement";
  board: string | null;
  shot: string | null;
  shots?: string[];
  resource: string | null;
  code: string | null;
  label: string;
  slot: string | null;
  number: number | null;
  active: boolean | null;
  review: string | null;
  preview: string | null;
  url: string;
  size: number | null;
};
export type MaterialsData = IndexHeader & {
  shots: ShotKey[];
  items: MaterialItem[];
};
