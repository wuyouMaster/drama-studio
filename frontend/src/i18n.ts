import english from "./en.json";

const key = "drama-studio.locale";
type Locale = "zh-CN" | "en";
function preference(): Locale {
  try {
    return localStorage.getItem(key) === "en" ? "en" : "zh-CN";
  } catch {
    return "zh-CN";
  }
}

let current = preference();
export const locale = () => current;
export const isEnglish = () => current === "en";

// Translate display labels only. API values, field names and user content stay intact.
const labels: Readonly<Record<string, string>> = english;
export function tr(label: string) {
  return isEnglish() && Object.hasOwn(labels, label) ? labels[label] : label;
}

// Keep the original script keys in forms and saved production snapshots.
export function shotFieldLabel(field: string) {
  return field === "核对" ? tr("拍摄注意事项") : tr(field);
}

const units = {
  集: "episode",
  场: "scene",
  镜: "shot",
  张: "image",
  项资产: "asset",
  张参考图: "reference",
  项: "task",
  位成员: "member",
  份: "file",
};
export function quantity(n: number, unit: keyof typeof units) {
  const name = isEnglish() ? units[unit] + (n === 1 ? "" : "s") : unit;
  return n + " " + name;
}
export function episodeLabel(number: number | string) {
  return isEnglish() ? `Ep. ${number}` : `第 ${number} 集`;
}

export function subtitle(text: string) {
  return isEnglish() ? text.replace(/^第(\d+)集 · /, "Ep. $1 · ") : text;
}

function applyLocale() {
  document.documentElement.lang = current;
  const brand = tr("织光");
  const description = document.querySelector<HTMLMetaElement>(
    'meta[name="description"]',
  );
  if (description)
    description.content = brand + " · " + tr("AI 原生影像创作与协作平台");
  if (!location.hash && !new URLSearchParams(location.search).has("board"))
    document.title = brand + " · " + tr("项目空间");
}
applyLocale();

const listeners = new Set<() => void>();
export function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
function change(next: Locale) {
  if (current === next) return;
  current = next;
  applyLocale();
  listeners.forEach((listener) => listener());
}
export function toggleLanguage() {
  change(isEnglish() ? "zh-CN" : "en");
  try {
    localStorage.setItem(key, current);
  } catch {
    // The switch still works if the browser blocks storage.
  }
}
window.addEventListener("storage", (event) => {
  if (event.key === key) change(preference());
});

// These are server-generated descriptions. Keep names, shot codes and comments verbatim.
export function notification(body: string, url: string) {
  if (!isEnglish()) return body;
  const view = new URLSearchParams(url.split("?")[1]).get("view");
  if (view === "collaboration" || body.startsWith("外包交片 · "))
    return body.replace(
      /^(客户意见|外包交片) · /,
      (_, label) => tr(label) + " · ",
    );
  if (view === "tasks" || view === "reviews")
    body = body.replace(/^外包 · /, "Vendor — ");
  if (view === "inputs" || view === "releases")
    return body.split(" · ").map(tr).join(" · ");
  if (view === "tasks") {
    return body
      .replace(
        /^(.+?) · ([^·]+) · /,
        (_, user, action) => `${user} · ${tr(action)} · `,
      )
      .replace(/( · [\w-]+ · )视频返工$/, "$1Video rework")
      .replace(
        / · (\S+) × (\d+)$/,
        (_, stage, n) => " · " + tr(stage) + " × " + n,
      );
  }
  if (view === "reviews") {
    const submission = body.match(
      /^(.+) 提交 ([\w-]+ · V\d+) (待审核|待复审)$/,
    );
    if (submission)
      return `${submission[1]} submitted ${submission[2]} · ${tr(submission[3])}`;
    return body.replace(
      /^(.+? · [\w-]+ V\d+ · )(\S+) /,
      (_, prefix, action) => prefix + tr(action) + " ",
    );
  }
  return tr(body).replace(
    /^你的项目角色已设为「(.+)」$/,
    (_, role) => "Your project role is now " + tr(role),
  );
}
