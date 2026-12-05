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

/** The shell: canary rail (wordmark, navigation, worker) beside the white sheet. Below 1280 px
 * (a 1920 screen at 150 % scaling) the rail folds to its icons so the sheet keeps its columns. */
export function Layout() {
  return (
    <div className="flex min-h-screen bg-paper">
      <aside className="sticky top-0 flex h-screen w-14 shrink-0 flex-col xl:w-56 border-r border-canary-2 bg-canary">
        <div className="px-4 pt-5 pb-4">
          <span className="text-base font-bold tracking-[0.18em] text-ink" title={t.app.name}>
            <span className="xl:hidden" aria-hidden="true">B</span>
            <span className="sr-only xl:not-sr-only">{t.app.name}</span>
          </span>
        </div>
        <nav aria-label={t.app.mainNav} className="flex-1 px-2">
          <ul className="space-y-0.5">
            {NAV.map(({ to, label, icon: Icon, end }) => (
              <li key={to}>
                <NavLink
                  to={to}
                  end={end}
                  title={label}
                  className={({ isActive }) =>
                    `flex h-9 items-center gap-2.5 rounded-sm px-2.5 font-semibold transition-colors duration-150 ${
                      isActive
                        ? "bg-paper text-ink"
                        : "text-canary-ink hover:bg-canary-2/60 hover:text-ink"
                    }`
                  }
                >
                  <Icon aria-hidden="true" className="size-4 shrink-0" strokeWidth={2} />
                  <span className="sr-only xl:not-sr-only">{label}</span>
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <WorkerPanel />
      </aside>
      <main className="min-w-0 flex-1">
        <Outlet />
      </main>
    </div>
  );
}

/** Title block of a sheet: the heading and its actions, ruled underneath. */
export function PageHeader({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <header className="flex min-h-16 flex-wrap items-end justify-between gap-4 border-b border-rule-2 px-8 pt-6 pb-3">
      <h1 className="text-2xl font-semibold text-ink">{title}</h1>
      {children && <div className="flex items-center gap-2">{children}</div>}
    </header>
  );
}
