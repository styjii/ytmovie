import type { ReactNode } from "react";

export function UrlForm({ url, onChange, onSubmit, busy, placeholder, label, children }: {
  url: string; onChange: (v: string) => void; onSubmit: () => void; busy: boolean;
  placeholder: string; label: string; children: ReactNode;
}) {
  return (
    <form className="join w-full" onSubmit={(e) => { e.preventDefault(); onSubmit(); }}>
      <input className="input join-item w-full" type="url" required value={url} onChange={(e) => onChange(e.target.value)}
        aria-label="Adresse de la vidéo" placeholder={placeholder} />
      <button className="btn btn-primary join-item" disabled={busy} aria-label={label}>{children}</button>
    </form>
  );
}
