import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, TriangleAlert } from "lucide-react";
import { Link, useParams } from "react-router";
import { api } from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { PageHeader } from "../components/Layout";
import { Section } from "../components/Section";
import { StatusBadge } from "../components/StatusBadge";
import { t } from "../i18n/pt-BR";
import { duration } from "../lib/format";

type Row = {
  media_id: string;
  path: string;
  duration_ms: number;
  job_id: string | null;
  state: string | null;
  blockers_open: number;
  warnings_open: number;
  last_error_code: string | null;
};
type Course = {
  course_id: string;
  title: string;
  total_duration_ms: number;
  counts: Record<string, number>;
  rows: Row[];
  problems: { code: string; detail: string; job_id: string }[];
};

export function CourseDetail() {
  const { courseId = "" } = useParams();
  const course = useQuery({ queryKey: ["course", courseId], queryFn: () => api.get<Course>(`/courses/${courseId}`) });
  const c = course.data;
  return (
    <>
      <PageHeader title={c?.title ?? t.common.loading}>
        <Link to="/biblioteca" className="btn btn-secondary">
          <ChevronLeft aria-hidden="true" className="size-4" />
          {t.course.back}
        </Link>
        <Link to={`/novo?course=${encodeURIComponent(courseId)}`} className="btn btn-primary">
          {t.course.createJobs}
        </Link>
      </PageHeader>
      {course.error ? (
        <div className="px-8 py-6">
          <ErrorBox error={course.error} onRetry={() => void course.refetch()} />
        </div>
      ) : c ? (
        <div className="space-y-8 px-8 py-6">
          <p className="figures flex flex-wrap gap-x-5 gap-y-1 text-sm text-ink-2">
            <span>{duration(c.total_duration_ms)}</span>
            {Object.entries(c.counts)
              .filter(([, n]) => n > 0)
              .map(([k, n]) => (
                <span key={k} className="text-ink">
                  {t.course.counts[k]?.(n) ?? `${n} ${k}`}
                </span>
              ))}
          </p>
          {c.problems.length > 0 && (
            <Section title={t.course.problems}>
              <ul>
                {c.problems.map((p, i) => (
                  <li key={i} className="flex items-start gap-2 border-b border-rule py-1.5 text-sm">
                    <TriangleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-warn" />
                    <span>
                      <strong>{p.code}</strong> {p.detail}
                    </span>
                  </li>
                ))}
              </ul>
            </Section>
          )}
          <Section title={t.course.lessons}>
            <table className="w-full border-collapse text-left">
              <tbody>
                {c.rows.map((r, i) => (
                  <tr key={r.media_id} className="border-b border-rule hover:bg-paper-2/50">
                    <td className="figures w-10 py-2 pr-2 text-right text-ink-3">{i + 1}</td>
                    <td className="w-full max-w-0 py-2 pr-4">
                      <span className="block truncate font-semibold" title={r.path}>
                        {r.path}
                      </span>
                    </td>
                    <td className="figures py-2 pr-6 text-right whitespace-nowrap text-ink-2">{duration(r.duration_ms)}</td>
                    <td className="py-2 pr-4 whitespace-nowrap">
                      {r.state && r.job_id ? (
                        <Link to={`/fila/${r.job_id}`} className="hover:underline">
                          <StatusBadge state={r.state} />
                        </Link>
                      ) : (
                        <span className="text-sm text-ink-3">{t.course.noJob}</span>
                      )}
                    </td>
                    <td className="py-2 text-right whitespace-nowrap">
                      {!r.job_id && (
                        <Link to={`/novo?media=${encodeURIComponent(r.media_id)}`} className="text-sm font-semibold text-carbon hover:underline">
                          {t.nav.newJob}
                        </Link>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      ) : (
        <p className="px-8 py-6 text-ink-2">{t.common.loading}</p>
      )}
    </>
  );
}
