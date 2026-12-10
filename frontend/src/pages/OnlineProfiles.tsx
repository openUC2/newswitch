import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  Download,
  DownloadCloud,
  Pencil,
  Trash2,
  ArrowLeft,
  Cloud,
  Upload,
} from "lucide-react";
import { toast } from "sonner";
import { BACKEND_API } from "@/constants";
import { authFetch } from "@/lib/auth/authFetch";
import { connectProfileAccount } from "@/lib/auth/oidc";
import { AccountMenu } from "@/components/navigation/AccountMenu";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";

import { ProfileYamlButton } from "./ProfileYamlButton";

type Profile = { id: string; name: string };
type Status = { enabled: boolean; linked: boolean; authorized: boolean };
type Edit = { profile: Profile; kind: "rename" | "delete" };
type Props = {
  onStored?: (profile: Profile, activate: boolean) => void;
  deviceBusy?: boolean;
};

async function onlineRequest(path: string, init?: RequestInit) {
  const response = await authFetch(
    `${BACKEND_API}/online-profiles${path}`,
    init,
  );
  if (!response.ok) {
    if (response.status === 412) throw new Error("reconnect");
    const detail = (await response.json().catch(() => ({}))).detail;
    throw new Error(
      typeof detail === "string" ? detail : `HTTP ${response.status}`,
    );
  }
  return response;
}

export function OnlineProfiles({ onStored, deviceBusy }: Props) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<Status | null>(null);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [edit, setEdit] = useState<Edit | null>(null);
  const [name, setName] = useState("");
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    const init = { signal: controller.signal };
    async function load() {
      try {
        const state: Status = await (
          await onlineRequest("/status", init)
        ).json();
        if (controller.signal.aborted) return;
        setStatus(state);
        const items = state.authorized
          ? await (await onlineRequest("", init)).json()
          : [];
        if (!controller.signal.aborted) {
          setProfiles(items);
          setError("");
        }
      } catch (e) {
        if (controller.signal.aborted) return;
        setProfiles([]);
        if (e instanceof Error && e.message === "reconnect") {
          setStatus((old) => old && { ...old, authorized: false });
        } else setError(t("profiles.onlineUnavailable"));
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [revision, t]);

  function reload() {
    setLoading(true);
    setRevision((n) => n + 1);
  }

  async function act(task: () => Promise<void>) {
    setBusy(true);
    try {
      await task();
      setEdit(null);
      reload();
    } catch (e) {
      if (e instanceof Error && e.message === "reconnect") {
        setEdit(null);
        setStatus((old) => old && { ...old, authorized: false });
        setProfiles([]);
      } else
        toast.error(
          e instanceof Error ? e.message : t("profiles.onlineUnavailable"),
        );
    } finally {
      setBusy(false);
    }
  }

  function download(profile: Profile, activate: boolean) {
    void act(async () => {
      const result = await onlineRequest(`/${profile.id}/download`, {
        method: "POST",
      });
      const { id } = await result.json();
      onStored?.({ id, name: profile.name }, activate);
      if (!activate)
        toast.success(t("profiles.savedLocally", { name: profile.name }));
    });
  }

  const disabled = busy || loading;
  if (status && !status.enabled && onStored) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Cloud />
          {t("profiles.onlineTitle")}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {loading && <p role="status">{t("common.loading")}</p>}
        {error && <p role="alert">{error}</p>}
        {status && !status.enabled && <p>{t("profiles.onlineDisabled")}</p>}
        {status?.enabled && !status.linked && (
          <p>{t("profiles.onlineLinkFirst")}</p>
        )}
        {status?.linked && !status.authorized && (
          <Button
            disabled={disabled}
            onClick={() =>
              void connectProfileAccount(window.location.pathname).catch(() =>
                toast.error(t("profiles.onlineConnectFailed")),
              )
            }
          >
            {t("profiles.onlineConnect")}
          </Button>
        )}
        {status?.authorized && (
          <>
            <input
              ref={input}
              hidden
              type="file"
              accept=".yaml,.yml"
              aria-label={t("profiles.onlineUpload")}
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (!file) return;
                if (file.size > 1024 * 1024) {
                  toast.error(t("profiles.tooLarge"));
                  return;
                }
                void act(async () => {
                  await onlineRequest(
                    "?filename=" + encodeURIComponent(file.name),
                    { method: "POST", body: file },
                  );
                });
              }}
            />
            <Button disabled={disabled} onClick={() => input.current?.click()}>
              <Upload />
              {t("profiles.onlineUpload")}
            </Button>
            {!loading && !error && !profiles.length && (
              <p>{t("profiles.onlineEmpty")}</p>
            )}
            <ul className="divide-y">
              {profiles.map((profile) => (
                <li key={profile.id} className="flex flex-col gap-2 py-3">
                  <strong className="break-all">{profile.name}</strong>
                  <div className="flex flex-wrap gap-2">
                    <ProfileYamlButton
                      name={profile.name}
                      path={`/online-profiles/${profile.id}/yaml`}
                      disabled={disabled}
                    />
                    {onStored && (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={disabled || deviceBusy}
                          onClick={() => download(profile, false)}
                        >
                          <Download aria-hidden="true" />
                          {t("profiles.saveLocal")}
                        </Button>
                        <Button
                          size="sm"
                          disabled={disabled || deviceBusy}
                          onClick={() => download(profile, true)}
                        >
                          <DownloadCloud aria-hidden="true" />
                          {t("profiles.saveActivate")}
                        </Button>
                      </>
                    )}
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={disabled}
                      onClick={() => {
                        setName(profile.name);
                        setEdit({ profile, kind: "rename" });
                      }}
                    >
                      <Pencil aria-hidden="true" />
                      {t("profiles.rename")}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={disabled}
                      onClick={() => setEdit({ profile, kind: "delete" })}
                    >
                      <Trash2 aria-hidden="true" />
                      {t("common.delete")}
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
        {(status?.authorized || error) && (
          <Button
            variant="outline"
            size="sm"
            disabled={disabled}
            onClick={reload}
          >
            {t("common.refresh")}
          </Button>
        )}
        <Dialog
          open={Boolean(edit)}
          onOpenChange={(open) => {
            if (!open && !busy) setEdit(null);
          }}
        >
          {edit && (
            <DialogContent>
              <form
                className="space-y-4"
                onSubmit={(event) => {
                  event.preventDefault();
                  void act(async () => {
                    await onlineRequest(
                      "/" + edit.profile.id,
                      edit.kind === "delete"
                        ? { method: "DELETE" }
                        : {
                            method: "PATCH",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ name: name.trim() }),
                          },
                    );
                  });
                }}
              >
                <DialogHeader>
                  <DialogTitle>
                    {t(`profiles.${edit.kind}Title`, {
                      name: edit.profile.name,
                    })}
                  </DialogTitle>
                  <DialogDescription>
                    {t(
                      edit.kind === "delete"
                        ? "profiles.onlineDeleteHint"
                        : "profiles.renameDescription",
                    )}
                  </DialogDescription>
                </DialogHeader>
                {edit.kind === "rename" && (
                  <Input
                    autoFocus
                    aria-label={t("profiles.name")}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    maxLength={120}
                  />
                )}
                <DialogFooter>
                  <Button
                    type="button"
                    variant="outline"
                    disabled={busy}
                    onClick={() => setEdit(null)}
                  >
                    {t("common.cancel")}
                  </Button>
                  <Button
                    type="submit"
                    disabled={busy || (edit.kind === "rename" && !name.trim())}
                  >
                    {t(
                      edit.kind === "delete" ? "common.delete" : "common.save",
                    )}
                  </Button>
                </DialogFooter>
              </form>
            </DialogContent>
          )}
        </Dialog>
      </CardContent>
    </Card>
  );
}

export function OnlineProfilesPage() {
  const { t } = useTranslation();
  return (
    <main className="min-h-screen bg-background p-6 text-foreground">
      <AccountMenu />
      <div className="mx-auto flex max-w-3xl flex-col gap-4">
        <Button asChild size="sm" variant="ghost" className="w-fit">
          <Link to="/">
            <ArrowLeft />
            {t("navigation.backToMicroscope")}
          </Link>
        </Button>
        <OnlineProfiles />
      </div>
    </main>
  );
}
