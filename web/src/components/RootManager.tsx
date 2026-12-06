import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderOpen, FolderX } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { t } from "../i18n/pt-BR";
import { useDesktopReady } from "../lib/desktop";
import { ErrorBox } from "./ErrorBox";

export type Root = { index: number; path: string; exists: boolean };

/** Folders the server may read; the browser never reaches outside them (ADR 0009 §9). */
export function RootManager({
  selected,
  onSelect,
}: {
  selected: number | null;
  onSelect: (index: number | null) => void;
}) {
  const qc = useQueryClient();
  const desktopReady = useDesktopReady();
  const [path, setPath] = useState("");
  const [dialogError, setDialogError] = useState<Error | null>(null);
  const roots = useQuery({ queryKey: ["import-roots"], queryFn: () => api.get<Root[]>("/import-roots") });
  const add = useMutation({
    mutationFn: (p: string) => api.post<Root[]>("/import-roots", { path: p }),
    onSuccess: (list) => {
      qc.setQueryData(["import-roots"], list);
      setPath("");
      const last = list[list.length - 1];
      if (last) onSelect(last.index);
    },
  });
  const remove = useMutation({
    mutationFn: (index: number) => api.del<Root[]>(`/import-roots/${index}`),
    onSuccess: (list) => {
      qc.setQueryData(["import-roots"], list);
      onSelect(null);
    },
  });
  const list = roots.data ?? [];
  return (
    <div>
      {roots.error ? (
        <ErrorBox error={roots.error} onRetry={() => void roots.refetch()} />
      ) : list.length === 0 ? (
        <p className="mb-3 text-ink-2">{roots.isLoading ? t.common.loading : t.library.noRoots}</p>
      ) : (
        <ul className="mb-3">
          {list.map((r) => (
            <li key={r.index} className="flex items-center gap-3 border-b border-rule py-1.5">
              <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                <input
                  type="radio"
                  name="import-root"
                  checked={selected === r.index}
                  disabled={!r.exists}
                  onChange={() => onSelect(r.index)}
                />
                <span className="truncate font-semibold" title={r.path}>
                  {r.path}
                </span>
                {!r.exists && (
                  <span className="inline-flex shrink-0 items-center gap-1 text-xs font-semibold text-pencil">
                    <FolderX aria-hidden="true" className="size-3.5" />
                    {t.library.rootMissing}
                  </span>
                )}
              </label>
              <button
                type="button"
                className="btn btn-danger"
                disabled={remove.isPending}
                onClick={() => remove.mutate(r.index)}
              >
                {t.library.removeRoot}
              </button>
            </li>
          ))}
        </ul>
      )}
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (path.trim()) add.mutate(path.trim());
        }}
      >
        <label className="flex min-w-72 flex-1 flex-col gap-1">
          <span className="form-label">{t.library.rootPath}</span>
          <input
            className="field"
            value={path}
            placeholder={t.library.rootPlaceholder}
            spellCheck={false}
            aria-invalid={add.isError}
            onChange={(e) => setPath(e.target.value)}
          />
        </label>
        <button type="submit" className="btn btn-secondary" disabled={!path.trim() || add.isPending}>
          {t.library.addRoot}
        </button>
        {desktopReady && (
          <button
            type="button"
            className="btn btn-secondary"
            disabled={add.isPending}
            onClick={async () => {
              try {
                setDialogError(null);
                const selected = await window.pywebview?.api.choose_folder();
                if (selected) add.mutate(selected);
              } catch (error) {
                setDialogError(error instanceof Error ? error : new Error(t.library.dialogFailed));
              }
            }}
          >
            <FolderOpen aria-hidden="true" className="size-4" />
            {t.library.browseFolder}
          </button>
        )}
      </form>
      {(add.error ?? remove.error ?? dialogError) != null && (
        <div className="mt-3">
          <ErrorBox error={add.error ?? remove.error ?? dialogError} />
        </div>
      )}
    </div>
  );
}
