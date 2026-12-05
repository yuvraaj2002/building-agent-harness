export function BrandMark({ size = 22, className }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
      focusable="false"
      className={className}
    >
      <path d="M16 3.5 28 10l-12 6.5L4 10 16 3.5Z" fill="var(--teal)" fillOpacity="0.9" />
      <path d="M4 15.5 16 22l12-6.5" stroke="var(--teal)" strokeOpacity="0.62" strokeWidth="1.7" strokeLinejoin="round" />
      <path d="M4 21 16 27.5 28 21" stroke="var(--teal)" strokeOpacity="0.34" strokeWidth="1.7" strokeLinejoin="round" />
      <circle cx="16" cy="10" r="2.1" fill="var(--copper)" />
    </svg>
  )
}
