import type { DownloadRequest, IdentifiedAnalysis, JobEditData } from "../types/api";
import { api } from "./http";

export const analyze = (url: string) => api<IdentifiedAnalysis>("analyze/", "POST", { url });
export const start = (body: DownloadRequest) => api("downloads/", "POST", body);
/** Only retry accepts a body (corrected file name). */
export type ActRequest = [what: "cancel"] | [what: "retry", body: { filename: string | null }];
export const act = (id: string, ...[what, body]: ActRequest) => api(`downloads/${id}/${what}/`, "POST", body);
export const remove = (id: string) => api(`downloads/${id}/`, "DELETE");
export const editData = (id: string) => api<JobEditData>(`downloads/${id}/edit/`);
export const update = (id: string, body: DownloadRequest) => api(`downloads/${id}/edit/`, "PATCH", body);
export const checkFile = (id: string, index: number) => api(`downloads/${id}/files/${index}/check/`);
