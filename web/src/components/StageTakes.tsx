import { Check, X } from "lucide-react";
import type { Stage } from "../api/types";
import { t } from "../i18n/pt-BR";

/**
 * The cue sheet's take boxes: one column per stage, each box empty, counting, ticked or struck.
 * State is in the glyph and the words, not only the colour.
 */
export function StageTakes({ stages }: { stages: Stage[] }) {
  return (
    <ol
      className="grid gap-x-1 gap-y-3"
      style={{ gridTemplateColumns: `repeat(${stages.length}, minmax(0, 1fr))` }}
    >
      {stages.map((s) => {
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
          <li key={s.stage} className="min-w-0" aria-label={`${label}: ${status}`} title={status}>
            <div className="form-label truncate">{label}</div>
            <div
              aria-hidden="true"
              className={`mt-1 flex h-9 items-center justify-center border text-sm font-semibold figures ${
                failed
                  ? "border-pencil bg-pencil-wash text-pencil"
                  : complete
                    ? "border-ink bg-paper text-ink"
                    : s.running > 0
                      ? "border-carbon bg-carbon-wash text-carbon"
                      : started
                        ? "border-ink-3 text-ink"
                        : "border-dashed border-rule-2 text-ink-3"
              }`}
            >
              {failed ? (
                <X className="size-4" strokeWidth={2.5} />
              ) : complete ? (
                <Check className="size-4" strokeWidth={2.5} />
              ) : (
                `${s.done}/${s.total}`
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
