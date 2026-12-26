import type { FormFields, MessageResponse, Session } from "../types/api";
import { api } from "./http";

/** Page « mot de passe » : `uid` et `token` viennent de l'adresse du lien reçu. */
type ResetPayload = Record<string, FormDataEntryValue | undefined>;

export const session = () => api<Session>("auth/session/");
export const login = (data: FormFields) => api<Session>("auth/login/", "POST", data);
export const signup = (data: FormFields) => api<Session>("auth/signup/", "POST", data);
export const logout = () => api<Session>("auth/logout/", "POST");
export const requestReset = (data: ResetPayload) => api<MessageResponse>("auth/password-reset/", "POST", data);
export const confirmReset = (data: ResetPayload) => api<MessageResponse>("auth/password-reset/confirm/", "POST", data);
