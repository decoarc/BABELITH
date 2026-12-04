import { useMutation, useQuery } from "@tanstack/react-query";
import { FileCheck2 } from "lucide-react";
import { useState } from "react";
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

export function ExportPanel({ jobId }: { jobId: string }) {
  const [format, setFormat] = useState("all");
  const [opId, setOpId] = useState<string | null>(null);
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
      <div aria-live="polite" className="mt-3">
        {start.error != null && <ErrorBox error={start.error} onRetry={() => start.mutate()} />}
        {op.data?.state === "failed" && (
          <ErrorBox
            error={new Error(`${t.export.failed} ${op.data.error?.message ?? ""} (${op.data.error?.code ?? "?"})`)}
            onRetry={() => start.mutate()}
          />
        )}
        {result && (
          <div>
            <p className="text-sm text-ink-2">{t.export.done}</p>
            <ul className="mt-1.5">
              {result.files.map((f) => (
                <li key={f} className="flex items-center gap-2 border-b border-rule py-1.5 text-sm break-all">
                  <FileCheck2 aria-hidden="true" className="size-4 shrink-0 text-ok" />
                  <span>{f}</span>
                </li>
              ))}
            </ul>
            {result.manifest && (
              <p className="mt-1.5 text-xs text-ink-2 break-all">
                {t.export.manifest}: {result.manifest}
              </p>
            )}
            {result.missing_units > 0 && (
              <p className="mt-1.5 text-sm font-semibold text-pink-ink">{t.export.missing(result.missing_units)}</p>
            )}
            {result.warnings.length > 0 && (
              <p className="mt-1.5 text-sm text-warn">
                {t.export.warnings}: {result.warnings.join("; ")}
              </p>
            )}
            {result.dropped.length > 0 && (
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
