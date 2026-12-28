import type { InputHTMLAttributes } from "react";

export const Field = ({ label, ...props }: { label: string } & InputHTMLAttributes<HTMLInputElement>) => (
  <label className="fieldset">
    {label}
    <input className="input w-full" required {...props} />
  </label>
);
