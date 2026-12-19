/** The mark: two linked rings on a flat lime square. Two people joined by a
 *  shift, one handing it over and the other picking it up. */
export function Logo({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true">
      <rect width="64" height="64" rx="14" fill="var(--accent)" />
      <g fill="none" stroke="var(--accent-foreground)" strokeWidth="5.5">
        <circle cx="25" cy="32" r="11" />
        <circle cx="39" cy="32" r="11" />
      </g>
    </svg>
  );
}

export function Wordmark() {
  return (
    <span className="flex items-center gap-2 text-lg font-semibold tracking-tight">
      <Logo />
      Kinshift
    </span>
  );
}
