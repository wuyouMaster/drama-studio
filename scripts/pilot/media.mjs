// Only launched by media.py. Each tab uses a different account and network profile.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
const require = createRequire(
  new URL("../../frontend/package.json", import.meta.url),
);
const { chromium } = require("playwright");
const hls = require.resolve("hls.js/light");
const { base, probe, cookies, clips, rounds, revision, routes } = JSON.parse(
  readFileSync(0, "utf8"),
);
assert.match(base, /^http:\/\/127\.0\.0\.1:\d+\/api\/v1\/$/);
assert.equal(new Set(cookies).size, 15);

const ms = (n) => Math.round(n * 10) / 10;
function percentile(values) {
  const ordered = values.map(ms).sort((a, b) => a - b);
  return {
    n: ordered.length,
    median: ordered[Math.ceil(ordered.length / 2) - 1],
    p95: ordered[Math.ceil(0.95 * ordered.length) - 1],
    max: ordered.at(-1),
  };
}
function record(data) {
  console.log(JSON.stringify(data));
}

// Use the repository's own browser client (hashing, resume and commit).
// Vite bundles it in memory without starting a second web server.
const { build } = await import(require.resolve("vite"));
const [clientBuild] = await build({
  configFile: false,
  envFile: false,
  define: { "process.env.NODE_ENV": JSON.stringify("production") },
  logLevel: "silent",
  build: {
    write: false,
    lib: {
      entry: require.resolve("./src/api.ts"),
      name: "studio",
      formats: ["iife"],
    },
  },
});
const uploadClient = clientBuild.output.find(
  (entry) => entry.type === "chunk",
).code;
const browser = await chromium.launch({
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
  args: [
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
  ],
});
async function client(value, i) {
  const page = await browser.newPage({
    viewport: { width: 1280, height: 720 },
  });
  await page
    .context()
    .addCookies([{ name: "studio_session", value, url: new URL(base).origin }]);
  const session = await page.context().newCDPSession(page);
  await session.send("Network.enable");
  await session.send("Network.emulateNetworkConditions", {
    offline: false,
    latency: 12,
    downloadThroughput: 25000000 / 8,
    uploadThroughput: 25000000 / 8,
  });
  await page.goto(base + "session");
  await page.setContent(
    i < 10
      ? '<video muted playsinline width="1280" height="720"></video>'
      : '<input type="file"/>',
  );
  await page.addScriptTag(i < 10 ? { path: hls } : { content: uploadClient });
  return page;
}

async function calibrate(id) {
  const start = performance.now();
  const status = await (await fetch("/api/v1/session")).json();
  if (!status.user) throw Error("Not signed in");
  const rtt = performance.now() - start;
  const before = performance.now();
  const data = await fetch("/api/v1/assets/" + id, {
    headers: { Range: "bytes=0-2097151" },
  });
  const bytes = (await data.arrayBuffer()).byteLength;
  if (data.status !== 206 || bytes !== 2097152) throw Error("Probe range");
  return { rtt, mbps: (bytes * 8) / (performance.now() - before) / 1000 };
}

async function watch(version) {
  const video = document.querySelector("video");
  const player = new Hls({ autoStartLoad: false, maxBufferLength: 20 });
  const start = performance.now();
  let first = null;
  try {
    return await new Promise((resolve, reject) => {
      const deadline = setTimeout(
        () => reject(Error("Playback timeout")),
        48000,
      );
      player.on(Hls.Events.ERROR, (_, err) => {
        if (err.fatal) reject(Error(err.details));
      });
      player.on(Hls.Events.LEVEL_SWITCHED, (_, { level }) => {
        if (player.levels[level]?.height !== 720)
          reject(Error("Unexpected HLS level"));
      });
      player.on(Hls.Events.MANIFEST_PARSED, () => {
        const level = player.levels.findIndex((x) => x.height === 720);
        if (level < 0) return reject(Error("Missing 720p"));
        player.startLevel = level;
        player.loadLevel = level;
        player.startLoad();
        video.play().catch(reject);
      });
      video.requestVideoFrameCallback((_, frame) => {
        if (frame.height !== 720 || frame.width !== 1280)
          return reject(Error("Wrong frame size " + frame.height));
        first = performance.now() - start;
      });
      video.onended = () => {
        clearTimeout(deadline);
        if (first === null || video.videoHeight !== 720)
          return reject(Error("720p playback incomplete"));
        const { totalVideoFrames, droppedVideoFrames } =
          video.getVideoPlaybackQuality();
        resolve({
          first,
          start: performance.timeOrigin + start,
          end: performance.timeOrigin + performance.now(),
          totalVideoFrames,
          droppedVideoFrames,
        });
      };
      player.attachMedia(video);
      player.loadSource("/api/v1/versions/" + version + "/hls/master.m3u8");
    });
  } finally {
    player.destroy();
    video.removeAttribute("src");
    video.load();
  }
}

async function submit({ route, revision, index }) {
  const file = document.querySelector("input").files[0];
  const body = new FormData();
  body.append("file", file, index + "-" + file.name);
  // Shot revisions begin at 3 after the initial upload and approval.
  const created = await studio.write(
    "/" +
      route +
      "?revision=" +
      revision +
      "&slot=video&shot_revision=" +
      (index + 2),
    body,
    "POST",
  );
  if (created.number !== index + 1) throw Error("Wrong uploaded version");
  return Math.ceil(file.size / (4 * 1024 ** 2));
}

async function upload(page, args) {
  let start;
  let end;
  let parts = 0;
  const request = (req) => {
    if (req.url().includes("/parts/")) start ??= Date.now();
  };
  const response = (res) => {
    if (res.url().includes("/parts/") && res.ok()) {
      end = Date.now();
      parts++;
    }
  };
  page.on("request", request);
  page.on("response", response);
  try {
    const expected = await page.evaluate(submit, args);
    assert.equal(parts, expected);
    return { start, end };
  } finally {
    page.off("request", request);
    page.off("response", response);
  }
}

try {
  record({
    browser: browser.version(),
    clients: 15,
    down_mbps: 25,
    up_mbps: 25,
    latency_ms: 12,
  });
  let index = 0;
  for (const spec of clips) {
    const startup = { cold: [], warm: [] };
    for (let round = 1; round <= rounds; round++) {
      const clients = await Promise.all(cookies.map(client));
      if (index === 0) {
        const net = await Promise.all(
          clients.map((page) => page.evaluate(calibrate, probe)),
        );
        const min = Math.min(...net.map((n) => n.mbps));
        const request = percentile(net.map((n) => n.rtt));
        record({ session_ms: request, probe_min_mbps: ms(min) });
        assert(min >= 20 && request.max <= 50);
      }
      const uploaders = clients.slice(10);
      await Promise.all(
        uploaders.map((page) => page.locator("input").setInputFiles(spec.path)),
      );
      for (const mode of ["cold", "warm"]) {
        index++;
        // Start the viewers while all five clients have real parts in flight.
        const uploading = Promise.all(
          uploaders.map((page) =>
            page.waitForRequest("**/storage/transfers/*/parts/1"),
          ),
        );
        const [reads, writes] = await Promise.all([
          uploading.then(() =>
            Promise.all(
              clients
                .slice(0, 10)
                .map((page) => page.evaluate(watch, spec.version)),
            ),
          ),
          Promise.all(
            uploaders.map((page, i) =>
              upload(page, { route: routes[i], revision, index }),
            ),
          ),
        ]);
        const overlap =
          Math.min(...[...reads, ...writes].map((x) => x.end)) -
          Math.max(
            ...writes.map((x) => x.start),
            ...reads.map((x) => x.start + x.first),
          );
        const times = reads.map((r) => r.first);
        startup[mode].push(...times);
        record({
          seconds: spec.seconds,
          round,
          mode,
          first_frame_ms: times.map(ms),
          overlap_ms: ms(overlap),
          dropped: reads.reduce((n, r) => n + r.droppedVideoFrames, 0),
          frames: reads.reduce((n, r) => n + r.totalVideoFrames, 0),
        });
        assert(overlap > 0);
      }
      await Promise.all(clients.map((page) => page.close()));
    }
    for (const [mode, values] of Object.entries(startup)) {
      const latency = percentile(values);
      record({ seconds: spec.seconds, mode, first_frame_ms: latency });
      assert(latency.p95 <= 3000);
    }
  }

  // Separate fault injection after all timed requests. A full staging disk
  // must not trigger retries or advice to adjust networking or CORS.
  const page = await client(cookies[10], 10);
  await page.locator("input").setInputFiles(clips[0].path);
  let attempts = 0;
  await page.route("**/storage/transfers/*/parts/*", (route) => {
    attempts++;
    return route.fulfill({
      status: 507,
      json: { detail: "服务器临时空间不足，请联系管理员" },
    });
  });
  for (const [locale, error] of [
    ["zh-CN", /服务器临时空间不足/],
    ["en", /Temporary storage is full/],
  ]) {
    await page.evaluate((locale) => {
      const key = "drama-studio.locale";
      localStorage.setItem(key, locale);
      window.dispatchEvent(new StorageEvent("storage", { key }));
    }, locale);
    const previous = attempts;
    await assert.rejects(
      page.evaluate(submit, { route: routes[0], revision, index: index + 1 }),
      error,
    );
    assert.equal(attempts - previous, 1);
  }
  record({ injected_507: ["zh-CN", "en"], retries: 0 });
} finally {
  await browser.close();
}
