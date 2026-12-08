import { Check, X } from "lucide-react";
import type { Stage } from "../api/types";
import { t } from "../i18n/pt-BR";

/** The pipeline as one strip of frames, in order; mark, count and accessible word carry each state. */
export function StageTakes({ stages }: { stages: Stage[] }) {
  return (
    <ol className="grid grid-cols-3 gap-px overflow-hidden rounded-sm border border-rule bg-rule sm:grid-cols-6 2xl:grid-cols-12">
      {stages.map((s, index) => {
        const complete = s.total > 0 && s.done === s.total;
        const failed = s.failed > 0;
        const running = s.running > 0;
        const started = s.done > 0 || running;
        const status = failed
          ? t.detail.take.failed(s.failed)
          : complete
            ? t.detail.take.done
            : running
              ? t.detail.take.running(s.running)
              : started
                ? t.progress.tasks(s.done, s.total)
                : t.detail.take.empty;
        const label = t.stage[s.stage] ?? s.stage;
        // Marks only what is moving or wrong: running in teal, failure in coral; finished frames stay quiet.
        const mark = failed ? "bg-pencil" : running ? "bg-ok" : "";
        return (
          <li
            key={s.stage}
            className={`relative min-w-0 px-3 pt-3 pb-2.5 ${failed ? "bg-pencil-wash" : "bg-paper"}`}
            aria-label={`${label}: ${status}`}
            title={`${label}: ${status}`}
          >
            {mark && <span aria-hidden="true" className={`absolute inset-x-0 top-0 h-0.5 ${mark}`} />}
            <div aria-hidden="true" className="figures flex h-5 items-center justify-between gap-1 text-xs">
              <span className="text-ink-3">{String(index + 1).padStart(2, "0")}</span>
              {failed ? (
                <X className="size-3.5 text-pencil" strokeWidth={2.5} />
              ) : complete ? (
                <Check className="size-3.5 text-ok" strokeWidth={2.5} />
              ) : started ? (
                <span className="font-semibold text-ink">{`${s.done}/${s.total}`}</span>
              ) : null}
            </div>
            <span className={`mt-1 block truncate text-sm ${started || complete ? "text-ink" : "text-ink-3"}`}>
              {label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}
