import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CirclePause, CirclePlay, LoaderCircle, Terminal, type LucideIcon } from "lucide-react";
import { api } from "../api/client";
import type { Worker } from "../api/types";
import { t } from "../i18n/pt-BR";
import { ErrorBox } from "./ErrorBox";

const ICON: Record<string, LucideIcon> = {
  stopped: CirclePause,
  starting: LoaderCircle,
  running: CirclePlay,
  stopping: LoaderCircle,
  external: Terminal,
};

/** Worker state, always visible in the rail, with its one control. */
export function WorkerPanel() {
  const qc = useQueryClient();
  const worker = useQuery({
    queryKey: ["worker"],
    queryFn: () => api.get<Worker>("/worker"),
    refetchInterval: 5000,
  });
  const action = useMutation({
    mutationFn: (verb: "start" | "stop") => api.post<Worker>(`/worker/${verb}`),
    onSuccess: (w) => qc.setQueryData(["worker"], w),
  });
  const w = worker.data;
  const status = w?.status ?? "unknown";
  const Icon = ICON[status] ?? CirclePause;
  const busy = status === "starting" || status === "stopping" || action.isPending;
  return (
    <section aria-labelledby="worker-title" className="border-t border-canary-2 px-4 py-4">
      <h2 id="worker-title" className="form-label text-canary-ink">
        {t.worker.label}
      </h2>
      <p className="mt-1.5 flex items-center gap-2 font-semibold text-ink" aria-live="polite">
        <Icon
          aria-hidden="true"
          className={`size-4 shrink-0 ${status === "running" ? "text-carbon" : "text-canary-ink"} ${busy ? "animate-spin" : ""}`}
          strokeWidth={2.25}
        />
        <span>{t.worker.status[status] ?? t.worker.unknown}</span>
        {w?.pid != null && status !== "stopped" && (
          <span className="figures ml-auto text-xs font-normal text-canary-ink">{t.worker.pid(w.pid)}</span>
        )}
      </p>
      {w?.suspended_reason && (
        <p className="mt-1 text-xs text-canary-ink">{t.worker.suspended(w.suspended_reason)}</p>
      )}
      {status === "stopped" && w?.last_exit_code != null && w.last_exit_code !== 0 && (
        <p className="mt-1 text-xs font-semibold text-pencil">{t.worker.exitCode(w.last_exit_code)}</p>
      )}
      {status === "external" && <p className="mt-1 text-xs text-canary-ink">{t.worker.external}</p>}
      <div className="mt-3">
        {status === "stopped" && (
          <button
            type="button"
            className="btn btn-primary w-full justify-center"
            disabled={busy}
            onClick={() => action.mutate("start")}
          >
            {t.worker.start}
          </button>
        )}
        {(status === "running" || status === "stopping") && (
          <button
            type="button"
            className="btn btn-danger w-full justify-center"
            disabled={busy}
            title={t.worker.stopHint}
            onClick={() => action.mutate("stop")}
          >
            {t.worker.stop}
          </button>
        )}
      </div>
      {action.error && (
        <div className="mt-3 -mx-4">
          <ErrorBox error={action.error} />
        </div>
      )}
    </section>
  );
}
