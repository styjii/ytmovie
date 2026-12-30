/** JSON shapes returned by the DRF API (only the fields the UI reads are described). */

export interface ApiError {
  code: string;
  message: string;
  detail?: string;
  retryable: boolean;
}

// Accounts
export interface User {
  username: string;
  roles: Role[];
  /** Display only: the server checks every request. */
  can: { download: boolean; cookies: boolean; users: boolean };
}
export type Role = "Admin" | "User" | "Cookie Manager";
export interface Account {
  id: number;
  username: string;
  email: string;
  is_active: boolean;
  is_superuser: boolean;
  roles: Role[];
}
export interface AccountList {
  roles: Role[];
  users: Account[];
}
export interface Session {
  user: User | null;
  signup_open: boolean;
  csrf: string;
}
export interface MessageResponse {
  message: string;
}
/** Fields of an HTML form, as `FormData` gives them. */
export type FormFields = Record<string, FormDataEntryValue>;

// Analysis and choices
export interface Resolution {
  value: string;
  label: string;
}
export interface Profile {
  key: string;
  label: string;
  resolutions: Resolution[];
}
export interface SubtitleLanguage {
  code: string;
  name?: string;
}
export interface SubtitleChoice {
  manual: string[];
  automatic: string[];
}
export interface Analysis {
  video: { title: string; thumbnail: string };
  profiles: Profile[];
  default_profile: string;
  audio_languages: string[];
  default_audio_language: string | null;
  subtitles: { manual: SubtitleLanguage[]; automatic: SubtitleLanguage[]; default_manual: string[] };
  filename: { suggested: string };
}
/** Analysis kept server-side, to be cited to start or change a download. */
export type IdentifiedAnalysis = Analysis & { analysis_id: string };

export interface DownloadChoice {
  profile: string;
  resolution: string;
  audio_language: string | null;
  subtitles: SubtitleChoice;
  filename: string | null;
}
export type DownloadRequest = DownloadChoice & { analysis_id: string };

// Downloads
export type JobStatus = "pending" | "running" | "done" | "failed" | "cancelled";
export interface JobOptions {
  profile: string | null;
  resolution: string | null;
  audio_language: string | null;
  manual_subtitles: string[];
  auto_subtitles: string[];
}
export interface JobFile {
  index: number;
  name: string;
  size: number;
  kind: "video" | "subtitle";
  url: string;
}
export type StepKey =
  | "init"
  | "extract"
  | "subtitles"
  | "video"
  | "audio"
  | "media"
  | "merge"
  | "convert"
  | "finalize";
export type StepStatus = "pending" | "active" | "done" | "failed";
export interface JobStep {
  key: StepKey;
  status: StepStatus;
  /** Measured percentage; null when it cannot be measured. */
  progress: number | null;
}
export interface Job {
  id: string;
  status: JobStatus;
  phase: string;
  active: boolean;
  /** Only the steps this download needs, in running order. */
  steps: JobStep[];
  progress: number;
  downloaded_bytes: number;
  total_bytes: number | null;
  total_estimated: boolean;
  speed: number | null;
  eta: number | null;
  platform: { key: string; label: string };
  video: { title: string; thumbnail: string };
  options: JobOptions;
  filename: { stem: string | null };
  error: ApiError | null;
  warnings: string[];
  files: JobFile[];
}
export interface JobList {
  jobs: Job[];
}
export interface JobEditData {
  analysis: IdentifiedAnalysis;
  values: DownloadChoice;
}

// Waiting list
export interface WaitingItem {
  id: string;
  video: { title: string };
  scheduled: boolean;
  start_error: ApiError | null;
  job: Job | null;
}
export interface Waitlist {
  items: WaitingItem[];
  scheduled_count: number;
}
export interface WaitingItemEditData {
  item: WaitingItem;
  analysis: Analysis;
  values: DownloadChoice;
}

// Settings
export interface ServerStatus {
  ffmpeg: boolean;
  js_runtime: string | null;
  download_dir: string;
  download_dir_writable: boolean;
  max_concurrent_downloads: number;
}
export interface BrowserOption {
  key: string;
  label: string;
}
export interface BrowserList {
  supported: BrowserOption[];
}
export interface CookieToken {
  id: string;
  label: string;
  expires_at: string;
}
export interface CookieOverview {
  mode: string;
  browser: string;
  active: { label: string };
  problem: ApiError | null;
  imported: object | null;
  tokens: CookieToken[];
}
export interface CookieConfig {
  mode: string;
  browser: string;
}
export interface CookieCheck {
  check: { message?: string };
}
export interface CreatedToken {
  token: string;
}
