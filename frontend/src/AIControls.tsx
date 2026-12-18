import { useState } from "react";
import { tr, isEnglish } from "./i18n";
import { clientInfo, type AIClient } from "./aiClients";
const say = (zh: string, en: string) => (isEnglish() ? en : zh);
const clients: AIClient[] = ["codex", "claude", "antigravity"];

export function Copy({ text, label }: { text: string; label: string }) {
  const [hint, set] = useState("");
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          set("已复制");
        } catch {
          set("请手动复制");
        }
        setTimeout(() => set(""), 2400);
      }}
    >
      {tr(hint) || label}
    </button>
  );
}

export function ClientPicker({
  client,
  select,
}: {
  client: AIClient;
  select: (v: AIClient) => void;
}) {
  return (
    <div className="aiPicker" role="group" aria-label={say("客户端", "Client")}>
      {clients.map((id) => (
        <button
          key={id}
          type="button"
          aria-pressed={client === id}
          onClick={() => select(id)}
        >
          {clientInfo[id].name}
        </button>
      ))}
    </div>
  );
}
