import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { CircleX, Info, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { t } from "../i18n/pt-BR";
import { clock } from "../lib/format";
import { ErrorBox } from "./ErrorBox";
import { Section } from "./Section";

type Issue = {
  id: string;
  code: string;
  severity: string;
  status: string;
  message: string;
  unit_key: string;
  start_ms: number | null;
  end_ms: number | null;
  excerpt: string | null;
  resolution: string | null;
};
type Page<T> = { items: T[]; next_cursor: string | null };

function AcceptForm({ jobId, issue, onDone }: { jobId: string; issue: Issue; onDone: () => void }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const accept = useMutation({
    mutationFn: (r: string) => api.post(`/jobs/${jobId}/issues/${issue.id}/accept`, { reason: r }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["issues", jobId] });
      void qc.invalidateQueries({ queryKey: ["job", jobId] });
      void qc.invalidateQueries({ queryKey: ["summary"] });
      onDone();
    },
  });
  const blank = reason.trim() === "";
  const fieldId = `reason-${issue.id}`;
  return (
    <form
      className="mt-2 flex flex-col gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        setTried(true);
        if (!blank) accept.mutate(reason.trim());
      }}
    >
      <label htmlFor={fieldId} className="form-label">
        {t.issues.reason}
      </label>
      <textarea
        id={fieldId}
        rows={2}
        maxLength={500}
        value={reason}
        aria-invalid={tried && blank}
        aria-describedby={tried && blank ? `${fieldId}-err` : undefined}
        className="field h-auto py-1.5"
        onChange={(e) => setReason(e.target.value)}
      />
      {tried && blank && (
        <p id={`${fieldId}-err`} className="text-xs font-semibold text-pencil">
          {t.issues.reasonRequired}
        </p>
      )}
      {accept.error != null && <ErrorBox error={accept.error} />}
      <div className="flex gap-2">
        <button type="submit" className="btn btn-primary" disabled={accept.isPending}>
          {t.issues.send}
        </button>
        <button type="button" className="btn btn-secondary" onClick={onDone}>
          {t.issues.cancel}
        </button>
      </div>
    </form>
  );
}

export function IssueList({ jobId }: { jobId: string }) {
  const [status, setStatus] = useState<"open" | "accepted">("open");
  const [accepting, setAccepting] = useState<string | null>(null);
  const issues = useInfiniteQuery({
    queryKey: ["issues", jobId, status],
    initialPageParam: "",
    queryFn: ({ pageParam }) => api.get<Page<Issue>>(`/jobs/${jobId}/issues`, { status, limit: 100, cursor: pageParam }),
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
  });
  const items = issues.data?.pages.flatMap((page) => page.items) ?? [];
  const tab = (value: "open" | "accepted", label: string) => (
    <button
      type="button"
      role="tab"
      aria-selected={status === value}
      className={`h-7 px-2.5 text-sm ${status === value ? "border-b-2 border-carbon font-semibold text-ink" : "text-ink-2 hover:text-ink"}`}
      onClick={() => setStatus(value)}
    >
      {label}
    </button>
  );
  return (
    <Section
      title={t.issues.title}
      aside={
        <div role="tablist" aria-label={t.issues.title} className="flex">
          {tab("open", t.issues.open)}
          {tab("accepted", t.issues.accepted)}
        </div>
      }
    >
      {issues.error && items.length === 0 ? (
        <ErrorBox error={issues.error} onRetry={() => void issues.refetch()} />
      ) : items.length === 0 ? (
        <p className="text-ink-2">{issues.isLoading ? t.common.loading : t.issues.none}</p>
      ) : (
        <>
          <ul className="max-h-80 overflow-y-auto pr-2" tabIndex={0} aria-label={t.issues.title}>
          {items.map((i) => {
            const blocker = i.severity === "blocker";
            const info = i.severity === "info";
            const Icon = blocker ? CircleX : info ? Info : TriangleAlert;
            return (
              <li key={i.id} className={`-mx-2 border-b border-rule px-2 py-2.5 last:border-b-0 ${i.status === "open" && !info ? "bg-pink/50" : ""}`}>
                <div className="flex items-start gap-2.5">
                  <Icon
                    aria-hidden="true"
                    className={`mt-0.5 size-4 shrink-0 ${blocker ? "text-pencil" : info ? "text-ink-2" : "text-warn"}`}
                    strokeWidth={2.25}
                  />
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold">
                      {i.message}
                    </p>
                    <p className="figures text-xs text-ink-2" title={[i.code, i.unit_key].filter(Boolean).join(" · ")}>
                      {[t.issues.severity[i.severity] ?? i.severity,
                        i.start_ms != null ? `${clock(i.start_ms)}–${clock(i.end_ms)}` : null]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                    {i.resolution && <p className="mt-1 text-sm text-ink-2">{i.resolution}</p>}
                    {accepting === i.id && <AcceptForm jobId={jobId} issue={i} onDone={() => setAccepting(null)} />}
                  </div>
                  {i.status === "open" && accepting !== i.id && (
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setAccepting(i.id)}>
                      {t.issues.accept}
                    </button>
                  )}
                </div>
              </li>
            );
          })}
          </ul>
          {issues.error && <ErrorBox error={issues.error} onRetry={() => void issues.fetchNextPage()} />}
          {issues.hasNextPage && (
            <button type="button" className="btn btn-secondary mt-3" disabled={issues.isFetchingNextPage} onClick={() => void issues.fetchNextPage()}>
              {issues.isFetchingNextPage ? t.common.loading : t.issues.more}
            </button>
          )}
        </>
      )}
    </Section>
  );
}
