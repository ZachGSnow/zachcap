import { invoke } from "@tauri-apps/api/core";

import type { Fact } from "@/lib/said";
import type { ShortcutAction } from "@/lib/shortcuts";
import type { MeetingZachCore } from "@/lib/zachcore";

/** Connection to the local Python engine (127.0.0.1 only, token-protected). */
export type EngineInfo = { port: number; token: string };

export type MeetingStatus = "recording" | "recorded" | "processing" | "needs_names" | "ready" | "failed";

export type Meeting = {
  id: number;
  title: string;
  started_at: string;
  duration: number | null;
  folder: string;
  status: MeetingStatus;
  progress: string | null;
  participants: string[];
  /** Lines by others that say your name. */
  mentions?: number;
  /** The kind of meeting its summary was written as ("auto": no kind could be picked for it, so
   * it was written as General and the next summary picks one). */
  template?: string | null;
  /** "auto" when ZachCap picked that kind (Automatic); otherwise it was chosen. */
  template_source?: string | null;
  /** Set when the recording was deleted by the "keep recordings" setting. */
  audio_removed_at?: string | null;
  /** The service ticket it was about, if any. */
  ticket?: string | null;
  /** Its client: set on it, or (inferred) the one its people all work for. */
  client?: string | null;
  client_inferred?: boolean;
  /** Kept as it was when one of its people moved to another client, was merged or removed. */
  client_kept?: boolean;
  /** Set on it by you: with no client, that's "no client". */
  client_set?: boolean;
  /** Kept from Claude: not summarized, asked about or read by the MCP server. */
  private?: boolean;
};

/** A ticket number found in a meeting, and where: offered to pick as its ticket. */
export type TicketFound = {
  ticket: string;
  where: ("title" | "notes" | "snapshots" | "files" | "transcript")[];
  count: number;
};

/** left_out: heard only briefly, and nobody is known to be it (see voices.ts). */
export type SpeakerStatus = "auto" | "suggested" | "confirmed" | "unknown" | "minor" | "left_out";

export type Speaker = {
  id: number;
  track: "mic" | "system";
  label: string;
  person_id: number | null;
  person_name: string | null;
  display_name: string;
  status: SpeakerStatus;
  match_score: number | null;
  speech_seconds: number | null;
  sample_start: number | null;
  sample_end: number | null;
  /** Long enough to be learned: it can be taken out of later meetings too. */
  voiceprint?: boolean;
};

/** A voice taken out of a meeting (somebody talking in the background): its lines are kept
 * apart, out of the transcript and everything made from it, until it is brought back. */
export type RemovedVoice = {
  id: number;
  track: "mic" | "system";
  label: string;
  person_id: number | null;
  status: SpeakerStatus;
  display_name: string;
  removed_at: string;
  /** Silenced in the recording too: bringing it back brings its lines, not its audio. */
  silenced_at: string | null;
  /** Whom it is, they are taken out of every meeting they're recognized in. */
  always_removed: number;
  lines: number;
  seconds: number;
};

/** What taking a voice out did. */
export type TakeOutResult = {
  lines: number;
  /** Whom it was learned as, to be taken out of later meetings too. */
  person: string | null;
  status: MeetingStatus;
  audio_files?: number;
  seconds?: number;
  /** Silencing it in the recording failed (the voice is out of the transcript anyway). */
  audio_error?: string;
};

export type Segment = {
  id: number;
  meeting_speaker_id: number | null;
  track: "mic" | "system";
  start: number;
  end: number;
  text: string;
  speaker: string;
  speaker_status: SpeakerStatus | null;
  /** 1 once you fixed the line's words. */
  edited?: number;
};

export type ActionKind = "commitment" | "action";

export type SummaryContent = {
  title: string;
  overview: string;
  decisions: string[];
  action_items: { owner: string; task: string; due: string | null; kind?: ActionKind; said_at?: string }[];
  who_said_what?: { speaker: string; points: string[] }[];
  open_questions: string[];
  topics: { title: string; start: string }[];
  template?: string;
  /** Seconds beside the decisions and questions (null where not said); from 0.6.0, by Claude. */
  decisions_said_at?: (number | null)[];
  open_questions_said_at?: (number | null)[];
  facts?: Fact[];
};

export type Summary = {
  model: string;
  content: SummaryContent;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  created_at: string;
};

export type ActionItem = {
  id: number;
  meeting_id: number;
  owner: string;
  task: string;
  due: string | null;
  said_at: number | null;
  /** The words it was agreed in, as the summary quoted them (checked against the line). */
  quote?: string | null;
  kind: ActionKind;
  status: "open" | "done";
  meeting_title: string;
  meeting_started_at: string;
};

export type TalkTime = { speaker: string; person_id: number | null; seconds: number; turns: number };

/** A line by someone else that says your name (or a name you answer to). `spans` are where
 * in the line's text the name was said, as [start, end) offsets (the engine's own rule). */
export type Mention = {
  segment_id: number;
  at: number;
  speaker: string;
  snippet: string;
  names: string[];
  spans: [number, number][];
};

/** A topic said in a meeting, with the lines (``spans`` mark what was counted). */
export type TopicFound = {
  topic: string;
  count: number;
  lines: { segment_id: number; at: number; speaker: string; snippet: string; spans: [number, number][] }[];
};

/** Another meeting about the same thing as one (the same ticket, client, people, topics or words),
 * with what they share in plain words, the strongest first. */
export type RelatedMeeting = {
  id: number;
  title: string;
  started_at: string;
  score: number;
  reasons: string[];
};

/** A topic across meetings, newest first. */
export type TopicOverview = {
  topic: string;
  words: string[];
  count: number;
  meetings: { id: number; title: string; started_at: string; client: string | null; count: number }[];
};

/** A summary, document or answer by the model on this PC (``by``): the part it's on, of how many
 * (0: it waits for its turn; one past them: it puts them together), and once it's over, what came
 * of it. */
export type Writing<T = unknown> = {
  id: string;
  what: "summary" | "document" | "answer";
  /** Which document, or the question. */
  about: string | null;
  by: string;
  part: number;
  of: number;
  state: "writing" | "done" | "failed" | "stopped";
  result: T | null;
  error: string | null;
};

/** The models on this PC that could write (Ollama's), or why there are none. */
export type LocalModels = {
  running: boolean;
  reason: string | null;
  models: { name: string; size: number; parameters: string }[];
  /** The one to get when there's none yet. */
  suggested: string;
};

export type MeetingDetail = {
  meeting: Meeting;
  speakers: Speaker[];
  /** The voices taken out of it, to bring back (missing from an engine before 0.8.0). */
  removed_voices?: RemovedVoice[];
  segments: Segment[];
  summary: Summary | null;
  /** A voice was taken out once the summary was written: it may still say what they said. */
  summary_before_removal?: boolean;
  notes: Note[];
  insights: Insights;
  /** How you spoke in it (none: you didn't, or an engine from before 0.8.0). */
  coach?: Coach | null;
  talk_time: TalkTime[];
  action_items: ActionItem[];
  me: string;
  mentions: Mention[];
  /** Ticket numbers found in it, best first, other than its own. */
  ticket_suggestions: TicketFound[];
  /** Whether ZachCore may have it, since when, and what of it waits (none: a library from
   * before ZachCap sent anything). */
  zachcore?: MeetingZachCore | null;
  /** The topics said in it, most said first. */
  topics?: TopicFound[];
  /** What the model on this PC is writing for it now, and the documents and answers it wrote
   * since ZachCap started. */
  writing?: Writing | null;
  written?: Writing[];
  /** The clients of the people in it, and every client named so far. */
  clients_heard: string[];
  clients_known: string[];
};

export type Person = {
  id: number;
  name: string;
  is_me: number;
  samples: number;
  meetings: number;
  talk_seconds: number;
  last_seen: string | null;
  /** The client they work for. */
  org: string | null;
  /** Known from private meetings only: not someone to ask Claude about. */
  private?: boolean;
  /** Their voice is taken out of every meeting it is recognized in. */
  always_removed?: number;
};

export type Stats = {
  meetings: number;
  seconds: number;
  week: number;
  week_seconds: number;
  open_actions: number;
  people: number;
  by_day: { day: string; seconds: number }[];
};

/** This installation, for the About page. */
export type About = {
  version: string;
  /** The installer's stamp, "0.4.0 480063a 2026-11-24T23:35:02Z"; null from source. */
  build: string | null;
  python: string;
  windows: string;
  /** Whether there's a CUDA GPU for the speech models; null while that isn't known. */
  gpu: boolean | null;
  data: string;
};

/** Updates from About (update.py): this version, the newest on GitHub as last looked, and
 * the download of its installer, which the shell checks and runs (install_update). */
export type UpdateState = {
  current: string;
  /** An installed copy; one run from its source is updated with git. */
  installed: boolean;
  /** Look for updates on its own: a minute after the start and once a day. */
  auto: boolean;
  checking: boolean;
  checked_at: string | null;
  /** Why the last look didn't work. */
  error: string | null;
  latest: {
    version: string;
    published: string;
    size: number;
    /** CHANGELOG.md as of that version, when it is newer. */
    changes: string | null;
  } | null;
  newer: boolean;
  download: {
    state: "idle" | "downloading" | "ready" | "failed";
    version: string | null;
    done: number;
    total: number;
    error: string | null;
  };
};

export type SearchHit = {
  meeting_id: number;
  title: string;
  start: number;
  speaker: string;
  snippet: string;
};

/** Something done on its own for a call: a recording started when a call app took the mic,
 * stopped when the call ended, deleted (not a call after all, or Don't record), or one that
 * couldn't start. */
export type CallEvent = {
  id: number;
  kind: "started" | "stopped" | "discarded" | "declined" | "failed";
  app: string | null;
  meeting_id: number | null;
  reason?: "call" | "quiet";
  detail?: string;
};

/** What was done on its own since the page's cursor (see callEvents.ts): ``boot`` names this
 * run of the engine, whose event ids count from 1. */
type CallEvents = { boot?: string; events?: CallEvent[] };

/** A line of the live transcript: said on your mic, or on the call. */
export type LiveLine = { id: number; track: "mic" | "system"; start: number; end: number; text: string };

/** The live transcript of the recording running now (or the last one), from /api/live. */
export type LiveState = {
  recording: boolean;
  /** Names this live transcript: the panel's cursor counts only for it (see live.ts). */
  run: string | null;
  meeting_id: number | null;
  /** A live transcript runs for the recording now (off in Settings, or stopped: no). */
  on: boolean;
  /** Seconds since the recording started (null once it's over). */
  elapsed: number | null;
  paused: boolean;
  /** Your name, for the lines from your mic. */
  me: string | null;
  /** The lines after the panel's cursor. */
  lines: LiveLine[];
  /** Lines up to the cursor left out as echo since: the panel takes them away. */
  dropped: number[];
  /** Waiting while an earlier meeting is processed (it has the GPU, or the cores). */
  waiting: boolean;
  error: string | null;
  /** Seconds not transcribed live to keep up (a slow GPU on battery). */
  skipped: number;
};

export type RecordState =
  | ({ recording: false } & CallEvents)
  | ({
      recording: true;
      /** The meeting it's recording into. */
      meeting_id: number;
      /** A live transcript runs for it (the live panel shows it). */
      live?: boolean;
      title: string | null;
      elapsed: number;
      levels: { mic: number; system: number };
      devices?: { mic: string; system: string };
      errors?: string[];
      paused?: boolean;
      /** The meeting is kept from Claude. */
      private?: boolean;
      notes?: number;
      /** Things to check while it runs: a muted mic, no call audio, a nearly full disk. */
      warnings?: { key: string; text: string }[];
      /** Apps using the mic now, and how long ago the call app let go of it (the call ended). */
      call?: { apps: string[]; ended_for: number | null };
      /** Seconds since anyone was heard on either track. */
      quiet_for?: number;
      /** Started on its own when a call app took the mic; confirmed once it held it a minute.
       * Only ever about this recording. */
      auto?: { app: string; meeting_id: number; confirmed: boolean } | null;
      /** Counting down to stop on its own: the call ended, or nobody was heard for ten minutes. */
      stopping?: { reason: "call" | "quiet"; in: number } | null;
    } & CallEvents);

/** A snapshot's text is what Windows read in the picture of the call. */
export type Note = {
  id: number;
  meeting_id: number;
  at: number;
  /** "file": an attached file, its name on the first line of ``text``, then its text. */
  kind: "note" | "bookmark" | "snapshot" | "file";
  text: string;
  created_at: string;
};

export type SpeakerInsight = {
  speaker: string;
  words: number;
  seconds: number;
  questions: number;
  interruptions: number;
  longest: number;
  longest_at: number | null;
  words_per_minute: number | null;
};

export type Insights = {
  speakers: SpeakerInsight[];
  longest: { speaker: string; seconds: number; at: number } | null;
  questions: number;
};

/** Things you said, counted: the most said first, and when (seconds into the meeting, the
 * first 50). */
export type CoachCount = { count: number; top: [string, number][]; at: number[] };

/** How you spoke in a meeting, from your own lines (coach.py). */
export type Coach = {
  seconds: number;
  words: number;
  /** Your part of the talk, 0 to 1 (null: nobody talked). */
  share: number | null;
  /** The voices listed in it, you too. */
  speakers: number;
  /** Null under 20 seconds of talk. */
  words_per_minute: number | null;
  questions: number;
  /** Um and uh: null when they weren't listened for (Settings, Transcription). */
  sounds: CoachCount | null;
  filler_words: CoachCount;
  hedges: CoachCount;
  interruptions: { count: number; at: number[] };
  /** Stretches of a minute and a half or more. */
  long_stretches: { at: number; seconds: number }[];
  longest: { at: number; seconds: number } | null;
};

/** How you spoke in one of the meetings of a stretch of days. */
export type CoachMeeting = {
  id: number;
  title: string;
  started_at: string;
  seconds: number;
  words: number;
  share: number | null;
  speakers: number;
  words_per_minute: number | null;
  questions: number;
  sounds: number | null;
  sounds_top: [string, number][];
  filler_words: number;
  filler_words_top: [string, number][];
  hedges: number;
  hedges_top: [string, number][];
  interruptions: number;
  long_stretches: number;
  longest: number;
};

/** How you spoke over the last 30, 90 or 365 days: each meeting you spoke in, oldest first,
 * and all of them together. */
export type CoachTrend = {
  days: number;
  first: string;
  /** Whether um and uh are listened for now. */
  counting: boolean;
  meetings: CoachMeeting[];
  totals: {
    meetings: number;
    seconds: number;
    words: number;
    words_per_minute: number | null;
    /** The average of your part of the talk, in meetings with somebody else. */
    share: number | null;
    questions: number;
    /** Null when no meeting had them listened for; then over these meetings only. */
    sounds: number | null;
    sounds_seconds: number;
    sounds_meetings: number;
    sounds_top: [string, number][];
    filler_words: number;
    filler_words_top: [string, number][];
    hedges: number;
    hedges_top: [string, number][];
    interruptions: number;
    long_stretches: number;
  };
};

export type KeyStatus = Record<"anthropic" | "huggingface", string>;

/** A saved folder that isn't used, as it was saved, and why (the engine's words). */
export type RefusedFolder = { folder: string; reason: string };

export type Settings = {
  summary_model: string;
  summary_language?: string;
  summary_languages?: string[];
  /** Who writes summaries and documents unless asked otherwise. */
  writer: "claude" | "local";
  /** The model on this PC, by Ollama's name; "" for none. */
  local_model: string;
  summary_models: { id: string; label: string; input_usd: number; output_usd: number }[];
  language: string;
  languages: { id: string; label: string }[];
  mic_device: string;
  output_device: string;
  vocabulary: string;
  summary_template: string;
  export_folder: string;
  /** Recordings saved here import themselves; "" when off. */
  watch_folder: string;
  /** A folder saved before Settings checked paths that isn't used (a network path): it
   * shows as off, and this says which and why. */
  export_folder_refused: RefusedFolder | null;
  watch_folder_refused: RefusedFolder | null;
  /** Files there that couldn't be imported, newest first. `retrying`: it couldn't be read
   * (in use, or a mapped network drive was offline), and is tried again on its own. */
  watch_folder_failed: { name: string; error: string; retrying: boolean }[];
  /** Other names you answer to, comma-separated (for "said your name"). */
  also_answer_to: string;
  keep_audio_days: number;
  mask_before_claude: boolean;
  /** Count down and stop when the call ends, or after ten quiet minutes. */
  stop_when_call_ends: boolean;
  /** Start recording when a chosen call app takes the mic. */
  auto_record: boolean;
  /** The call apps that do. */
  auto_record_apps: string[];
  /** The call apps that can (never a web browser). */
  auto_record_choices: string[];
  /** Separate speakers faster (less time without a GPU), a little less exactly. */
  faster_speakers: boolean;
  /** Voices nobody is known to be aren't listed as speakers under this percent of a meeting's
   * talk (0: all are). */
  leave_out_brief: number;
  /** A live transcript in a small panel over the call while recording. Unless turned on or
   * off here, on only with a CUDA GPU. */
  live_transcript: boolean;
  /** Keep a daily and weekly work log in the export folder too. */
  export_work_log: boolean;
  /** Listen for um and uh while meetings are processed, for the voice coach. */
  count_fillers?: boolean;
  /** Look for updates on its own (About): a minute after the start and once a day. */
  check_updates?: boolean;
  /** When a sound check last heard both sides (null: never). */
  soundcheck_passed: string | null;
  /** Hold the dictation keys to dictate into any app. */
  dictation: boolean;
  /** "cue: the text to type", one per line: saying just a cue types its text. */
  dictation_snippets: string;
  /** How ticket numbers look ("#######, INC-####": # a digit, ? a letter); "" when off. */
  ticket_patterns: string;
  /** "Topic: word, word", one per line. */
  topics: string;
  /** The keys for each global shortcut: picked in Settings, or the defaults. */
  shortcuts: Record<ShortcutAction, string>;
  templates: { id: string; label: string }[];
  recipes: { id: string; label: string }[];
  me: { id: number; name: string };
};

/** A name or term found in a file, and how often. */
export type WordFound = { term: string; count: number };

/** What was found in a file for Words to know, the most useful first. */
export type WordsFound = {
  /** The file's. */
  name: string;
  terms: WordFound[];
  /** How many more characters the list takes. */
  room: number;
  /** Only the first 20,000 characters were looked at. */
  cut: boolean;
};

/** A recent dictation, kept in memory by the engine (never on disk). */
export type RecentDictation = {
  id: number;
  text: string;
  at: string;
  /** "typed" where the cursor was, "copied" to the clipboard instead, or "kept" (neither). */
  delivered: "typed" | "copied" | "kept";
};

export type RecipeResult = { title: string; text: string; model: string; cost_usd: number };

/** The answer to a question about a meeting. */
export type AnswerResult = { answer: string; model: string; cost_usd: number };

/** A kind of meeting (what a summary focuses on) or a one-click document. */
export type PromptKind = "template" | "recipe";

export type Prompt = {
  id: string;
  kind: PromptKind;
  label: string;
  instructions: string;
  /** Ships with ZachCap: can be edited and reset, not deleted. */
  builtin: boolean;
  /** A built-in that differs from how it ships. */
  edited: boolean;
};

export type PromptLibrary = {
  templates: Prompt[];
  recipes: Prompt[];
  limits: { label: number; instructions: number };
};

export type Devices = {
  inputs: { name: string; default: boolean }[];
  outputs: { name: string; default: boolean }[];
};

let info: EngineInfo | null = null;

export const isTauri = () => "__TAURI_INTERNALS__" in window;

/** Where the engine is: asked of the shell each time, since every start of the engine (a
 * restart included) has a port and a token of its own; null while it's starting. */
export async function connect(): Promise<EngineInfo | null> {
  if (isTauri()) {
    info = await invoke<EngineInfo | null>("engine_info");
  } else if (!info) {
    // Browser development: start the engine yourself with a token of your own (there's no
    // default), and give the page the same one in VITE_ZACHCAP_TOKEN.
    const token = import.meta.env.VITE_ZACHCAP_TOKEN;
    if (!token) throw new Error("Set VITE_ZACHCAP_TOKEN to the token the engine was started with.");
    info = { port: Number(import.meta.env.VITE_ZACHCAP_PORT ?? 8765), token };
  }
  return info;
}

function base(): string {
  if (!info) throw new Error("Engine not connected");
  return `http://127.0.0.1:${info.port}`;
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  const response = await fetch(base() + path, {
    ...rest,
    headers: {
      Authorization: `Bearer ${info?.token}`,
      ...(json === undefined ? {} : { "Content-Type": "application/json" }),
      ...headers,
    },
    body: json === undefined ? rest.body : JSON.stringify(json),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new Error(detail?.detail ?? `${response.status} ${response.statusText}`);
  }
  return response.json() as Promise<T>;
}

/** URL for <audio> elements, which can't send an Authorization header. */
export function mediaUrl(path: string): string {
  // Asked while the page draws, so it never throws: during an engine restart there's no
  // address for a moment, and the next draw after it's back has the new one.
  if (!info) return "";
  return `${base()}${path}${path.includes("?") ? "&" : "?"}token=${info.token}`;
}

/** Waits until the engine answers. While an installed copy sets its engine up (the first
 * launch downloads Python and the speech libraries, a few GB), `onSetup` hears what it's
 * doing and the wait doesn't run out. */
export async function waitForEngine(timeoutMs = 330_000, onSetup?: (step: string) => void): Promise<void> {
  let deadline = Date.now() + timeoutMs;
  for (;;) {
    try {
      // Asked again each time: until the engine says which port it got there's none, and
      // after a restart it's a new one.
      if (!(await connect())) throw new Error("The engine is starting");
      await api("/api/health");
      return;
    } catch (error) {
      const stopped = isTauri() ? await invoke<string | null>("engine_exited") : null;
      if (stopped) throw new Error(stopped);
      const setup = isTauri() ? await invoke<string | null>("engine_setup") : null;
      if (setup !== null) {
        onSetup?.(setup);
        deadline = Date.now() + timeoutMs;
      } else if (Date.now() > deadline) {
        throw error;
      }
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
  }
}

export type WorkLogItem = {
  id: number;
  owner: string;
  task: string;
  due: string | null;
  status: "open" | "done";
  kind: string;
  said_at: number | null;
  meeting_id?: number;
  meeting_title?: string;
};

export type WorkLogMeeting = {
  id: number;
  title: string;
  started_at: string;
  /** "09:00-09:37" */
  time: string;
  seconds: number;
  /** Rounded up to the quarter hour. */
  hours: number;
  people: string[];
  overview: string;
  /** The overview's first sentence, for a time entry. */
  note: string;
  decisions: string[];
  items: WorkLogItem[];
  status: string;
  /** The service ticket it was about, if any. */
  ticket: string | null;
  client: string | null;
  /** Topics said in it, most said first. */
  topics?: { topic: string; count: number }[];
};

export type WorkLog = {
  period: "day" | "week";
  start: string;
  end: string;
  title: string;
  me: string;
  totals: { meetings: number; seconds: number; hours: number };
  days: { day: string; label: string; meetings: WorkLogMeeting[] }[];
  your_items: WorkLogItem[];
  waiting_on: WorkLogItem[];
  markdown: string;
  /** The one client it's for, if it was asked for one. */
  client: string | null;
};

export type SoundCheckSide = { device: string; peak_dbfs: number | null; heard: boolean };
export type SoundCheckResult = { mic: SoundCheckSide; system: SoundCheckSide; played: boolean; errors: string[] };

/** What a redaction did. Removing the summary, action items and the notes taken in the
 * stretch, and reporting an audio failure, came with the engine's privacy fix. */
export type RedactResult = {
  lines_removed: number;
  lines_redacted: number;
  has_summary: boolean;
  summary_removed?: boolean;
  items_removed?: number;
  notes_removed?: number;
  audio_error?: string | null;
  scrubbed?: boolean;
};
