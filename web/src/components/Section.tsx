import type { ReactNode } from "react";

/** A work area: a heading on a hairline rule, then its content. Flat, no container chrome. */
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
    <section aria-labelledby={id} className={className}>
      <div className="mb-3 flex min-h-8 items-end justify-between gap-3 border-b border-rule pb-2">
        <h2 id={id} className="text-sm font-semibold text-ink">
          {title}
        </h2>
        {aside}
      </div>
      {children}
    </section>
  );
}
