import type { ReactNode } from "react";

/** A titled region of the sandbox screen. Its body scrolls, the title stays. */
export function Panel({ title, aside, children, className = "" }: { title: string; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`flex min-h-0 min-w-0 flex-col rounded-panel border border-border bg-surface ${className}`}>
      <header className="flex h-10 shrink-0 items-center justify-between gap-4 border-b border-border px-4">
        <h2 className="text-sm">{title}</h2>
        {aside ? <span className="text-xs text-muted">{aside}</span> : null}
      </header>
      <div className="relative min-h-0 flex-1 overflow-y-auto">{children}</div>
    </section>
  );
}

/** Grey rows of the real height, so nothing jumps when the list arrives. */
export function Rows({ count }: { count: number }) {
  return (
    <ul aria-hidden="true">
      {Array.from({ length: count }, (_, row) => (
        <li key={row} className="flex h-10 items-center border-b border-border px-4 last:border-b-0">
          <span className="h-3 w-2/3 rounded-control bg-bubble" />
        </li>
      ))}
    </ul>
  );
}
