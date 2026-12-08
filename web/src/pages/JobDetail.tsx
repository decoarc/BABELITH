import { useQuery } from "@tanstack/react-query";
import { Ban, Check, ChevronLeft, ChevronRight, Circle, CircleX, LoaderCircle, type LucideIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api/client";
import { type JobEvent, onJobEvent } from "../api/events";
import type { Job } from "../api/types";
import { ErrorBox } from "../components/ErrorBox";
import { ExportPanel } from "../components/ExportPanel";
import { IssueList } from "../components/IssueList";
import { PageHeader } from "../components/Layout";
import { ProgressBar } from "../components/ProgressBar";
import { Section } from "../components/Section";
import { StageTakes } from "../components/StageTakes";
import { StatusBadge } from "../components/StatusBadge";
import { t } from "../i18n/pt-BR";
import { when } from "../lib/format";

function useJobEvents(jobId: string): JobEvent[] {
  const [events, setEvents] = useState<JobEvent[]>([]);
  useEffect(
    () =>
      onJobEvent((ev) => {
        if (ev.job_id !== jobId) return;
        setEvents((prev) => [ev, ...prev.filter((p) => p.id !== ev.id)].slice(0, 50));
      }),
    [jobId],
  );
  return events;
}

const TASK_ICON: Record<string, LucideIcon> = {
  succeeded: Check,
  failed: CircleX,
  running: LoaderCircle,
  cancelled: Ban,
  blocked: Ban,
};

/** A task's state as glyph plus word: never colour alone. */
function TaskState({ state }: { state: string }) {
  const Icon = TASK_ICON[state] ?? Circle;
  const tone = state === "failed" ? "font-semibold text-pencil" : state === "running" ? "text-carbon" : "text-ink";
  return (
    <span className={`inline-flex items-center gap-1.5 ${tone}`}>
      <Icon aria-hidden="true" className="size-3.5 shrink-0" strokeWidth={2.25} />
      {t.task.state[state] ?? state}
    </span>
  );
}

export function JobDetail() {
  const { jobId = "" } = useParams();
  const job = useQuery({ queryKey: ["job", jobId], queryFn: () => api.get<Job>(`/jobs/${jobId}`) });
  const events = useJobEvents(jobId);
  const j = job.data;
  const showIssuesFirst = j != null && (j.issues_open > 0 || j.state === "completed_with_warnings" || j.state === "needs_review");
  return (
    <>
      <PageHeader title={j?.media_name ?? t.common.loading}>
        <Link to="/fila" className="btn btn-secondary btn-sm">
          <ChevronLeft aria-hidden="true" className="size-4" />
          {t.detail.back}
        </Link>
      </PageHeader>
      {job.error ? (
        <div className="px-8 py-6">
          <ErrorBox error={job.error} onRetry={() => void job.refetch()} />
        </div>
      ) : j ? (
        <div className="space-y-10 px-8 py-7">
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
            <StatusBadge state={j.state} />
            <span className="text-sm text-ink-2">
              {t.mode[j.mode] ?? j.mode} · {t.detail.lang(j.source_locale, j.target_locale)} · {j.profile}
            </span>
            <div className="w-72">
              <ProgressBar done={j.progress.done} total={j.progress.total} />
            </div>
          </div>
          {j.last_error && (
            <ErrorBox error={new Error(`${j.last_error_code ?? ""} ${j.last_error}`.trim())} />
          )}
          {showIssuesFirst && (
            <div id="revisao">
              <IssueList jobId={jobId} />
            </div>
          )}
          <Section title={t.detail.stages}>
            {j.stages.length ? <StageTakes stages={j.stages} /> : <p className="text-ink-2">{t.detail.noTasks}</p>}
          </Section>
          <div className="grid gap-x-12 gap-y-8 xl:grid-cols-2">
            <ExportPanel jobId={jobId} />
            {!showIssuesFirst && (
              <div id="revisao">
                <IssueList jobId={jobId} />
              </div>
            )}
          </div>
          <details className="group">
            <summary className="flex cursor-pointer list-none items-center gap-2 border-b border-rule pb-2 text-sm font-semibold text-ink-2 hover:text-ink [&::-webkit-details-marker]:hidden">
              <ChevronRight aria-hidden="true" className="size-4 transition-transform duration-150 group-open:rotate-90" />
              {t.detail.technical}
              <span className="figures font-normal text-ink-3">{t.detail.technicalCount(j.tasks.length)}</span>
            </summary>
            <div className="mt-5 space-y-8">
          <Section title={t.detail.tasks}>
            {j.tasks.length === 0 ? (
              <p className="text-ink-2">{t.detail.noTasks}</p>
            ) : (
              <table className="w-full border-collapse text-left text-sm">
                <thead>
                  <tr className="border-b border-rule">
                    <th className="form-label py-1.5 pr-4 font-semibold">{t.detail.stage}</th>
                    <th className="form-label py-1.5 pr-4 font-semibold">{t.queue.state}</th>
                    <th className="form-label py-1.5 pr-4 font-semibold">{t.detail.unit}</th>
                    <th className="form-label py-1.5 pr-4 font-semibold">{t.detail.engine}</th>
                    <th className="form-label py-1.5 pr-4 text-right font-semibold">{t.detail.attempts}</th>
                    <th className="form-label py-1.5 font-semibold">{t.detail.lastError}</th>
                  </tr>
                </thead>
                <tbody>
                  {j.tasks.map((task) => (
                    <tr key={task.id} className="border-b border-rule">
                      <td className="py-1.5 pr-4 whitespace-nowrap">{t.stage[task.stage] ?? task.stage}</td>
                      <td className="py-1.5 pr-4 whitespace-nowrap">
                        <TaskState state={task.state} />
                      </td>
                      <td className="figures py-1.5 pr-4">{task.unit_key}</td>
                      <td className="py-1.5 pr-4 text-ink-2">{task.engine_id}</td>
                      <td className="figures py-1.5 pr-4 text-right">{task.attempts}</td>
                      <td className="py-1.5 text-ink-2">
                        {task.last_error_code ? `${task.last_error_code}: ${task.last_error ?? ""}` : t.common.none}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Section>
          <Section title={t.detail.events}>
            {events.length === 0 ? (
              <p className="text-ink-2">{t.detail.noEvents}</p>
            ) : (
              <ol aria-live="polite" className="text-sm">
                {events.map((e) => (
                  <li key={e.id} className="figures flex gap-4 border-b border-rule py-1">
                    <span className="w-32 shrink-0 text-ink-2">{when(e.created_at)}</span>
                    <span>{e.type}</span>
                  </li>
                ))}
              </ol>
            )}
          </Section>
            </div>
          </details>
        </div>
      ) : (
        <p className="px-8 py-6 text-ink-2">{t.common.loading}</p>
      )}
    </>
  );
}
