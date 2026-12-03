import { parseChangelog, type Release } from "@/lib/changelog";
import type { UpdateState } from "@/lib/engine";

/** [0, 8, 0] for "0.8.0" or "v0.8.0"; null for anything else, a pre-release too. */
export function versionParts(text: string): [number, number, number] | null {
  const found = /^v?(\d+)\.(\d+)\.(\d+)$/.exec(text.trim());
  return found ? [Number(found[1]), Number(found[2]), Number(found[3])] : null;
}

/** Whether `found` is a later version than `current`. */
export function isNewer(found: string, current: string): boolean {
  const theirs = versionParts(found);
  const mine = versionParts(current);
  if (!theirs || !mine) return false;
  for (let part = 0; part < 3; part++) {
    if (theirs[part] !== mine[part]) return theirs[part] > mine[part];
  }
  return false;
}

/** The versions in a newer release's changelog that this one doesn't have, newest first. */
export function whatsNew(changes: string | null, current: string): Release[] {
  if (!changes) return [];
  return parseChangelog(changes).filter((release) => release.version !== null && isNewer(release.version, current));
}

/** A download's size as people read it: "13.7 MB". */
export function megabytes(bytes: number): string {
  const size = bytes / 1_000_000;
  return `${size >= 100 ? Math.round(size) : size.toFixed(1)} MB`;
}

/** When the last look was: "just now", "5 minutes ago", "3 hours ago", or the day. */
export function checkedAgo(iso: string, now: Date = new Date()): string {
  const seconds = (now.getTime() - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return "just now";
  if (seconds < 3600) {
    const count = Math.floor(seconds / 60);
    return `${count} minute${count === 1 ? "" : "s"} ago`;
  }
  if (seconds < 24 * 3600) {
    const count = Math.floor(seconds / 3600);
    return `${count} hour${count === 1 ? "" : "s"} ago`;
  }
  return `on ${new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" })}`;
}

/** Where updating is, for what About says and offers. */
export type UpdateStep =
  | "unchecked"
  | "checking"
  | "failed"
  | "newest"
  | "available"
  | "downloading"
  | "download-failed"
  | "ready";

export function updateStep(state: UpdateState): UpdateStep {
  if (state.download.state === "ready") return "ready";
  if (state.download.state === "downloading") return "downloading";
  if (state.checking) return "checking";
  if (state.newer) return state.download.state === "failed" ? "download-failed" : "available";
  if (state.latest) return "newest";
  if (state.error) return "failed";
  return "unchecked";
}

/** Whether the sidebar marks About: a newer version is out, or downloaded and waiting. */
export function updateWaiting(state: UpdateState | undefined): boolean {
  return state !== undefined && (state.newer || state.download.state === "ready");
}
