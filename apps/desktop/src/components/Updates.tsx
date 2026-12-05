import { invoke } from "@tauri-apps/api/core";
import { ArrowDownToLine, CircleAlert, CircleCheck, ExternalLink, LoaderCircle, PackageCheck, RefreshCw, Sparkles } from "lucide-react";
import { useState, type ReactNode } from "react";

import { useRecording } from "@/components/Recording";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { api, isTauri, type UpdateState } from "@/lib/engine";
import { attempt, reason } from "@/lib/feedback";
import { checkedAgo, megabytes, updateStep } from "@/lib/update";

const day = (iso: string) => new Date(iso).toLocaleDateString(undefined, { dateStyle: "long" });

/** Updates, in About: whether GitHub has a newer ZachCap, its download, and installing it. The
 * engine asks GitHub and downloads (update.py); the shell runs the installer only once Windows
 * says it is signed by ZachCap's publisher (install_update), and ZachCap opens again updated. */
export function UpdatePanel({
  state,
  onChange,
}: {
  state: UpdateState | undefined;
  /** Ask the engine again, after a change. */
  onChange: () => void;
}) {
  const tauri = isTauri();
  const { state: recording } = useRecording();
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [installError, setInstallError] = useState<string | null>(null);

  if (!state) {
    return <div className="rounded-xl border bg-card px-4 py-3 text-sm text-muted-foreground">...</div>;
  }

  const step = asking ? "checking" : updateStep(state);
  const version = state.download.version ?? state.latest?.version ?? "";
  const recordingNow = recording?.recording === true;

  const post = async (path: string) => {
    setBusy(true);
    try {
      await api<UpdateState>(path, { method: "POST" });
      onChange();
    } finally {
      setBusy(false);
    }
  };
  const check = () => {
    setAsking(true);
    void attempt("Couldn't check for updates", () => post("/api/update/check")).finally(() => setAsking(false));
  };
  const download = () => void attempt("Couldn't start the download", () => post("/api/update/download"));
  const cancel = () => void attempt("Couldn't stop the download", () => post("/api/update/cancel"));
  const releases = () => void attempt("Couldn't open the browser", () => invoke("open_releases"));
  const install = async () => {
    setInstallError(null);
    setBusy(true);
    try {
      await invoke("install_update"); // ZachCap closes now, and opens again updated
    } catch (error) {
      setInstallError(reason(error));
      setBusy(false);
    }
  };
  const lookOnItsOwn = (on: boolean) =>
    void attempt("Couldn't save", async () => {
      await api("/api/settings", { method: "PUT", json: { check_updates: on } });
      onChange();
      if (on && step === "unchecked") check();
    });

  let icon: ReactNode;
  let title: string;
  let detail: ReactNode = null;
  let action: ReactNode = null;
  switch (step) {
    case "unchecked":
      icon = <RefreshCw className="size-4" />;
      title = "Is there a newer version?";
      detail = "ZachCap asks GitHub, where its releases are. Nothing about you or your meetings is sent.";
      action = (
        <Button size="sm" onClick={check} disabled={busy}>
          Check for updates
        </Button>
      );
      break;
    case "checking":
      icon = <LoaderCircle className="size-4 animate-spin" />;
      title = "Asking GitHub...";
      break;
    case "failed":
      icon = <CircleAlert className="size-4 text-destructive" />;
      title = "Couldn't check for updates";
      detail = state.error;
      action = (
        <Button size="sm" variant="outline" onClick={check} disabled={busy}>
          Try again
        </Button>
      );
      break;
    case "newest":
      icon = <CircleCheck className="size-4" />;
      title = "You have the newest version";
      detail = state.checked_at ? `Checked ${checkedAgo(state.checked_at)}.` : null;
      action = (
        <Button size="sm" variant="outline" onClick={check} disabled={busy}>
          Check again
        </Button>
      );
      break;
    case "available":
      icon = <Sparkles className="size-4 text-primary" />;
      title = `ZachCap ${version} is out`;
      detail = [
        state.latest?.published ? `Released ${day(state.latest.published)}.` : null,
        state.latest ? `The installer is ${megabytes(state.latest.size)}.` : null,
        state.installed ? null : "This copy runs from its source: update it with git.",
      ]
        .filter(Boolean)
        .join(" ");
      action = state.installed && (
        <Button size="sm" onClick={download} disabled={busy}>
          <ArrowDownToLine className="size-3.5" />
          Download
        </Button>
      );
      break;
    case "downloading":
      icon = <ArrowDownToLine className="size-4" />;
      title = `Downloading ZachCap ${version}`;
      detail = `${megabytes(state.download.done)} of ${megabytes(state.download.total)}`;
      action = (
        <Button size="sm" variant="outline" onClick={cancel} disabled={busy}>
          Cancel
        </Button>
      );
      break;
    case "download-failed":
      icon = <CircleAlert className="size-4 text-destructive" />;
      title = "The download didn't finish";
      detail = state.download.error;
      action = (
        <Button size="sm" onClick={download} disabled={busy}>
          Try again
        </Button>
      );
      break;
    case "ready":
      icon = <PackageCheck className="size-4 text-primary" />;
      title = `ZachCap ${version} is ready to install`;
      detail = !tauri
        ? "Install it from the app."
        : recordingNow
          ? "After the recording: installing closes ZachCap for a moment."
          : "ZachCap closes, installs it and opens again. Your meetings and settings stay.";
      action = tauri && (
        <Button size="sm" onClick={() => void install()} disabled={busy || recordingNow}>
          Install and restart
        </Button>
      );
      break;
  }
  const percent =
    state.download.total > 0 ? Math.min(100, Math.round((state.download.done / state.download.total) * 100)) : 0;
  const staleError = state.error && step !== "failed" && step !== "checking" ? state.error : null;

  return (
    <div className="divide-y overflow-hidden rounded-xl border bg-card">
      <div className="px-4 py-3">
        <div className="flex items-center gap-3">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted">{icon}</span>
          <div className="min-w-0 flex-1" aria-live="polite">
            <div className="text-sm font-medium">{title}</div>
            {detail && <div className="text-xs text-muted-foreground tabular-nums">{detail}</div>}
          </div>
          {action}
        </div>
        {step === "downloading" && (
          <div
            role="progressbar"
            aria-label={`Downloading ZachCap ${version}`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent}
            className="mt-3 h-1.5 overflow-hidden rounded-full bg-muted"
          >
            <div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${percent}%` }} />
          </div>
        )}
        {staleError && <p className="mt-2 text-xs text-muted-foreground">The last look didn't work: {staleError}</p>}
        {installError && (
          <p className="mt-2 flex items-start gap-1.5 text-xs text-destructive" role="alert">
            <CircleAlert className="mt-px size-3.5 shrink-0" />
            <span>{installError}. You can download it from the releases page instead.</span>
          </p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <label className="flex min-w-0 flex-1 items-center gap-3 text-sm">
          <Switch checked={state.auto} onCheckedChange={lookOnItsOwn} aria-label="Look for updates on its own" />
          <span className="min-w-0">
            Look for updates on its own
            <span className="block text-xs text-muted-foreground">
              A minute after ZachCap starts, and once a day. Only GitHub is asked.
            </span>
          </span>
        </label>
        {tauri && (
          <Button size="sm" variant="ghost" onClick={releases} title="Opens ZachCap's releases on GitHub in your browser">
            <ExternalLink className="size-3.5" />
            Releases on GitHub
          </Button>
        )}
      </div>
    </div>
  );
}
