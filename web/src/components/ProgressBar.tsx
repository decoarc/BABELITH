import { t } from "../i18n/pt-BR";

/** Honest progress: completed tasks over total tasks, unweighted; unknown total is indeterminate. */
export function ProgressBar({ done, total }: { done: number; total: number | null | undefined }) {
  const known = total !== null && total !== undefined;
  const pct = known && total > 0 ? Math.min(100, (done / total) * 100) : 0;
  const label = known ? t.progress.tasks(done, total) : t.progress.unknown;
  return (
    <div className="flex min-w-0 items-center gap-3">
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={known ? 0 : undefined}
        aria-valuemax={known ? total : undefined}
        aria-valuenow={known ? done : undefined}
        aria-busy={known ? undefined : true}
        title={t.progress.method}
        className="relative h-1.5 min-w-16 flex-1 overflow-hidden rounded-xs bg-rule"
      >
        {known ? (
          <div
            className="h-full bg-carbon transition-[width] duration-200 ease-out-expo"
            style={{ width: `${pct}%` }}
          />
        ) : (
          <div className="absolute inset-y-0 w-2/5 animate-[progress-sweep_1.6s_ease-in-out_infinite] bg-ink-3" />
        )}
      </div>
      <span className="figures w-[7.5rem] shrink-0 text-xs text-ink-2">{label}</span>
    </div>
  );
}
