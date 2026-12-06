import type { ReactNode } from "react";

/** A work area with a clear heading and room for dense data or controls. */
export function Section({
  title,
  aside,
  children,
  className = "",
}: {
  title: string;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const id = `s-${title.replace(/\W+/g, "-").toLowerCase()}`;
  return (
    <section aria-labelledby={id} className={`rounded-2xl border border-rule bg-paper-2 p-5 ${className}`}>
      <div className="mb-4 flex min-h-7 items-center justify-between gap-3">
        <h2 id={id} className="text-sm font-semibold text-ink">
          {title}
        </h2>
        {aside}
      </div>
      {children}
    </section>
  );
}
