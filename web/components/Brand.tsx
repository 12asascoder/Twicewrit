import s from "@/app/entry.module.css";

export const Layers = ({ className }: { className?: string }) => (
  <svg viewBox="0 0 36 36" className={className} aria-hidden="true"><path d="M18 2 36 12 18 22 0 12ZM4 18l14 8 14-8 4 3-18 10L0 21ZM4 26l14 8 14-8 4 3-18 10L0 29Z" /></svg>
);
export const Brand = () => <span className={s.brand}><Layers />Twicewrit</span>;
