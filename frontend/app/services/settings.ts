import { api } from "./http";

export const status = () => api("status/");
export const cookies = () => api("cookies/");
export const browsers = () => api("cookies/browsers/");
export const configure = (body: object) => api("cookies/config/", "POST", body);
export const importFile = (form: FormData) => api("cookies/import/", "POST", form);
export const removeFile = () => api("cookies/import/", "DELETE");
export const check = () => api("cookies/check/", "POST", { live: true });
export const createToken = () => api("cookies/tokens/", "POST", { label: "extension" });
export const revokeToken = (id: string) => api(`cookies/tokens/${id}/`, "DELETE");
