export const Alert = ({ text, kind = "alert-error" }: { text?: string; kind?: string }) =>
  text ? <div role="alert" className={`alert ${kind} text-sm appear`}>{text}</div> : null;
