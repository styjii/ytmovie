import { api } from "./http";

export const analyze = (url: string) => api("analyze/", "POST", { url });
export const start = (body: object) => api("downloads/", "POST", body);
export const act = (id: string, what: string, body?: object) => api(`downloads/${id}/${what}/`, "POST", body);
export const editData = (id: string) => api(`downloads/${id}/edit/`);
export const update = (id: string, body: object) => api(`downloads/${id}/edit/`, "PATCH", body);
export const checkFile = (id: string, index: number) => api(`downloads/${id}/files/${index}/check/`);
