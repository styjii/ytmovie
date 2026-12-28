import type { SubtitleLanguage } from "../types/api";

interface SubtitlePickerProps {
  title: string;
  list: SubtitleLanguage[];
  selected: string[];
  onChange: (codes: string[]) => void;
}

export function SubtitlePicker({ title, list, selected, onChange }: SubtitlePickerProps) {
  return (
    list.length > 0 && (
      <details className="collapse collapse-arrow bg-base-200">
        <summary className="collapse-title text-sm">
          {title} ({selected.length})
        </summary>
        <div className="collapse-content max-h-48 overflow-auto grid sm:grid-cols-2 gap-1">
          {list.map((s) => (
            <label key={s.code} className="flex gap-2 text-sm">
              <input
                type="checkbox"
                className="checkbox checkbox-sm"
                checked={selected.includes(s.code)}
                onChange={(e) =>
                  onChange(e.target.checked ? [...selected, s.code] : selected.filter((c) => c !== s.code))
                }
              />
              {s.name ?? s.code}
            </label>
          ))}
        </div>
      </details>
    )
  );
}
