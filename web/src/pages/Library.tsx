import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { FolderBrowser } from "../components/FolderBrowser";
import { ImportPanel } from "../components/ImportPanel";
import { PageHeader } from "../components/Layout";
import { RootManager } from "../components/RootManager";
import { Section } from "../components/Section";
import { t } from "../i18n/pt-BR";
import { duration } from "../lib/format";

type Course = { id: string; title: string; media: number; jobs: number; duration_ms: number };
type Page<T> = { items: T[]; next_cursor: string | null };

export function Library() {
  const [query, setQuery] = useState("");
  const [root, setRoot] = useState<number | null>(null);
  const [rel, setRel] = useState("");
  const courses = useQuery({
    queryKey: ["courses", "all"],
    queryFn: () => api.get<Page<Course>>("/courses", { limit: 200 }),
  });
  const q = query.trim().toLocaleLowerCase("pt-BR");
  const all = courses.data?.items ?? [];
  const shown = q ? all.filter((c) => c.title.toLocaleLowerCase("pt-BR").includes(q)) : all;
  return (
    <>
      <PageHeader title={t.nav.library} />
      <div className="grid gap-x-12 gap-y-8 px-8 py-6 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Section
          title={t.library.courses}
          aside={
            <input
              type="search"
              aria-label={t.library.search}
              placeholder={t.library.search}
              className="field w-64"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          }
        >
          {courses.error ? (
            <ErrorBox error={courses.error} onRetry={() => void courses.refetch()} />
          ) : all.length === 0 ? (
            <p className="text-ink-2">{courses.isLoading ? t.common.loading : t.library.noCourses}</p>
          ) : shown.length === 0 ? (
            <p className="text-ink-2">{t.library.noMatch}</p>
          ) : (
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-rule">
                  <th className="form-label py-2 pr-4 font-semibold">{t.library.title}</th>
                  <th className="form-label py-2 pr-4 text-right font-semibold">{t.library.lessons}</th>
                  <th className="form-label py-2 pr-4 text-right font-semibold">{t.library.hours}</th>
                  <th className="form-label py-2 text-right font-semibold">{t.library.jobs}</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((c) => (
                  <tr key={c.id} className="border-b border-rule hover:bg-paper-2/50">
                    <td className="max-w-96 py-2 pr-4">
                      <Link to={`/biblioteca/${c.id}`} className="block truncate font-semibold hover:text-carbon hover:underline">
                        {c.title}
                      </Link>
                    </td>
                    <td className="figures py-2 pr-4 text-right">{c.media}</td>
                    <td className="figures py-2 pr-4 text-right">{duration(c.duration_ms)}</td>
                    <td className="figures py-2 text-right">{c.jobs}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Section>
        <div className="space-y-8">
          <Section title={t.library.roots}>
            <RootManager
              selected={root}
              onSelect={(i) => {
                setRoot(i);
                setRel("");
              }}
            />
          </Section>
          <Section title={t.library.importTitle}>
            {root === null ? (
              <p className="text-ink-2">{t.library.selectRoot}</p>
            ) : (
              <div className="space-y-4">
                <FolderBrowser key={root} rootIndex={root} onPick={setRel} />
                <ImportPanel key={`${root}:${rel}`} rootIndex={root} rel={rel} />
              </div>
            )}
          </Section>
        </div>
      </div>
    </>
  );
}
