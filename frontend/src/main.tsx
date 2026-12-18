import { tr, subscribe, locale } from "./i18n";
import { TransferProgress } from "./transfers";
import { Gate, Team, useAccess } from "./Identity";

import { Library } from "./Catalog";
import { Home } from "./Home";
import { lazy, Suspense, useState, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import { loadBoard } from "./api";
import { Review, EmptyEpisode } from "./Review";
import "./styles.css";
import "./studio.css";
import "./production.css";
import "./team.css";
import "./upload.css";
import "./playback.css";
import "./navigation.css";
import "./desk.css";

const Tasks = lazy(() => import("./Tasks").then((m) => ({ default: m.Tasks })));
const Materials = lazy(() =>
  import("./Materials").then((m) => ({ default: m.Materials })),
);
const Overview = lazy(() =>
  import("./Overview").then((m) => ({ default: m.Overview })),
);
const MediaCenter = lazy(() =>
  import("./MediaCenter").then((m) => ({ default: m.MediaCenter })),
);
const Generation = lazy(() =>
  import("./Generation").then((m) => ({ default: m.Generation })),
);
const Guest = lazy(() => import("./Guest").then((m) => ({ default: m.Guest })));
const Collaboration = lazy(() =>
  import("./Collaboration").then((m) => ({ default: m.Collaboration })),
);
const Screening = lazy(() =>
  import("./Screening").then((m) => ({ default: m.Screening })),
);
const Releases = lazy(() =>
  import("./Releases").then((m) => ({ default: m.Releases })),
);
const Schedule = lazy(() =>
  import("./Schedule").then((m) => ({ default: m.Schedule })),
);
const Inputs = lazy(() =>
  import("./Inputs").then((m) => ({ default: m.Inputs })),
);
const Desk = lazy(() => import("./Desk").then((m) => ({ default: m.Desk })));
const client = new QueryClient();
// Manual hash navigation must also work for bookmarks from the standalone viewer.
window.addEventListener("hashchange", () => location.reload());
function Viewer({ id }: { id: string | null }) {
  const { data, error, refetch } = useQuery({
    queryKey: ["board", id],
    queryFn: () => loadBoard(id),
    retry: 1,
    staleTime: Infinity,
  });
  if (error)
    return (
      <main className="status" role="alert">
        <p>{error.message}</p>
        <button onClick={() => refetch()}>{tr("重新加载")}</button>
      </main>
    );
  if (!data) return <main className="status">{tr("正在载入分镜…")}</main>;
  return data.rows.length ? (
    <Review board={data} />
  ) : (
    <EmptyEpisode board={data} />
  );
}
function Workspace() {
  // Never reuse a different account's cached project data.
  const [cache] = useState(() => new QueryClient());
  return (
    <QueryClientProvider client={cache}>
      <App />
      <TransferProgress />
    </QueryClientProvider>
  );
}
function App() {
  const params = new URLSearchParams(location.search);
  const project = params.get("project");
  const { role } = useAccess(project || "");
  if (project && !role)
    return (
      <main className="status">
        {tr("无权访问此项目。")} <a href="/">{tr("返回项目空间")}</a>
      </main>
    );
  if (params.get("view") === "team") return <Team initial={project} />;
  if (params.get("view") === "desk") return <Desk project={project || ""} />;
  if (project && params.get("view") === "generation")
    return <Generation project={project} />;
  if (project && params.get("view") === "collaboration")
    return <Collaboration project={project} />;
  if (project && params.get("view") === "releases")
    return <Releases project={project} />;
  if (project && params.get("view") === "schedule")
    return <Schedule project={project} />;
  if (project && params.get("view") === "inputs")
    return <Inputs project={project} />;
  if (project && params.get("view") === "overview")
    return <Overview project={project} />;
  if (project && params.get("view") === "materials")
    return <Materials project={project} />;
  if (project && params.get("view") === "media")
    return <MediaCenter project={project} />;
  if (project && params.get("view") === "tasks")
    return <Tasks project={project} />;
  if (project && params.get("view") === "assets")
    return <Library project={project} />;
  if (project && params.get("view") === "reviews")
    return <Screening project={project} />;
  const id = params.get("board");
  return id || location.hash ? <Viewer id={id} /> : <Home />;
}
// Re-render the same tree so changing languages keeps drafts, filters and playback.
function Root() {
  useSyncExternalStore(subscribe, locale);
  const guest = new URLSearchParams(location.search).get("guest");
  if (guest !== null)
    return (
      <QueryClientProvider client={client}>
        <Suspense fallback={<main className="status">{tr("载入中…")}</main>}>
          <Guest id={guest} />
        </Suspense>
      </QueryClientProvider>
    );
  return (
    <QueryClientProvider client={client}>
      <Gate>
        <Suspense fallback={<main className="status">{tr("载入中…")}</main>}>
          <Workspace />
        </Suspense>
      </Gate>
    </QueryClientProvider>
  );
}
createRoot(document.getElementById("root")!).render(<Root />);
