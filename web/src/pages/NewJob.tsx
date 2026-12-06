import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowUpRight, CircleCheck, CircleMinus, CircleX, FolderOpen, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api/client";
import { ErrorBox } from "../components/ErrorBox";
import { PageHeader } from "../components/Layout";
import { Section } from "../components/Section";
import { VideoPicker } from "../components/VideoPicker";
import { t } from "../i18n/pt-BR";

type Mode = "subtitles" | "audio" | "full";
type Profile = {
  name: string;
  modes: Mode[];
  missing: { stage: string; engine_id: string; message: string }[];
};
type Voice = { id: string; label: string; locale: string; calibrated: boolean };
type CreateItem = {
  media_id: string;
  status: "created" | "existing" | "failed";
  job_id: string | null;
  error_code: string | null;
  message: string | null;
};

const MODES: Mode[] = ["subtitles", "audio", "full"];
const SOURCES = ["en", "zh-CN"];
const ICON = { created: CircleCheck, existing: CircleMinus, failed: CircleX } as const;
const TONE = { created: "text-ok", existing: "text-ink-2", failed: "text-pencil" } as const;

function Field({ label, htmlFor, children }: { label: string; htmlFor?: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[10rem_minmax(0,1fr)] items-start gap-4 border-b border-rule py-3">
      <label htmlFor={htmlFor} className="form-label pt-2">
        {label}
      </label>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

export function NewJob() {
  const [params] = useSearchParams();
  const courseId = params.get("course");
  const [pickedMediaId, setPickedMediaId] = useState<string | null>(null);
  const mediaId = courseId ? null : pickedMediaId ?? params.get("media");
  const [source, setSource] = useState("en");
  const [mode, setMode] = useState<Mode>("subtitles");
  const [profileName, setProfileName] = useState<string | null>(null);
  const [voice, setVoice] = useState<string>("");
  const [glossary, setGlossary] = useState<string>("");
  const [priority, setPriority] = useState("0");

  const course = useQuery({
    queryKey: ["course", courseId],
    queryFn: () => api.get<{ title: string }>(`/courses/${courseId}`),
    enabled: courseId !== null,
  });
  const media = useQuery({
    queryKey: ["media", mediaId],
    queryFn: () => api.get<{ name: string; course_id: string | null }>(`/media/${mediaId}`),
    enabled: mediaId !== null,
  });
  const profiles = useQuery({ queryKey: ["profiles"], queryFn: () => api.get<Profile[]>("/profiles") });
  const voices = useQuery({ queryKey: ["voices"], queryFn: () => api.get<Voice[]>("/voices") });
  const glossaries = useQuery({ queryKey: ["glossaries"], queryFn: () => api.get<string[]>("/glossaries") });

  const list = profiles.data ?? [];
  const profile = list.find((p) => p.name === profileName) ?? list[0];
  const dub = mode !== "subtitles";
  const voiceList = voices.data ?? [];
  const n = Number(priority);
  const priorityOk = Number.isInteger(n) && n >= -100 && n <= 100;
  const modeOk = profile ? profile.modes.includes(mode) : false;
  const target = courseId ?? mediaId;

  const create = useMutation({
    mutationFn: () =>
      api.post<{ items: CreateItem[] }>("/jobs", {
        course_id: courseId,
        media_id: mediaId,
        source_locale: source,
        target_locale: "pt-BR",
        mode,
        profile: profile?.name,
        voice_id: dub ? voice || null : null,
        glossary_id: glossary || null,
        priority: n,
      }),
  });
  const canCreate = !!target && !!profile && modeOk && priorityOk && !create.isPending;
  const queueLink = courseId
    ? `/fila?course=${encodeURIComponent(courseId)}`
    : media.data?.course_id
      ? `/fila?course=${encodeURIComponent(media.data.course_id)}`
      : "/fila";

  const lookup = course.error ?? media.error ?? profiles.error;
  return (
    <>
      <PageHeader title={t.nav.newJob} />
      <div className="max-w-4xl px-8 py-6">
        {!courseId && <VideoPicker onSelect={setPickedMediaId} />}
        {!target ? (
          <div className="flex items-center gap-4 rounded-xl border border-rule bg-paper-2 p-5">
            <div className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-paper text-carbon">
              <FolderOpen aria-hidden="true" className="size-5" />
            </div>
            <Link to="/biblioteca" className="flex min-w-0 flex-1 items-center justify-between gap-4 text-sm font-semibold text-ink hover:text-carbon">
              {t.newJob.libraryAlternative}
              <ArrowUpRight aria-hidden="true" className="size-4 shrink-0" />
            </Link>
          </div>
        ) : (
          <form
            className="rounded-2xl border border-rule bg-paper-2 p-6"
            onSubmit={(e) => {
              e.preventDefault();
              if (canCreate) create.mutate();
            }}
          >
            <p className="mb-4 flex items-baseline gap-2">
              <span className="form-label">{courseId ? t.newJob.courseLabel : t.newJob.mediaLabel}</span>
              <span className="text-lg font-semibold">
                {(courseId ? course.data?.title : media.data?.name) ?? t.common.loading}
              </span>
            </p>
            {lookup != null && <ErrorBox error={lookup} />}
            <div className="border-t border-rule-2">
              <Field label={t.newJob.source} htmlFor="nj-source">
                <select id="nj-source" className="field" value={source} onChange={(e) => setSource(e.target.value)}>
                  {SOURCES.map((s) => (
                    <option key={s} value={s}>
                      {t.newJob.sources[s]} ({s})
                    </option>
                  ))}
                </select>
              </Field>
              <Field label={t.newJob.targetLang}>
                <p className="pt-1.5">{t.newJob.targetFixed} (pt-BR)</p>
              </Field>
              <Field label={t.newJob.mode}>
                <fieldset className="flex flex-wrap gap-x-5 gap-y-2 pt-1.5">
                  <legend className="sr-only">{t.newJob.mode}</legend>
                  {MODES.map((m) => (
                    <label key={m} className="flex items-center gap-2">
                      <input type="radio" name="mode" value={m} checked={mode === m} onChange={() => setMode(m)} />
                      {t.mode[m]}
                    </label>
                  ))}
                </fieldset>
              </Field>
              <Field label={t.newJob.profile} htmlFor="nj-profile">
                <select
                  id="nj-profile"
                  className="field"
                  value={profile?.name ?? ""}
                  onChange={(e) => setProfileName(e.target.value)}
                >
                  {list.map((p) => (
                    <option key={p.name} value={p.name}>
                      {p.name}
                    </option>
                  ))}
                </select>
                {profile && profile.missing.length > 0 && (
                  <div role="status" className="mt-2 text-sm text-ink">
                    <p className="flex items-center gap-1.5 font-semibold text-pencil">
                      <TriangleAlert aria-hidden="true" className="size-4" />
                      {t.newJob.missing}
                    </p>
                    <ul className="mt-1 list-disc pl-6">
                      {profile.missing.map((m) => (
                        <li key={`${m.stage}:${m.engine_id}`}>
                          <span className="font-semibold">{m.engine_id}</span> ({t.stage[m.stage] ?? m.stage}):{" "}
                          <span className="text-ink-2">{m.message}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {profile && !modeOk && <p className="mt-1 text-sm text-ink-2">{t.newJob.modeUnavailable}</p>}
              </Field>
              {dub && (
                <Field label={t.newJob.voice} htmlFor="nj-voice">
                  <select id="nj-voice" className="field" value={voice} onChange={(e) => setVoice(e.target.value)}>
                    <option value="">{t.newJob.voiceDefault}</option>
                    {voiceList.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.label} · {v.locale}
                          {v.calibrated ? "" : ` (${t.newJob.uncalibrated})`}
                        </option>
                    ))}
                  </select>
                </Field>
              )}
              <Field label={t.newJob.glossary} htmlFor="nj-glossary">
                <select id="nj-glossary" className="field" value={glossary} onChange={(e) => setGlossary(e.target.value)}>
                  <option value="">{t.newJob.glossaryDefault}</option>
                  <option value="none">{t.newJob.glossaryNone}</option>
                  {(glossaries.data ?? []).map((g) => (
                    <option key={g} value={g}>
                      {g}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label={t.newJob.priority} htmlFor="nj-priority">
                <input
                  id="nj-priority"
                  type="number"
                  min={-100}
                  max={100}
                  className="field figures w-24 text-right"
                  value={priority}
                  aria-invalid={!priorityOk}
                  title={t.queue.priorityHint}
                  onChange={(e) => setPriority(e.target.value)}
                />
              </Field>
            </div>
            <div className="mt-5">
              <button type="submit" className="btn btn-primary" disabled={!canCreate}>
                {create.isPending ? t.newJob.creating : t.newJob.create}
              </button>
            </div>
          </form>
        )}
        {create.error != null && (
          <div className="mt-4">
            <ErrorBox error={create.error} onRetry={() => create.mutate()} />
          </div>
        )}
        {create.data && (
          <Section title={t.newJob.result} className="mt-8">
            <ul aria-live="polite">
              {create.data.items.map((i) => {
                const Icon = ICON[i.status];
                return (
                  <li key={i.media_id} className="flex items-start gap-2 border-b border-rule py-1.5 text-sm">
                    <Icon aria-hidden="true" className={`mt-0.5 size-4 shrink-0 ${TONE[i.status]}`} />
                    <span className="figures min-w-0 flex-1 truncate text-ink-2">{i.media_id}</span>
                    <span className={`font-semibold ${TONE[i.status]}`}>{t.newJob.status[i.status]}</span>
                    {i.status === "failed" && (
                      <span className="text-ink-2">
                        {i.error_code}: {i.message}
                      </span>
                    )}
                  </li>
                );
              })}
            </ul>
            <Link to={queueLink} className="btn btn-secondary mt-4">
              {t.newJob.toQueue}
            </Link>
          </Section>
        )}
      </div>
    </>
  );
}
