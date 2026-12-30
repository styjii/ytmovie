import type { Account, AccountList } from "../types/api";
import { api } from "./http";

export type AccountChanges = Pick<Account, "email" | "is_active" | "roles">;

export const list = () => api<AccountList>("users/");
export const update = (id: number, changes: AccountChanges) =>
  api<Account>(`users/${id}/`, "PATCH", changes);
