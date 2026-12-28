export const mo = (n?: number | null) => (n ? `${(n / 1048576).toFixed(1)} Mo` : "");
export const duration = (s: number) => 
  (s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);
