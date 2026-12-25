import { api } from "./http";

export const session = () => api("auth/session/");
export const login = (data: object) => api("auth/login/", "POST", data);
export const signup = (data: object) => api("auth/signup/", "POST", data);
export const logout = () => api("auth/logout/", "POST");
export const requestReset = (data: object) => api("auth/password-reset/", "POST", data);
export const confirmReset = (data: object) => api("auth/password-reset/confirm/", "POST", data);
