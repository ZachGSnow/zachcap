import { describe, expect, it } from "vitest";

import type { UpdateState } from "./engine";
import { checkedAgo, isNewer, megabytes, updateStep, updateWaiting, versionParts, whatsNew } from "./update";

function state(change: Partial<UpdateState> = {}, download: Partial<UpdateState["download"]> = {}): UpdateState {
  return {
    current: "0.8.0",
    installed: true,
    auto: false,
    checking: false,
    checked_at: null,
    error: null,
    latest: null,
    newer: false,
    ...change,
    download: { state: "idle", version: null, done: 0, total: 0, error: null, ...download },
  };
}

const latest = { version: "0.9.0", published: "2026-12-20T10:00:00Z", size: 13_707_968, changes: null };

describe("versions", () => {
  it("compare by their numbers, not as text", () => {
    expect(versionParts("v0.10.2")).toEqual([0, 10, 2]);
    expect(versionParts("0.8.0-rc.1")).toBeNull();
    expect(isNewer("0.10.0", "0.9.9")).toBe(true);
    expect(isNewer("1.0.0", "0.99.99")).toBe(true);
    expect(isNewer("0.8.0", "0.8.0")).toBe(false);
    expect(isNewer("0.7.9", "0.8.0")).toBe(false);
    expect(isNewer("nightly", "0.8.0")).toBe(false);
  });

  it("show what's new since this one, from the newer changelog", () => {
    const changes = [
      "# Changelog",
      "## Unreleased",
      "### New",
      "- **Next.**",
      "## 0.9.1 - 2026-12-22",
      "A fix.",
      "### Fixed",
      "- **Thing.**",
      "## 0.9.0 - 2026-12-20",
      "### New",
      "- **Other.**",
      "## 0.8.0 - 2026-12-05",
      "### New",
      "- **Mine already.**",
    ].join("\n");
    expect(whatsNew(changes, "0.8.0").map((release) => release.version)).toEqual(["0.9.1", "0.9.0"]);
    expect(whatsNew(null, "0.8.0")).toEqual([]);
  });
});

describe("what About says", () => {
  it("gives sizes and times as people read them", () => {
    expect(megabytes(13_707_968)).toBe("13.7 MB");
    expect(megabytes(150_400_000)).toBe("150 MB");
    const now = new Date("2026-12-20T12:00:00Z");
    expect(checkedAgo("2026-12-20T11:59:30Z", now)).toBe("just now");
    expect(checkedAgo("2026-12-20T11:59:00Z", now)).toBe("1 minute ago");
    expect(checkedAgo("2026-12-20T11:15:00Z", now)).toBe("45 minutes ago");
    expect(checkedAgo("2026-12-20T09:00:00Z", now)).toBe("3 hours ago");
    expect(checkedAgo("2026-12-18T09:00:00Z", now)).toMatch(/^on /);
  });

  it("follows the steps of an update", () => {
    expect(updateStep(state())).toBe("unchecked");
    expect(updateStep(state({ checking: true }))).toBe("checking");
    expect(updateStep(state({ error: "GitHub didn't answer. Are you online?" }))).toBe("failed");
    expect(updateStep(state({ latest: { ...latest, version: "0.8.0" } }))).toBe("newest");
    expect(updateStep(state({ latest, newer: true }))).toBe("available");
    expect(updateStep(state({ latest, newer: true }, { state: "downloading", done: 10, total: 20 }))).toBe(
      "downloading",
    );
    expect(updateStep(state({ latest, newer: true }, { state: "failed", error: "cut off" }))).toBe("download-failed");
    // Downloaded before a restart: ready before anything is asked again.
    expect(updateStep(state({}, { state: "ready", version: "0.9.0" }))).toBe("ready");
  });

  it("marks About in the sidebar only for a newer version", () => {
    expect(updateWaiting(undefined)).toBe(false);
    expect(updateWaiting(state({ latest: { ...latest, version: "0.8.0" } }))).toBe(false);
    expect(updateWaiting(state({ latest, newer: true }))).toBe(true);
    expect(updateWaiting(state({}, { state: "ready", version: "0.9.0" }))).toBe(true);
  });
});
