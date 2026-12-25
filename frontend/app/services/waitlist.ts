import { api } from "./http";

const send = (path: string, method = "POST", body?: object) => api(`waitlist/${path}`, method, body);
export const add = (body: object) => send("", "POST", body);
export const get = (id: string) => send(`${id}/`, "GET");
export const update = (id: string, body: object) => send(`${id}/`, "PATCH", body);
export const remove = (id: string) => send(`${id}/`, "DELETE");
export const start = (id: string) => send(`${id}/start/`);
export const startAll = () => send("start-all/");
export const stop = () => send("stop/");
export const clearFinished = () => send("clear-finished/");
export const reorder = (order: string[]) => send("reorder/", "POST", { order });
