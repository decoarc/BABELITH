import type { ReactNode } from "react";

/** A ruled region of the sheet: printed label on the rule, content below. No box. */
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
    <section aria-labelledby={id} className={`border-t border-rule-2 pt-3 ${className}`}>
      <div className="mb-3 flex min-h-6 items-center justify-between gap-3">
        <h2 id={id} className="form-label">
          {title}
        </h2>
        {aside}
      </div>
      {children}
    </section>
  );
}
