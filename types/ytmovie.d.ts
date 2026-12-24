// Types partagés du JavaScript (vérification par TypeScript uniquement : rien n'est compilé ni servi).
// Ils décrivent les réponses de l'API Django ; les champs non lus par l'interface restent libres.

interface ErrorInfo { message?: string; code?: string; status?: number; detail?: string }

interface Choice { value: string; [field: string]: any }
interface Profile { key: string; resolutions: Choice[]; default_resolution: string; [field: string]: any }
interface Subtitle { code: string; [field: string]: any }
interface Analysis {
  analysis_id: string;
  video: { title: string; [field: string]: any };
  profiles: Profile[];
  default_profile: string;
  audio_languages: string[];
  default_audio_language?: string | null;
  subtitles: { manual: Subtitle[]; automatic: Subtitle[]; default_manual?: string[] };
  [field: string]: any;
}
interface SavedChoice {
  profile?: string;
  resolution?: string | number | null;
  audio_language?: string;
  subtitles?: { manual?: string[]; automatic?: string[] };
  filename?: string;
}

interface Job { id: string; phase: string; status: string; active: boolean; progress: number; [field: string]: any }
interface SystemStatus {
  ffmpeg: boolean;
  js_runtime: string | null;
  download_dir: string;
  download_dir_writable: boolean;
  [field: string]: any;
}
interface Platform { hosts: string[]; label: string; partial?: boolean; unknown?: boolean; [field: string]: any }
interface WaitingItem { id: string; video: { title: string; [field: string]: any }; [field: string]: any }

interface MainState {
  analysis: Analysis | null;
  job: Job | null;
  poll: number | undefined;
  pollStopped: string | null;
  listDirty: boolean;
  lastListAt: number | null;
  phaseSince: { id: string; phase: string; at: number } | null;
  system: SystemStatus | null;
  nameLimit: number | null;
  nameUnit: string;
  platforms: Platform[];
  step: { id: string; value: number } | null;
}
interface WaitlistState {
  items: WaitingItem[];
  scheduledCount: number;
  capacity: { max: number; [field: string]: any } | null;
  system: SystemStatus | null;
  loaded: boolean;
  ticket: number;
  applied: number;
  pending: number;
  failures: number;
  timer: number | undefined;
  inFlight: Promise<void> | null;
  rerun: boolean;
  drag: { id: string } | null;
  busy: Set<string>;
  errors: Map<string, any>;
}
interface CookiesState {
  overview: any;
  browsers: { browsers: any[]; supported: { key: string; label: string }[]; [field: string]: any } | null;
  token: { token: string; [field: string]: any } | null;
  draft: { mode: string; browser: string; profile: string } | null;
}
