import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { read, write } from "./api";
import { locale, tr } from "./i18n";
import { Actions, Modal, useSave } from "./ui";

export const units = ["CNY", "USD", "POINTS"] as const;
export type Unit = (typeof units)[number];
export const unitLabel = (unit: Unit) =>
  unit === "POINTS" ? tr("点数") : unit;
export function amount(unit: Unit, n: number | null) {
  if (n === null) return "—";
  const value =
    unit === "POINTS"
      ? n.toLocaleString(locale())
      : (n / 100).toLocaleString(locale(), {
          minimumFractionDigits: 2,
          maximumFractionDigits: 2,
        });
  return unitLabel(unit) + " " + value;
}
export const when = (iso: string) =>
  new Date(iso).toLocaleString(locale(), {
    dateStyle: "medium",
    timeStyle: "short",
  });
type Account = {
  unit: Unit;
  limit: number;
  spent: number;
  reserved: number;
  available: number;
  revision: number;
};
type Entry = {
  id: number;
  job_id: string;
  unit: Unit;
  quoted: number;
  actual: number | null;
  reported: number | null;
  status: string;
  external_id: string;
  approved_by: string;
  reviewed_by: string | null;
  reason: string;
  updated: string;
};
type Ledger = { accounts: Account[]; entries: Entry[]; total: number };
function useLedger(path: string, query = "") {
  return useQuery({
    queryKey: ["generationLedger", path, query],
    queryFn: () => read<Ledger>(path + "/ledger" + query),
    refetchInterval: 10000,
    retry: false,
  });
}

export function Balance({
  path,
  unit,
  total,
}: {
  path: string;
  unit: Unit;
  total: number;
}) {
  const { data, error } = useLedger(path, "?limit=1");
  const account = data?.accounts.find((a) => a.unit === unit);
  if (error) return <p role="alert">{error.message}</p>;
  return (
    account && (
      <>
        <div className="row">
          <span>{tr("可用预算")}</span>
          <b>{amount(unit, account.available)}</b>
        </div>
        {total > 0 && account.available < total && (
          <p className="genWarn">
            {tr("可用预算不足，请先调整对应单位的上限。")}
          </p>
        )}
      </>
    )
  );
}

// Monetary API values are integer cents. Keep them as decimal strings in the form.
export function CostInput({
  unit,
  label,
  initial,
}: {
  unit: Unit;
  label: string;
  initial?: number | null;
}) {
  const points = unit === "POINTS";
  return (
    <label>
      {label} · {unitLabel(unit)}
      <input
        required
        name="cost"
        type="number"
        min="0"
        step={points ? 1 : 0.01}
        max={points ? 1e12 : 1e10}
        defaultValue={
          initial == null ? "" : points ? initial : (initial / 100).toFixed(2)
        }
      />
    </label>
  );
}
export const cost = (form: FormData, unit: Unit) =>
  Math.round(Number(form.get("cost")) * (unit === "POINTS" ? 1 : 100));

function Budget({
  path,
  account,
  refresh,
  close,
}: {
  path: string;
  account: Account;
  refresh: () => Promise<unknown>;
  close: () => void;
}) {
  const { busy, error, run } = useSave();
  return (
    <Modal title={tr("调整预算")} busy={busy} close={close}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          void run(async () => {
            await write(path + "/budgets/" + account.unit, {
              limit: cost(form, account.unit),
              revision: account.revision,
              reason: form.get("reason"),
            });
            await refresh();
            close();
          });
        }}
      >
        <div className="formGrid">
          <div className="full">{tr("不同单位分别核算，不能跨账户调剂。")}</div>
          <CostInput
            label={tr("预算上限")}
            unit={account.unit}
            initial={account.limit}
          />
          <label>
            {tr("已结算与预留")}
            <b>{amount(account.unit, account.spent + account.reserved)}</b>
          </label>
          <label className="full">
            {tr("调整原因")}
            <input name="reason" maxLength={200} />
          </label>
        </div>
        <Actions
          busy={busy}
          error={error}
          close={close}
          label={tr("保存预算")}
        />
      </form>
    </Modal>
  );
}

const size = 30;
export function Accounts({
  path,
  archived,
  items,
  open,
}: {
  path: string;
  archived: boolean;
  items: Map<string, string>;
  open: (id: string) => void;
}) {
  const [unit, setUnit] = useState("");
  const [status, setStatus] = useState("");
  const [offset, move] = useState(0);
  const [edit, setEdit] = useState<Account>();
  const query = new URLSearchParams({
    offset: String(offset),
    limit: String(size),
  });
  if (unit) query.set("unit", unit);
  if (status) query.set("status", status);
  const { data, error, refetch } = useLedger(path, "?" + query);
  return (
    <div className="genStack">
      {error && <p role="alert">{error.message}</p>}
      <div className="genAccounts">
        {data?.accounts.map((a) => (
          <section key={a.unit} className="genPanel genStack">
            <div className="row">
              <b>
                {unitLabel(a.unit)} · {tr("可用预算")}
              </b>
              {!archived && (
                <button className="plain" onClick={() => setEdit(a)}>
                  {tr("调整预算")}
                </button>
              )}
            </div>
            <strong className={a.available < 0 ? "genWarn" : ""}>
              {amount(a.unit, a.available)}
            </strong>
            <div className="genTrack">
              <i
                style={{
                  width:
                    (100 * a.spent) /
                      Math.max(a.limit, a.reserved + a.spent, 1) +
                    "%",
                }}
              />
              <i
                style={{
                  width:
                    (100 * a.reserved) /
                      Math.max(a.limit, a.reserved + a.spent, 1) +
                    "%",
                }}
              />
            </div>
            <div className="row">
              {[
                ["已结算", a.spent],
                ["已预留", a.reserved],
                ["预算上限", a.limit],
              ].map(([title, value]) => (
                <div key={title}>
                  <small>{tr(String(title))}</small>
                  <p>{amount(a.unit, Number(value))}</p>
                </div>
              ))}
            </div>
          </section>
        ))}
      </div>
      <div className="row">
        <nav>
          <h3>{tr("费用明细")}</h3>
          <select
            aria-label={tr("计费单位")}
            value={unit}
            onChange={(e) => {
              setUnit(e.target.value);
              move(0);
            }}
          >
            <option value="">{tr("全部单位")}</option>
            {units.map((u) => (
              <option key={u} value={u}>
                {unitLabel(u)}
              </option>
            ))}
          </select>
          <select
            aria-label={tr("账单状态")}
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              move(0);
            }}
          >
            <option value="">{tr("全部状态")}</option>
            {["已预留", "待核账", "已结算", "已释放"].map((v) => (
              <option key={v} value={v}>
                {tr(v)}
              </option>
            ))}
          </select>
        </nav>
        <a download href={"/api/v1" + path + "/ledger.csv"}>
          {tr("导出全部账单 CSV")} ↓
        </a>
      </div>
      {data && (
        <>
          <div className="genLines">
            {!data.entries.length && (
              <p className="genBlank">{tr("暂无匹配的费用记录")}</p>
            )}
            {data.entries.map((entry) => (
              <div className="genEntry" key={entry.id}>
                <div>
                  <button className="plain" onClick={() => open(entry.job_id)}>
                    {items.get(entry.job_id) || entry.job_id}
                  </button>
                  <p>
                    <small>
                      {when(entry.updated)} · {entry.approved_by}
                    </small>
                  </p>
                </div>
                <div>
                  <small>{tr("预估费用")}</small>
                  <p>{amount(entry.unit, entry.quoted)}</p>
                </div>
                <div>
                  <small>{tr("执行器报账")}</small>
                  <p>{amount(entry.unit, entry.reported)}</p>
                </div>
                <div>
                  <small>{tr("确认实付")}</small>
                  <p>
                    {entry.status === "已结算"
                      ? amount(entry.unit, entry.actual)
                      : "—"}
                  </p>
                </div>
                <div>
                  <b
                    className={
                      entry.status === "待核账" ? "genWarn" : "genMint"
                    }
                  >
                    {tr(entry.status)}
                  </b>
                  <p>
                    <small>
                      {entry.reviewed_by} {entry.external_id}
                    </small>
                  </p>
                  {entry.reason && (
                    <p>
                      <small>{tr(entry.reason)}</small>
                    </p>
                  )}
                </div>
              </div>
            ))}
          </div>
          {data.total > size && (
            <div className="row">
              <button disabled={!offset} onClick={() => move(offset - size)}>
                {tr("上一页")}
              </button>
              <small>
                {offset + 1} – {Math.min(data.total, offset + size)} /{" "}
                {data.total}
              </small>
              <button
                disabled={offset + size >= data.total}
                onClick={() => move(offset + size)}
              >
                {tr("下一页")}
              </button>
            </div>
          )}
        </>
      )}
      {edit && (
        <Budget
          account={edit}
          path={path}
          refresh={refetch}
          close={() => setEdit(undefined)}
        />
      )}
    </div>
  );
}
