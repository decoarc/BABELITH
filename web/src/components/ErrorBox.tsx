import { CircleX } from "lucide-react";
import { ApiError } from "../api/client";
import { t } from "../i18n/pt-BR";

function describe(error: unknown): { message: string; code: string | null; requestId: string | null } {
  if (error instanceof ApiError) {
    const message = error.code === "DB_BUSY" ? t.error.dbBusy : error.message;
    return { message, code: error.code, requestId: error.requestId };
  }
  return { message: error instanceof Error ? error.message : String(error), code: null, requestId: null };
}

/** The problem in words, the code and request id for the log, and the recovery action. */
export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { message, code, requestId } = describe(error);
  return (
    <div role="alert" className="flex items-start gap-3 border-y border-pencil/40 bg-pencil-wash px-4 py-3">
      <CircleX aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-pencil" strokeWidth={2.25} />
      <div className="min-w-0 flex-1">
        <p className="font-semibold text-ink">{message}</p>
        {(code || requestId) && (
          <p className="figures mt-0.5 text-xs text-ink-2">
            {[code, requestId ? t.error.request(requestId) : null].filter(Boolean).join(" · ")}
          </p>
        )}
      </div>
      {onRetry && (
        <button type="button" className="btn btn-secondary" onClick={onRetry}>
          {t.error.retry}
        </button>
      )}
    </div>
  );
}
