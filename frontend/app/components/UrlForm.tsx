import { Link2, X } from "lucide-react";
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
      className="flex flex-col sm:flex-row gap-2 w-full"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
    >
      <div className="input input-lg w-full sm:flex-1 pr-1">
        <Link2 size={18} className="shrink-0 text-muted" aria-hidden />
        <input
          className="min-w-0 grow text-base"
          type="url"
          required
          value={url}
          onChange={(e) => onChange(e.target.value)}
          aria-label="Adresse de la vidéo"
          placeholder={placeholder}
        />
        {url && (
          <button
            type="button"
            className="btn btn-ghost btn-sm btn-square"
            onClick={() => onChange("")}
            aria-label="Effacer le lien"
          >
            <X size={16} aria-hidden />
          </button>
        )}
      </div>
      <button className="btn btn-primary btn-lg text-base" disabled={busy} aria-label={label}>
        {children}
      </button>
    </form>
  );
}
