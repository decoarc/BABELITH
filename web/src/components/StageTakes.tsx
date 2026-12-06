import { Check, X } from "lucide-react";
import type { Stage } from "../api/types";
import { t } from "../i18n/pt-BR";

/** A compact sequence of frames; icon, count and accessible word carry each state. */
export function StageTakes({ stages }: { stages: Stage[] }) {
  return (
    <ol className="grid grid-cols-3 gap-2 sm:grid-cols-6 2xl:grid-cols-12">
      {stages.map((s, index) => {
        const complete = s.total > 0 && s.done === s.total;
        const failed = s.failed > 0;
        const started = s.done > 0 || s.running > 0;
        const status = failed
          ? t.detail.take.failed(s.failed)
          : complete
            ? t.detail.take.done
            : s.running > 0
              ? t.detail.take.running(s.running)
              : started
                ? t.progress.tasks(s.done, s.total)
                : t.detail.take.empty;
        const label = t.stage[s.stage] ?? s.stage;
        return (
          <li
            key={s.stage}
            className={`min-w-0 rounded-lg border px-3 py-2.5 ${
              failed
                ? "border-pencil/50 bg-pencil-wash"
                : s.running > 0
                  ? "border-ok/60 bg-ok/10"
                  : complete
                    ? "border-rule bg-paper"
                    : "border-dashed border-rule-2 bg-paper"
            }`}
            aria-label={`${label}: ${status}`}
            title={`${label}: ${status}`}
          >
            <div
              aria-hidden="true"
              className={`figures flex h-7 items-start justify-between gap-1 text-sm font-semibold ${
                failed
                  ? "text-pencil"
                  : complete
                    ? "text-ok"
                    : s.running > 0
                      ? "text-ok"
                      : started
                        ? "text-ink"
                        : "text-ink-3"
              }`}
            >
              <span className="text-xs text-ink-3">{String(index + 1).padStart(2, "0")}</span>
              {failed ? (
                <X className="size-4" strokeWidth={2.5} />
              ) : complete ? (
                <Check className="size-4" strokeWidth={2.5} />
              ) : (
                `${s.done}/${s.total}`
              )}
            </div>
            <span className="block min-h-8 text-xs leading-4 text-ink-2">{label}</span>
          </li>
        );
      })}
    </ol>
  );
}
