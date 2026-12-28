import type {
  BrowserList,
  CookieCheck,
  CookieConfig,
  CookieOverview,
  CreatedToken,
  ServerStatus,
} from "../types/api";
import { api } from "./http";

export const status = () => api<ServerStatus>("status/");
export const cookies = () => api<CookieOverview>("cookies/");
export const browsers = () => api<BrowserList>("cookies/browsers/");
export const configure = (body: CookieConfig) => api("cookies/config/", "POST", body);
export const importFile = (form: FormData) => api("cookies/import/", "POST", form);
export const removeFile = () => api("cookies/import/", "DELETE");
export const check = () => api<CookieCheck>("cookies/check/", "POST", { live: true });
export const createToken = () => api<CreatedToken>("cookies/tokens/", "POST", { label: "extension" });
export const revokeToken = (id: string) => api(`cookies/tokens/${id}/`, "DELETE");
