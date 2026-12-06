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
        <div className="flex items-center gap-3 px-3 pt-5 pb-8 min-[900px]:px-4">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-canary text-lg font-bold text-canary-ink" aria-hidden="true">B</span>
          <span className="sr-only text-sm font-bold tracking-[0.14em] text-ink min-[900px]:not-sr-only">{t.app.name}</span>
        </div>
        <nav aria-label={t.app.mainNav} className="flex-1 px-2 min-[900px]:px-3">
          <ul className="space-y-1">
            {NAV.map(({ to, label, icon: Icon, end }) => (
              <li key={to}>
                <NavLink
                  to={to}
                  end={end}
                  title={label}
                  className={({ isActive }) =>
                    `flex h-10 items-center gap-3 rounded-lg px-3 font-semibold transition-colors duration-150 ${
                      isActive
                        ? "bg-paper-2 text-ink"
                        : "text-ink-2 hover:bg-paper-2/70 hover:text-ink"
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
    <header className="flex min-h-20 flex-wrap items-end justify-between gap-4 border-b border-rule bg-[#172430] px-8 pt-6 pb-4">
      <h1 className="text-2xl font-semibold tracking-[-0.025em] text-ink">{title}</h1>
      {children && <div className="flex items-center gap-2">{children}</div>}
    </header>
  );
}
