import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api/client";
import type { JobItem } from "../api/types";
import { ErrorBox } from "../components/ErrorBox";
import { PageHeader } from "../components/Layout";
import { ProgressBar } from "../components/ProgressBar";
import { StatusBadge } from "../components/StatusBadge";
import { t } from "../i18n/pt-BR";
import { canDo, type JobAction } from "../lib/actions";

type Page<T> = { items: T[]; next_cursor: string | null };
type Course = { id: string; title: string };

const STATES = Object.keys(t.job.state);

function PriorityField({ job }: { job: JobItem }) {
  const qc = useQueryClient();
  const [value, setValue] = useState(String(job.priority));
  const save = useMutation({
    mutationFn: (priority: number) => api.post<JobItem>(`/jobs/${job.id}/priority`, { priority }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["jobs"] }),
  });
  const n = Number(value);
  const valid = value.trim() !== "" && Number.isInteger(n) && n >= -100 && n <= 100;
  const commit = () => {
    if (valid && n !== job.priority) save.mutate(n);
    if (!valid) setValue(String(job.priority));
  };
  return (
    <input
      type="number"
      min={-100}
      max={100}
      step={1}
      value={value}
      aria-label={`${t.queue.priority}: ${job.media_name}`}
      aria-invalid={!valid}
      title={t.queue.priorityHint}
      className="field figures w-16 text-right"
      onChange={(e) => setValue(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === "Enter" && commit()}
    />
  );
}

function RowActions({ job, onError }: { job: JobItem; onError: (e: unknown) => void }) {
  const qc = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const act = useMutation({
    mutationFn: (a: JobAction) => api.post<JobItem>(`/jobs/${job.id}/${a}`),
    onError,
    onSettled: () => {
      setConfirming(false);
      void qc.invalidateQueries({ queryKey: ["jobs"] });
      void qc.invalidateQueries({ queryKey: ["job", job.id] });
      void qc.invalidateQueries({ queryKey: ["summary"] });
    },
  });
  if (confirming) {
    return (
      <div className="flex items-center justify-end gap-2" role="group" aria-label={t.queue.cancelQuestion}>
        <span className="text-xs text-ink-2">{t.queue.cancelQuestion}</span>
        <button type="button" className="btn btn-secondary" onClick={() => setConfirming(false)}>
          {t.queue.keep}
        </button>
        <button
          type="button"
          className="btn btn-danger"
          disabled={act.isPending}
          onClick={() => act.mutate("cancel")}
        >
          {t.queue.confirmCancel}
        </button>
      </div>
    );
  }
  // Only what this job allows right now: dead buttons on every finished line are noise.
  const button = (a: JobAction, label: string) =>
    canDo(a, job.state) && (
      <button type="button" className="btn btn-secondary" disabled={act.isPending} onClick={() => act.mutate(a)}>
        {label}
      </button>
    );
  return (
    <div className="flex items-center justify-end gap-2">
      {(job.state === "completed_with_warnings" || job.state === "needs_review") && (
        <Link to={`/fila/${job.id}#revisao`} className="btn btn-secondary text-warn">
          {t.queue.viewWarnings}
        </Link>
      )}
      {button("resume", t.queue.resume)}
      {button("pause", t.queue.pause)}
      {button("retry", t.queue.retry)}
      {canDo("cancel", job.state) && (
        <>
          <span className="w-3" aria-hidden="true" />
          <button type="button" className="btn btn-danger" onClick={() => setConfirming(true)}>
            {t.queue.cancel}
          </button>
        </>
      )}
    </div>
  );
}

export function Queue() {
  const [params, setParams] = useSearchParams();
  const state = params.get("state") ?? "";
  const course = params.get("course") ?? "";
  const [actionError, setActionError] = useState<unknown>(null);
  const courses = useQuery({
    queryKey: ["courses", "all"],
    queryFn: () => api.get<Page<Course>>("/courses", { limit: 200 }),
  });
  const jobs = useInfiniteQuery({
    queryKey: ["jobs", { state, course }],
    queryFn: ({ pageParam }) =>
      api.get<Page<JobItem>>("/jobs", { state, course, limit: 50, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const rows = jobs.data?.pages.flatMap((p) => p.items) ?? [];
  const courseName = new Map((courses.data?.items ?? []).map((c) => [c.id, c.title]));

  return (
    <>
      <PageHeader title={t.nav.queue} />
      <div className="px-8 py-6">
        <div className="rounded-2xl border border-rule bg-paper-2 p-5">
        <div role="group" aria-label={t.queue.filters} className="mb-4 flex flex-wrap items-end gap-4 border-b border-rule pb-5">
          <label className="flex flex-col gap-1">
            <span className="form-label">{t.queue.state}</span>
            <select className="field min-w-44" value={state} onChange={(e) => set("state", e.target.value)}>
              <option value="">{t.queue.all}</option>
              {STATES.map((s) => (
                <option key={s} value={s}>
                  {t.job.state[s]}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="form-label">{t.queue.course}</span>
            <select className="field min-w-56" value={course} onChange={(e) => set("course", e.target.value)}>
              <option value="">{t.queue.allCourses}</option>
              {(courses.data?.items ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.title}
                </option>
              ))}
            </select>
          </label>
        </div>
        {actionError != null && (
          <div className="mb-4">
            <ErrorBox error={actionError} onRetry={() => setActionError(null)} />
          </div>
        )}
        {jobs.error ? (
          <ErrorBox error={jobs.error} onRetry={() => void jobs.refetch()} />
        ) : (
          <div className="overflow-x-auto">
        <table className="w-full min-w-[44rem] border-collapse text-left">
            <thead>
              <tr className="border-b border-rule-2">
                <th className="form-label py-2 pr-4 font-semibold">{t.queue.media}</th>
                <th className="form-label hidden py-2 pr-4 font-semibold xl:table-cell">{t.queue.mode}</th>
                <th className="form-label py-2 pr-4 font-semibold">{t.queue.state}</th>
                <th className="form-label py-2 pr-4 text-right font-semibold">{t.queue.priority}</th>
                <th className="form-label w-56 min-w-52 py-2 pr-4 font-semibold">{t.queue.progress}</th>
                <th className="form-label py-2 text-right font-semibold">{t.queue.actions}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((j) => (
                <tr
                  key={j.id}
                  className={`border-b border-rule align-middle ${j.state === "needs_review" ? "bg-pink/50" : "hover:bg-paper-2"}`}
                >
                  <td className="max-w-80 py-2.5 pr-4">
                    <Link
                      to={`/fila/${j.id}`}
                      className="block truncate font-semibold text-ink hover:text-carbon hover:underline"
                    >
                      {j.media_name}
                    </Link>
                    <span className="block truncate text-xs text-ink-2">
                      {(j.course_id && courseName.get(j.course_id)) || t.common.none} ·{" "}
                      {t.detail.lang(j.source_locale, j.target_locale)}
                      <span className="xl:hidden"> · {t.mode[j.mode] ?? j.mode}</span>
                    </span>
                  </td>
                  <td className="hidden py-2.5 pr-4 text-sm text-ink-2 xl:table-cell">{t.mode[j.mode] ?? j.mode}</td>
                  <td className="py-2.5 pr-4">
                    <StatusBadge state={j.state} />
                  </td>
                  <td className="py-2.5 pr-4 text-right">
                    <PriorityField key={`${j.id}:${j.priority}`} job={j} />
                  </td>
                  <td className="py-2.5 pr-4">
                    <ProgressBar done={j.progress.done} total={j.progress.total} />
                  </td>
                  <td className="py-2.5">
                    <RowActions job={j} onError={setActionError} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        )}
        {jobs.isLoading && <p className="py-6 text-ink-2">{t.common.loading}</p>}
        {jobs.isSuccess && rows.length === 0 && <p className="py-6 text-ink-2">{t.queue.empty}</p>}
        {jobs.hasNextPage && (
          <button
            type="button"
            className="btn btn-secondary mt-4"
            disabled={jobs.isFetchingNextPage}
            onClick={() => void jobs.fetchNextPage()}
          >
            {t.queue.more}
          </button>
        )}
        </div>
      </div>
    </>
  );
}
