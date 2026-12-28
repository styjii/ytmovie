import type { DownloadChoice, WaitingItemEditData } from "../types/api";
import { api } from "./http";

type Method = "GET" | "POST" | "PATCH" | "DELETE";
/** Add from an address alone, or from an analysis with the user's choices. */
type AddRequest = { url: string } | (DownloadChoice & { analysis_id: string });

const send = <T = unknown>(path: string, method: Method = "POST", body?: object) =>
  api<T>(`waitlist/${path}`, method, body);
export const add = (body: AddRequest) => send("", "POST", body);
export const get = (id: string) => send<WaitingItemEditData>(`${id}/`, "GET");
export const update = (id: string, body: DownloadChoice) => send(`${id}/`, "PATCH", body);
export const remove = (id: string) => send(`${id}/`, "DELETE");
export const start = (id: string) => send(`${id}/start/`);
export const startAll = () => send("start-all/");
export const stop = () => send("stop/");
export const clearFinished = () => send("clear-finished/");
export const reorder = (order: string[]) => send("reorder/", "POST", { order });
