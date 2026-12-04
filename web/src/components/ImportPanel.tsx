import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, CircleMinus, CircleX } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import type { Operation } from "../api/types";
import { t } from "../i18n/pt-BR";
import { bytes } from "../lib/format";
import { ErrorBox } from "./ErrorBox";
import { ProgressBar } from "./ProgressBar";

type Preview = { items: { rel_path: string; size: number }[]; total: number };
type ImportResult = {
  course_id: string | null;
  items: { rel_path: string; status: string; media_id: string | null; error_code: string | null; message: string | null }[];
};

const ICON = { imported: CircleCheck, existing: CircleMinus, failed: CircleX } as const;
const TONE: Record<string, string> = { imported: "text-ok", existing: "text-ink-2", failed: "text-pencil" };
const SHOWN = 200;

export function ImportPanel({ rootIndex, rel }: { rootIndex: number; rel: string }) {
  const qc = useQueryClient();
  const [recursive, setRecursive] = useState(true);
  const [opId, setOpId] = useState<string | null>(null);
  const body = { root_index: rootIndex, rel, recursive };
  const preview = useMutation({ mutationFn: () => api.post<Preview>("/imports/preview", body) });
  const commit = useMutation({
    mutationFn: () => api.post<{ operation_id: string }>("/imports/commit", body),
    onSuccess: (r) => setOpId(r.operation_id),
  });
  const op = useQuery({
    queryKey: ["operation", opId],
    queryFn: () => api.get<Operation>(`/operations/${opId}`),
    enabled: opId !== null,
    refetchInterval: (q) => (q.state.data?.state === "running" || !q.state.data ? 1000 : false),
  });
  const result = op.data?.state === "succeeded" ? (op.data.result as ImportResult | null) : null;
  const succeeded = op.data?.state === "succeeded";
  useEffect(() => {
    if (succeeded) void qc.invalidateQueries({ queryKey: ["courses"] });
  }, [succeeded, qc]);
  const running = commit.isPending || op.data?.state === "running";
  const p = preview.data;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={recursive} onChange={(e) => setRecursive(e.target.checked)} />
          {t.library.recursive}
        </label>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={preview.isPending || running}
          onClick={() => {
            setOpId(null);
            preview.mutate();
          }}
        >
          {t.library.preview}
        </button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!p || p.total === 0 || running}
          onClick={() => commit.mutate()}
        >
          {running ? t.library.importing : t.library.doImport}
        </button>
      </div>
      {(preview.error ?? commit.error) != null && <ErrorBox error={preview.error ?? commit.error} />}
      {p && !opId && (
        <div>
          <p className="font-semibold">{t.library.previewCount(p.total)}</p>
          <ul className="mt-1 max-h-60 overflow-y-auto text-sm">
            {p.items.slice(0, SHOWN).map((i) => (
              <li key={i.rel_path} className="flex gap-3 border-b border-rule py-1">
                <span className="min-w-0 flex-1 truncate">{i.rel_path}</span>
                <span className="figures text-xs text-ink-2">{bytes(i.size)}</span>
              </li>
            ))}
          </ul>
          {p.total > SHOWN && <p className="mt-1 text-xs text-ink-2">{t.library.previewMore(p.total - SHOWN)}</p>}
        </div>
      )}
      {op.data && (
        <div aria-live="polite">
          {op.data.state === "running" && <ProgressBar done={op.data.done} total={op.data.total ?? null} />}
          {op.data.state === "failed" && (
            <ErrorBox error={new Error(`${op.data.error?.message ?? ""} (${op.data.error?.code ?? "?"})`)} />
          )}
          {result && (
            <>
              <p className="mb-1.5 font-semibold">
                {t.library.importSummary(
                  result.items.reduce<Record<string, number>>((acc, i) => {
                    acc[i.status] = (acc[i.status] ?? 0) + 1;
                    return acc;
                  }, {}),
                )}
              </p>
              <ul className="max-h-72 overflow-y-auto text-sm">
                {result.items.map((i) => {
                  const Icon = ICON[i.status as keyof typeof ICON] ?? CircleMinus;
                  return (
                    <li key={i.rel_path} className="flex items-start gap-2 border-b border-rule py-1">
                      <Icon aria-hidden="true" className={`mt-0.5 size-4 shrink-0 ${TONE[i.status] ?? ""}`} />
                      <span className="min-w-0 flex-1 truncate">{i.rel_path}</span>
                      <span className={`shrink-0 font-semibold ${TONE[i.status] ?? ""}`}>
                        {t.library.importItem[i.status] ?? i.status}
                        {i.status === "failed" && i.message ? `: ${i.message}` : ""}
                      </span>
                    </li>
                  );
                })}
              </ul>
              {result.course_id && (
                <Link to={`/biblioteca/${result.course_id}`} className="btn btn-secondary mt-3">
                  {t.library.openCourse}
                </Link>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
