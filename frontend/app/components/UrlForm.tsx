import type { ReactNode } from "react";

interface UrlFormProps {
  url: string;
  onChange: (url: string) => void;
  onSubmit: () => void;
  busy: boolean;
  placeholder: string;
  label: string;
  children: ReactNode;
}

export function UrlForm({ url, onChange, onSubmit, busy, placeholder, label, children }: UrlFormProps) {
  return (
    <form
      className="join w-full"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
    >
      <input
        className="input join-item w-full"
        type="url"
        required
        value={url}
        onChange={(e) => onChange(e.target.value)}
        aria-label="Adresse de la vidéo"
        placeholder={placeholder}
      />
      <button className="btn btn-primary join-item" disabled={busy} aria-label={label}>
        {children}
      </button>
    </form>
  );
}
