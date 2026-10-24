import Link from "next/link";

/** A V that doubles as a check mark: "vouch" means to confirm. Keep in sync with app/icon.svg. */
export function LogoMark({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true">
      <rect width="64" height="64" rx="16" fill="#0f2a24" />
      <path d="M17 24 L30 43 L47 17" fill="none" stroke="#c9f26b" strokeWidth="7.5"
        strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export default function Logo({
  size = 32,
  className = "text-3xl",
  href = "/",
}: {
  size?: number;
  className?: string;
  href?: string;
}) {
  return (
    <Link href={href} className={`inline-flex items-center gap-2.5 font-serif ${className}`}>
      <LogoMark size={size} />
      Vouch AI
    </Link>
  );
}
