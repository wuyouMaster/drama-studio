import { tr } from "./i18n";
import { useProxyClock } from "./Ink";
import {
  useEffect,
  useRef,
  useState,
  useCallback,
  type RefObject,
} from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type Playback, type Version, assetUrl, read, write } from "./api";
import { useSave } from "./ui";

export const pending = (v?: Playback) =>
  v?.processing === "排队中" || v?.processing === "转码中";

export function VideoPlayer({
  item,
  player,
  onFailure,
  onOffset,
  linked = false,
  framed = false,
  transport = false,
  muted = linked,
  precise = linked,
}: {
  item: Version;
  linked?: boolean;
  framed?: boolean;
  transport?: boolean;
  muted?: boolean;
  precise?: boolean;
  player?: RefObject<HTMLVideoElement | null>;
  onFailure?: (value: boolean) => void;
  onOffset?: (seconds: number) => void;
}) {
  const internal = useRef<HTMLVideoElement>(null);
  const video = player ?? internal;
  const cache = useQueryClient();
  const path = "/versions/" + item.id;
  const { data, refetch } = useQuery({
    queryKey: ["playback", item.id],
    queryFn: () => read<Playback>(path + "/playback"),
    placeholderData: item,
    refetchInterval: (q) => (pending(q.state.data) ? 2000 : false),
  });
  const { busy, run, error } = useSave();
  const info = data ?? item;
  const levels = info.renditions ?? [];
  const hasHls = levels.some((x) => x.bandwidth);
  const [autoLabel, showLevel] = useState("");
  const [source, setSource] = useState(() =>
    precise
      ? item.asset
      : hasHls
        ? "auto"
        : ((levels.find((x) => x.label === "720p") ?? levels.at(-1))?.asset ??
          item.asset),
  );
  const offset = useProxyClock(video, !!onOffset && source !== item.asset);
  useEffect(() => onOffset?.(offset), [offset, onOffset]);
  const restore = useRef<{
    time: number;
    rate: number;
    playing: boolean;
  } | null>(null);
  const [failed, fail] = useState(false);
  const [fallback, warn] = useState(false);
  const select = useCallback(
    (asset: string, automatic = false) => {
      const el = video.current;
      if (el && !restore.current)
        restore.current = {
          time: el.currentTime,
          rate: el.playbackRate,
          playing: !el.paused,
        };
      fail(false);
      onFailure?.(false);
      warn(automatic);
      showLevel("");
      setSource(asset);
    },
    [video, onFailure],
  );
  // Some fragmented HLS encodes have a nonzero presentation offset (B frames).
  // Paired comparisons and scene notes use the source time base instead.
  useEffect(() => {
    if (precise && source !== item.asset) {
      select(item.asset);
      // Preserve the displayed frame when entering comparison or annotation.
      if (restore.current)
        restore.current.time = Math.max(0, restore.current.time - offset);
    }
  }, [precise, source, item.asset, select, offset]);
  useEffect(() => {
    const el = video.current;
    if (!el) return;
    let disposed = false;
    let detach = () => {};
    function fallbackToOriginal() {
      if (disposed) return;
      if (source !== item.asset) select(item.asset, true);
      else {
        fail(true);
        onFailure?.(true);
      }
    }
    el.addEventListener("error", fallbackToOriginal);
    if (source !== "auto") {
      el.src = assetUrl(source);
    } else {
      const url = "/api/v1" + path + "/hls/master.m3u8";
      const native = el.canPlayType("application/vnd.apple.mpegurl");
      if (!window.MediaSource && native) {
        el.src = url;
      } else {
        import("hls.js/light")
          .then(({ default: Hls }) => {
            if (disposed) return;
            if (!Hls.isSupported()) {
              if (native) el.src = url;
              else fallbackToOriginal();
              return;
            }
            const hls = new Hls({
              capLevelToPlayerSize: true,
              maxBufferLength: 20,
              startLevel: -1,
            });
            detach = () => hls.destroy();
            hls.on(Hls.Events.ERROR, (_, event) => {
              if (event.fatal) fallbackToOriginal();
            });
            hls.on(Hls.Events.LEVEL_SWITCHED, (_, event) => {
              const level = hls.levels[event.level];
              if (level && !disposed)
                showLevel(Math.min(level.width, level.height) + "p");
            });
            hls.attachMedia(el);
            hls.loadSource(url);
          })
          .catch(fallbackToOriginal);
      }
    }
    return () => {
      disposed = true;
      el.removeEventListener("error", fallbackToOriginal);
      detach();
      el.removeAttribute("src");
      el.load();
    };
  }, [source, item.asset, video, path, select, onFailure]);

  useEffect(() => {
    if (info.processing === "已完成" && item.processing !== "已完成")
      void cache.invalidateQueries({
        queryKey: ["review"],
        refetchType: "active",
      });
  }, [info.processing, item.processing, cache]);
  const picture = (
    <video
      controls={!linked && !transport}
      muted={muted}
      playsInline
      ref={video}
      preload="metadata"
      poster={info.poster ? assetUrl(info.poster) : undefined}
      onLoadedMetadata={(e) => {
        const el = e.currentTarget;
        const s = restore.current;
        if (!s) return;
        restore.current = null;
        el.currentTime = Math.min(s.time, el.duration);
        el.playbackRate = s.rate;
        if (s.playing) void el.play().catch(() => {});
      }}
    />
  );
  return (
    <>
      {framed ? <div className="monitorFrame">{picture}</div> : picture}
      <div className="playbackBar">
        <span>
          {failed
            ? tr(
                precise
                  ? "此浏览器无法解码原片"
                  : "浏览器无法播放，请切换清晰度或下载原片",
              )
            : precise
              ? tr("原片")
              : fallback
                ? tr("播放出错，已切回原片")
                : pending(info)
                  ? tr(info.processing ?? "") + " " + tr("· 可先审原片")
                  : info.processing === "转码失败"
                    ? tr("转码失败 · 原片已保留")
                    : info.processing === "已清理"
                      ? tr("播放文件已清理 · 原片可用")
                      : info.processing === "已取消"
                        ? tr("转码已取消 · 原片可用")
                        : source === "auto"
                          ? tr("HLS 自适应") +
                            (autoLabel ? " · " + autoLabel : "")
                          : levels.length
                            ? levels.length + " " + tr("档清晰度")
                            : tr("原片")}
        </span>
        {info.processing === "转码失败" && info.can_retry && (
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              run(async () => {
                await write(path + "/retry", {}, "POST");
                await refetch();
              })
            }
          >
            {tr("重新转码")}
          </button>
        )}
        {levels.length > 0 && !precise && (
          <select
            aria-label={tr("播放清晰度")}
            value={source}
            onChange={(e) => select(e.target.value)}
          >
            {hasHls && <option value="auto">{tr("自动")}</option>}
            <option value={item.asset}>{tr("原片")}</option>
            {[...levels].reverse().map((x) => (
              <option key={x.asset} value={x.asset}>
                {x.label}
              </option>
            ))}
          </select>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
    </>
  );
}
