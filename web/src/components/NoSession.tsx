import { KeyRound } from "lucide-react";
import { t } from "../i18n/pt-BR";

/** Shown on any 401: the cookie belongs to a server that no longer exists (Review Focus 3). */
export function NoSession() {
  return (
    <main className="grid min-h-screen place-items-center bg-paper px-6">
      <div className="max-w-md border-t-4 border-canary-2 pt-6">
        <span
          role="img"
          aria-label={t.app.name}
          className="flex size-7 items-center justify-center rounded-sm bg-canary text-sm font-bold text-canary-ink"
        >
          B
        </span>
        <h1 className="mt-5 flex items-start gap-3 text-2xl font-semibold text-balance text-ink">
          <KeyRound aria-hidden="true" className="mt-1 size-5 shrink-0 text-ink-2" />
          {t.session.expired}
        </h1>
        <p className="mt-3 text-ink-2">{t.session.why}</p>
      </div>
    </main>
  );
}
