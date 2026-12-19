import type { ButtonHTMLAttributes } from "react";

type Props = ButtonHTMLAttributes<HTMLButtonElement> & {
  /** One primary button per screen (DESIGN.md). */
  kind?: "primary" | "secondary" | "quiet";
  /** What the button says while it is working. It keeps its width. */
  busy?: string | false;
  size?: "regular" | "large";
};

const KIND = {
  primary: "bg-accent text-accent-foreground hover:brightness-95",
  secondary: "border border-border bg-surface text-foreground hover:border-muted",
  quiet: "text-accent-text underline underline-offset-4 hover:no-underline",
};

export function Button({ kind = "secondary", busy = false, size = "regular", children, className = "", ...rest }: Props) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || Boolean(busy)}
      aria-busy={Boolean(busy)}
      className={`inline-grid place-items-center rounded-control font-medium transition-transform duration-100 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-60 ${
        kind === "quiet" ? "" : size === "large" ? "h-11 px-6 text-base" : "h-11 px-4 text-sm sm:h-9"
      } ${KIND[kind]} ${className}`}
    >
      {/* Both labels sit in one grid cell, so the width never changes. */}
      <span className={`col-start-1 row-start-1 ${busy ? "invisible" : ""}`}>{children}</span>
      {busy ? <span className="col-start-1 row-start-1">{busy}</span> : null}
    </button>
  );
}
