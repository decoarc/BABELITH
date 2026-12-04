import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CirclePause, CircleX, TriangleAlert } from "lucide-react";
import { Link } from "react-router";
import { api } from "../api/client";
import type { Summary, Worker } from "../api/types";
import { ErrorBox } from "../components/ErrorBox";
import { PageHeader } from "../components/Layout";
import { Section } from "../components/Section";
import { StatusBadge } from "../components/StatusBadge";
import { t } from "../i18n/pt-BR";
import { bytes, when } from "../lib/format";

type Check = { id: string; status: string; message: string; code: string | null };
type Doctor = { overall: string; created_at: string; checks: Check[] };

const STATE_ORDER = Object.keys(t.job.state);

/** What the queue needs from the person right now: a suspension, or a stopped worker with
 * work waiting. The worker's own state lives in the rail; nothing here repeats it. */
function QueueNeeds({ summary }: { summary: Summary | undefined }) {
  const qc = useQueryClient();
  const worker = useQuery({ queryKey: ["worker"], queryFn: () => api.get<Worker>("/worker") });
  const start = useMutation({
    mutationFn: () => api.post<Worker>("/worker/start"),
    onSuccess: (w) => qc.setQueryData(["worker"], w),
  });
  const w = worker.data;
  if (worker.error) return <ErrorBox error={worker.error} />;
  const reason = w?.suspended_reason;
  const waiting = summary?.jobs_by_state.queued ?? 0;
  if (reason) {
    return (
      <div role="status" className="bg-pink px-3 py-3 text-pink-ink">
        <p className="flex items-center gap-2 font-semibold">
          <TriangleAlert aria-hidden="true" className="size-4 shrink-0" strokeWidth={2.25} />
          {t.dashboard.suspended[reason] ?? t.worker.suspended(reason)}
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <button type="button" className="btn btn-secondary" disabled title={t.dashboard.cleanupLater}>
            {t.dashboard.cleanup}
          </button>
          <span className="text-xs">
            {t.dashboard.cleanupLater} <code className="figures font-semibold">babelith gc</code>
          </span>
        </div>
      </div>
    );
  }
  if (w?.status === "stopped" && waiting > 0) {
    return (
      <div role="status" className="flex flex-wrap items-center justify-between gap-3 border-b border-rule pb-3">
        <p className="flex items-center gap-2 font-semibold">
          <CirclePause aria-hidden="true" className="size-4 shrink-0 text-ink-2" strokeWidth={2.25} />
          {t.dashboard.waiting(waiting)}
        </p>
        <button type="button" className="btn btn-primary" disabled={start.isPending} onClick={() => start.mutate()}>
          {t.worker.start}
        </button>
        {start.error && <ErrorBox error={start.error} />}
      </div>
    );
  }
  return null;
}

function JobsBlock({ summary }: { summary: Summary }) {
  const entries = STATE_ORDER.map((s) => [s, summary.jobs_by_state[s] ?? 0] as const).filter(([, n]) => n > 0);
  if (entries.length === 0) return <p className="text-ink-2">{t.dashboard.noJobs}</p>;
  return (
    <ul>
      {entries.map(([state, n]) => (
        <li key={state} className="border-b border-rule last:border-b-0">
          <Link
            to={`/fila?state=${state}`}
            className="flex h-9 items-center justify-between gap-4 px-1 hover:bg-paper-2"
          >
            <StatusBadge state={state} />
            <span className="figures font-semibold">{n}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function StorageBlock({ summary }: { summary: Summary }) {
  const quota = summary.quota_bytes ?? null;
  const pct = quota ? Math.min(100, (summary.workspace_bytes / quota) * 100) : null;
  return (
    <div>
      <p className="figures text-lg font-semibold">
        {t.dashboard.used(bytes(summary.workspace_bytes), quota ? bytes(quota) : null)}
      </p>
      {pct !== null && (
        <div
          role="meter"
          aria-label={t.dashboard.storage}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(pct)}
          className="mt-2 h-1.5 bg-rule"
        >
          <div className={`h-full ${pct >= 90 ? "bg-pencil" : "bg-ink-2"}`} style={{ width: `${pct}%` }} />
        </div>
      )}
    </div>
  );
}

function DoctorBlock() {
  const qc = useQueryClient();
  const doctor = useQuery({
    queryKey: ["doctor"],
    queryFn: () => api.get<Doctor>("/system/doctor"),
    staleTime: 60_000,
  });
  const refresh = async () => {
    const fresh = await api.get<Doctor>("/system/doctor", { refresh: true });
    qc.setQueryData(["doctor"], fresh);
  };
  const problems = (doctor.data?.checks ?? []).filter((c) => c.status === "FAIL" || c.status === "WARN");
  return (
    <Section
      title={t.dashboard.doctor}
      aside={
        <button type="button" className="btn btn-secondary" disabled={doctor.isFetching} onClick={() => void refresh()}>
          {t.dashboard.doctorAgain}
        </button>
      }
    >
      {doctor.error ? (
        <ErrorBox error={doctor.error} onRetry={() => void doctor.refetch()} />
      ) : !doctor.data ? (
        <p className="text-ink-2">{t.common.loading}</p>
      ) : problems.length === 0 ? (
        <p className="text-ink-2">{t.dashboard.doctorAllGood}</p>
      ) : (
        <ul>
          {problems.map((c) => {
            const fail = c.status === "FAIL";
            const Icon = fail ? CircleX : CircleAlert;
            return (
              <li key={c.id} className="flex items-start gap-2.5 border-b border-rule py-2 last:border-b-0">
                <Icon
                  aria-label={fail ? "falha" : "aviso"}
                  className={`mt-0.5 size-4 shrink-0 ${fail ? "text-pencil" : "text-warn"}`}
                  strokeWidth={2.25}
                />
                <div className="min-w-0">
                  <p className="font-semibold">{c.message}</p>
                  <p className="figures text-xs text-ink-2">{[c.id, c.code].filter(Boolean).join(" · ")}</p>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {doctor.data && <p className="mt-2 text-xs text-ink-3">{t.dashboard.doctorAt(when(doctor.data.created_at))}</p>}
    </Section>
  );
}

export function Dashboard() {
  const summary = useQuery({ queryKey: ["summary"], queryFn: () => api.get<Summary>("/system/summary") });
  const s = summary.data;
  return (
    <>
      <PageHeader title={t.nav.dashboard} />
      <div className="grid gap-x-12 gap-y-8 px-8 py-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div className="space-y-8">
          <QueueNeeds summary={s} />
          <Section title={t.dashboard.jobs}>
            {summary.error ? (
              <ErrorBox error={summary.error} onRetry={() => void summary.refetch()} />
            ) : s ? (
              <JobsBlock summary={s} />
            ) : (
              <p className="text-ink-2">{t.common.loading}</p>
            )}
          </Section>
        </div>
        <div className="space-y-8">
          {s && (
            <div className="grid gap-8 sm:grid-cols-3">
              <Section title={t.dashboard.library}>
                <p className="figures text-lg font-semibold">{t.dashboard.media(s.media_count)}</p>
                <p className="figures text-sm text-ink-2">{t.dashboard.hours(s.media_hours)}</p>
              </Section>
              <Section title={t.dashboard.storage}>
                <StorageBlock summary={s} />
              </Section>
              <Section title={t.dashboard.issues}>
                <Link to="/fila?state=needs_review" className="block hover:text-carbon">
                  <p className={`figures text-lg font-semibold ${s.open_issues.blocker ? "text-pencil" : ""}`}>
                    {t.dashboard.blockers(s.open_issues.blocker)}
                  </p>
                  <p className="figures text-sm text-ink-2">{t.dashboard.warnings(s.open_issues.warning)}</p>
                </Link>
              </Section>
            </div>
          )}
          <DoctorBlock />
        </div>
      </div>
    </>
  );
}
