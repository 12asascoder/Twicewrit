import s from "@/app/entry.module.css";

export const Layers = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 36 36" className={className} aria-hidden="true"><path d="M18 2 36 12 18 22 0 12ZM4 18l14 8 14-8 4 3-18 10L0 21ZM4 26l14 8 14-8 4 3-18 10L0 29Z" /></svg>
);
export const Brand = () => <span className={s.brand}><Layers />Twicewrit</span>;

/** The layered stack from the design: glass top with a check badge, blue middle, pale base. */
const Plate = ({ y, side, face }: { y: number; side: string; face: string }) => (
  <g transform={`translate(0 ${y})`}>
    <rect x="-85" y="-85" width="170" height="170" rx="30" transform="translate(8 6) scale(1 .5) rotate(45)" fill={side} />
    <rect x="-85" y="-85" width="170" height="170" rx="30" transform="scale(1 .5) rotate(45)" fill={`url(#${face})`} />
  </g>
);
export const Stack = () => (
  <svg viewBox="-150 -110 300 260" className={s.stack} role="img" aria-label="Three verification layers">
    <defs>
      <linearGradient id="pale" x1="0" x2="1"><stop stopColor="#ffffff" /><stop offset="1" stopColor="#dfe3ea" /></linearGradient>
      <linearGradient id="blue" x1="0" x2="1"><stop stopColor="#a6c6f8" /><stop offset="1" stopColor="#4f7fdd" /></linearGradient>
      <linearGradient id="glass" x1="0" x2="1"><stop stopColor="#ffffff" stopOpacity=".97" /><stop offset="1" stopColor="#ffffff" stopOpacity=".8" /></linearGradient>
    </defs>
    <Plate y={70} side="#b9c0cd" face="pale" />
    <Plate y={18} side="#2e5cb0" face="blue" />
    <Plate y={-38} side="#aab6ce" face="glass" />
    <path d="M-42-52 10-64 44-48 36-30H-6Z" fill="#2f6fdb" stroke="#2f6fdb" strokeWidth="6" strokeLinejoin="round" />
    <path d="M6-55l6 16h-22" fill="none" stroke="#fff" strokeWidth="7" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);
