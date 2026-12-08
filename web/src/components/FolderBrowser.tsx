import { useQuery } from "@tanstack/react-query";
import { ArrowUp, Film, Folder } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { t } from "../i18n/pt-BR";
import { bytes } from "../lib/format";
import { ErrorBox } from "./ErrorBox";

type Browse = { rel: string; dirs: string[]; media: { name: string; size: number }[] };

/** Joins only names the server listed; going up drops the last segment. No "..", ever. */
export function join(rel: string, name: string): string {
  return rel ? `${rel}/${name}` : name;
}
export function up(rel: string): string {
  const parts = rel.split("/").filter(Boolean);
  parts.pop();
  return parts.join("/");
}

export function FolderBrowser({ rootIndex, onPick }: { rootIndex: number; onPick: (rel: string) => void }) {
  const [rel, setRel] = useState("");
  const listing = useQuery({
    queryKey: ["browse", rootIndex, rel],
    queryFn: () => api.get<Browse>(`/import-roots/${rootIndex}/browse`, { rel }),
  });
  const go = (next: string) => {
    setRel(next);
    onPick(next);
  };
  const crumbs = rel ? rel.split("/") : [];
  const data = listing.data;
  return (
    <div>
      <div className="flex items-center gap-2 border-b border-rule-2 pb-2">
        <button type="button" className="btn btn-secondary px-2" disabled={!rel} onClick={() => go(up(rel))}>
          <ArrowUp aria-hidden="true" className="size-4" />
          <span className="sr-only">{t.library.up}</span>
        </button>
        <nav aria-label={t.library.browse} className="figures min-w-0 truncate text-sm">
          <button type="button" className="text-ink-2 hover:text-carbon hover:underline" onClick={() => go("")}>
            {t.library.rootLabel}
          </button>
          {crumbs.map((c, i) => (
            <span key={i}>
              <span className="px-1 text-ink-3">/</span>
              <button
                type="button"
                className="hover:text-carbon hover:underline"
                onClick={() => go(crumbs.slice(0, i + 1).join("/"))}
              >
                {c}
              </button>
            </span>
          ))}
        </nav>
      </div>
      {listing.error ? (
        <div className="mt-2">
          <ErrorBox error={listing.error} onRetry={() => void listing.refetch()} />
        </div>
      ) : !data ? (
        <p className="py-3 text-ink-2">{t.common.loading}</p>
      ) : data.dirs.length + data.media.length === 0 ? (
        <p className="py-3 text-ink-2">{t.library.emptyFolder}</p>
      ) : (
        <ul className="max-h-80 overflow-y-auto">
          {data.dirs.map((d) => (
            <li key={`d:${d}`} className="border-b border-rule">
              <button
                type="button"
                className="flex h-8 w-full items-center gap-2 px-1 text-left font-semibold hover:bg-paper-2/50"
                onClick={() => go(join(rel, d))}
              >
                <Folder aria-hidden="true" className="size-4 shrink-0 text-ink-2" />
                <span className="truncate">{d}</span>
              </button>
            </li>
          ))}
          {data.media.map((m) => (
            <li key={`m:${m.name}`} className="flex h-8 items-center gap-2 border-b border-rule px-1 text-sm">
              <Film aria-hidden="true" className="size-4 shrink-0 text-ink-3" />
              <span className="min-w-0 flex-1 truncate">{m.name}</span>
              <span className="figures text-xs text-ink-2">{bytes(m.size)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
