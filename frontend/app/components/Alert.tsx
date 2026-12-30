interface AlertProps {
  text?: string | null;
  kind?: "alert-error" | "alert-success" | "alert-warning" | "alert-info";
}

export const Alert = ({ text, kind = "alert-error" }: AlertProps) =>
  text ? (
    <div role="alert" className={`alert alert-soft ${kind} text-sm appear`}>
      {text}
    </div>
  ) : null;
