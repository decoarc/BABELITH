import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileCheck2, FolderOpen } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { Operation } from "../api/types";
import { t } from "../i18n/pt-BR";
import { ErrorBox } from "./ErrorBox";
import { Section } from "./Section";

type ExportResult = {
  job_id: string;
  files: string[];
  manifest: string | null;
  dropped: string[];
  warnings: string[];
  missing_units: number;
};
type ExistingExports = { directory: string; files: string[] };

export function ExportPanel({ jobId }: { jobId: string }) {
  const qc = useQueryClient();
  const [format, setFormat] = useState("all");
  const [opId, setOpId] = useState<string | null>(null);
  const existing = useQuery({
    queryKey: ["exports", jobId],
    queryFn: () => api.get<ExistingExports>(`/jobs/${jobId}/exports`),
  });
  const open = useMutation({
    mutationFn: () => api.post<void>(`/jobs/${jobId}/exports/open`),
  });
  const start = useMutation({
    mutationFn: () => api.post<{ operation_id: string }>(`/jobs/${jobId}/exports`, { format }),
    onSuccess: (r) => setOpId(r.operation_id),
  });
  const op = useQuery({
    queryKey: ["operation", opId],
    queryFn: () => api.get<Operation>(`/operations/${opId}`),
    enabled: opId !== null,
    refetchInterval: (q) => (q.state.data?.state === "running" || !q.state.data ? 1000 : false),
  });
  const running = start.isPending || op.data?.state === "running";
  const result = op.data?.state === "succeeded" ? (op.data.result as ExportResult | null) : null;
  useEffect(() => {
    if (op.data?.state === "succeeded") void qc.invalidateQueries({ queryKey: ["exports", jobId] });
  }, [op.data?.state, qc, jobId]);
  const files = [...new Set([...(existing.data?.files ?? []), ...(result?.files ?? [])])];
  return (
    <Section title={t.export.title}>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1">
          <span className="form-label">{t.export.format}</span>
          <select className="field" value={format} onChange={(e) => setFormat(e.target.value)}>
            {Object.entries(t.export.formats).map(([v, label]) => (
              <option key={v} value={v}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <button type="button" className="btn btn-primary" disabled={running} onClick={() => start.mutate()}>
          {running ? t.export.running : t.export.run}
        </button>
      </div>
      {existing.data && (
        <div className="mt-4 border-t border-rule pt-3">
          <p className="form-label">{t.export.folder}</p>
          <p className="mt-1 text-sm break-all text-ink-2">{existing.data.directory}</p>
          <button type="button" className="btn btn-secondary mt-2" disabled={open.isPending} onClick={() => open.mutate()}>
            <FolderOpen aria-hidden="true" className="size-4" />
            {t.export.openFolder}
          </button>
        </div>
      )}
      <div aria-live="polite" className="mt-3">
        {existing.error != null && <ErrorBox error={existing.error} onRetry={() => void existing.refetch()} />}
        {open.error != null && <ErrorBox error={open.error} onRetry={() => open.mutate()} />}
        {start.error != null && <ErrorBox error={start.error} onRetry={() => start.mutate()} />}
        {op.data?.state === "failed" && (
          <ErrorBox
            error={new Error(`${t.export.failed} ${op.data.error?.message ?? ""} (${op.data.error?.code ?? "?"})`)}
            onRetry={() => start.mutate()}
          />
        )}
        {files.length > 0 && (
          <div>
            <p className="text-sm text-ink-2">{t.export.available}</p>
            <ul className="mt-1.5">
              {files.map((f) => (
                <li key={f} className="flex items-center gap-2 border-b border-rule py-1.5 text-sm break-all">
                  <FileCheck2 aria-hidden="true" className="size-4 shrink-0 text-ok" />
                  <span>{f}</span>
                </li>
              ))}
            </ul>
            {result?.manifest && (
              <p className="mt-1.5 text-xs text-ink-2 break-all">
                {t.export.manifest}: {result.manifest}
              </p>
            )}
            {result && result.missing_units > 0 && (
              <p className="mt-1.5 text-sm font-semibold text-pink-ink">{t.export.missing(result.missing_units)}</p>
            )}
            {result && result.warnings.length > 0 && (
              <p className="mt-1.5 text-sm text-warn">
                {t.export.warnings}: {result.warnings.join("; ")}
              </p>
            )}
            {result && result.dropped.length > 0 && (
              <p className="mt-1.5 text-sm text-ink-2">
                {t.export.dropped}: {result.dropped.join(", ")}
              </p>
            )}
          </div>
        )}
      </div>
    </Section>
  );
}
