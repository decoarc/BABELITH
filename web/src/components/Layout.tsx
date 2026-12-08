import { FilePlus2, Library, ListOrdered, PanelsTopLeft, type LucideIcon } from "lucide-react";
import { NavLink, Outlet } from "react-router";
import { t } from "../i18n/pt-BR";
import { WorkerPanel } from "./WorkerPanel";

const NAV: { to: string; label: string; icon: LucideIcon; end?: boolean }[] = [
  { to: "/", label: t.nav.dashboard, icon: PanelsTopLeft, end: true },
  { to: "/biblioteca", label: t.nav.library, icon: Library },
  { to: "/novo", label: t.nav.newJob, icon: FilePlus2 },
  { to: "/fila", label: t.nav.queue, icon: ListOrdered },
];

/** Desktop shell with a compact rail at narrow window widths. */
export function Layout() {
  return (
    <div className="flex min-h-screen bg-paper">
      <aside className="sticky top-0 flex h-screen w-16 shrink-0 flex-col border-r border-rule bg-[#101923] min-[900px]:w-56">
        <div className="flex h-16 items-center gap-2.5 border-b border-rule px-4 min-[900px]:px-5">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-sm bg-canary text-sm font-bold text-canary-ink" aria-hidden="true">B</span>
          <span className="sr-only text-sm font-semibold tracking-[0.06em] text-ink min-[900px]:not-sr-only">{t.app.name}</span>
        </div>
        <nav aria-label={t.app.mainNav} className="flex-1 px-2 pt-3 min-[900px]:px-3">
          <ul className="space-y-0.5">
            {NAV.map(({ to, label, icon: Icon, end }) => (
              <li key={to}>
                <NavLink
                  to={to}
                  end={end}
                  title={label}
                  className={({ isActive }) =>
                    `flex h-9 items-center gap-3 rounded-sm px-3 text-sm font-medium transition-colors duration-150 ${
                      isActive
                        ? "bg-paper-2 text-ink [&>svg]:text-carbon"
                        : "text-ink-2 hover:bg-paper-2/60 hover:text-ink"
                    }`
                  }
                >
                  <Icon aria-hidden="true" className="size-4 shrink-0" strokeWidth={2} />
                  <span className="sr-only min-[900px]:not-sr-only">{label}</span>
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <WorkerPanel />
      </aside>
      <main className="min-w-0 flex-1 bg-paper">
        <Outlet />
      </main>
    </div>
  );
}

/** Title block of a sheet: the heading and its actions, ruled underneath. */
export function PageHeader({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <header className="flex min-h-16 flex-wrap items-center justify-between gap-4 border-b border-rule px-8 py-3">
      <h1 className="min-w-0 truncate text-xl font-semibold tracking-[-0.015em] text-ink" title={title}>
        {title}
      </h1>
      {children && <div className="flex items-center gap-2">{children}</div>}
    </header>
  );
}
