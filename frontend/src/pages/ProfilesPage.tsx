import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Pencil, Play, Trash2, ArrowLeft, Upload } from "lucide-react";
import { BACKEND_API } from "@/constants";
import { authFetch } from "@/lib/auth/authFetch";
import { AccountMenu } from "@/components/navigation/AccountMenu";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

import { OnlineProfiles } from "./OnlineProfiles";

import { ProfileYamlButton } from "./ProfileYamlButton";

type Profile = { id: string; name: string };
type Library = {
  profiles: Profile[];
  active: string;
  pending: string | null;
  failed: string | null;
  ready: boolean;
};
type Action = { kind: "rename" | "delete" | "activate"; profile: Profile };

async function request(path = "", init?: RequestInit) {
  const response = await authFetch(`${BACKEND_API}/profiles${path}`, init);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(
      typeof body.detail === "string" ? body.detail : `HTTP ${response.status}`,
    );
  }
  return response;
}

export function ProfilesPage() {
  const { t } = useTranslation();
  const [library, setLibrary] = useState<Library | null>(null);
  const [action, setAction] = useState<Action | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [error, setError] = useState("");
  const [connectionError, setConnectionError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      let delay = 1000;
      try {
        const response = await request();
        const current: Library = await response.json();
        if (cancelled) return;
        setLibrary(current);
        setConnectionError("");
        if (current.ready && !current.pending) {
          setSwitching(false);
          delay = 5000;
        }
      } catch (e) {
        if (!cancelled)
          setConnectionError(
            e instanceof Error ? e.message : t("profiles.unavailable"),
          );
      }
      if (!cancelled) timer = setTimeout(poll, delay);
    };
    void poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [refresh, t]);

  const items = [
    { id: "default", name: t("profiles.default") },
    ...(library?.profiles ?? []),
  ];
  const pending =
    switching || Boolean(library?.pending) || library?.ready === false;
  const disabled = busy || pending || !library || Boolean(connectionError);
  const failed = items.find((p) => p.id === library?.failed);

  async function mutate(path: string, init: RequestInit, activate = false) {
    setBusy(true);
    setError("");
    try {
      await request(path, init);
      if (activate) setSwitching(true);
      setAction(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : t("profiles.unavailable"));
    } finally {
      setBusy(false);
      setRefresh((n) => n + 1);
    }
  }

  function submit() {
    if (!action) return;
    const path = "/" + action.profile.id;
    if (action.kind === "activate")
      return mutate(path + "/activate", { method: "POST" }, true);
    if (action.kind === "delete") return mutate(path, { method: "DELETE" });
    return mutate(path, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim() }),
    });
  }

  function choose(kind: Action["kind"], profile: Profile) {
    setError("");
    setName(profile.name);
    setAction({ kind, profile });
  }

  return (
    <main className="min-h-screen bg-background p-6 text-foreground">
      <AccountMenu />
      <div className="mx-auto flex max-w-3xl flex-col gap-4">
        <Button variant="ghost" size="sm" asChild className="w-fit">
          <Link reloadDocument to="/">
            <ArrowLeft />
            {t("navigation.backToMicroscope")}
          </Link>
        </Button>
        <Card>
          <CardHeader>
            <CardTitle>{t("profiles.title")}</CardTitle>
            <CardDescription>{t("profiles.description")}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <input
              hidden
              ref={input}
              type="file"
              accept=".yaml,.yml"
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (!file) return;
                if (file.size > 1024 * 1024) {
                  setError(t("profiles.tooLarge"));
                  return;
                }
                void mutate("?filename=" + encodeURIComponent(file.name), {
                  method: "POST",
                  body: file,
                });
              }}
            />
            <Button disabled={disabled} onClick={() => input.current?.click()}>
              <Upload />
              {t("profiles.upload")}
            </Button>
            {pending && <p role="status">{t("profiles.restarting")}</p>}
            {connectionError && !pending && (
              <p role="alert">
                {t("profiles.unavailable")} {connectionError}
              </p>
            )}
            {failed && (
              <p role="alert">{t("profiles.failed", { name: failed.name })}</p>
            )}
            {error && !action && (
              <p role="alert" className="whitespace-pre-wrap text-destructive">
                {error}
              </p>
            )}
            {library ? (
              <ul className="divide-y border-y">
                {items.map((profile) => (
                  <li
                    key={profile.id}
                    className="flex flex-wrap items-center justify-between gap-3 py-3"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="break-all font-medium">
                        {profile.name}
                      </span>
                      {library.active === profile.id && (
                        <Badge>{t("profiles.active")}</Badge>
                      )}
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {library.active !== profile.id && (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={disabled}
                          onClick={() => choose("activate", profile)}
                        >
                          <Play aria-hidden="true" />
                          {t("profiles.activate")}
                        </Button>
                      )}
                      <ProfileYamlButton
                        name={profile.name}
                        path={`/profiles/${profile.id}/yaml`}
                        disabled={disabled}
                      />
                      {profile.id !== "default" && (
                        <>
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={disabled}
                            onClick={() => choose("rename", profile)}
                          >
                            <Pencil aria-hidden="true" />
                            {t("profiles.rename")}
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={disabled || library.active === profile.id}
                            onClick={() => choose("delete", profile)}
                          >
                            <Trash2 aria-hidden="true" />
                            {t("common.delete")}
                          </Button>
                        </>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              !connectionError && <p role="status">{t("common.loading")}</p>
            )}
          </CardContent>
        </Card>
        <OnlineProfiles
          deviceBusy={disabled}
          onStored={(profile, activate) => {
            setRefresh((n) => n + 1);
            if (activate && profile.id !== library?.active)
              choose(
                "activate",
                items.find((item) => item.id === profile.id) ?? profile,
              );
          }}
        />
      </div>
      <Dialog
        open={Boolean(action)}
        onOpenChange={(open) => {
          if (!open && !busy) setAction(null);
        }}
      >
        {action && (
          <DialogContent>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void submit();
              }}
              className="space-y-4"
            >
              <DialogHeader>
                <DialogTitle>
                  {t(`profiles.${action.kind}Title`, {
                    name: action.profile.name,
                  })}
                </DialogTitle>
                <DialogDescription>
                  {t(`profiles.${action.kind}Description`)}
                </DialogDescription>
              </DialogHeader>
              {action.kind === "rename" && (
                <Input
                  autoFocus
                  aria-label={t("profiles.name")}
                  value={name}
                  maxLength={120}
                  onChange={(event) => setName(event.target.value)}
                />
              )}
              {error && (
                <p
                  role="alert"
                  className="whitespace-pre-wrap text-destructive"
                >
                  {error}
                </p>
              )}
              <DialogFooter>
                <Button
                  type="button"
                  variant="outline"
                  disabled={busy}
                  onClick={() => setAction(null)}
                >
                  {t("common.cancel")}
                </Button>
                <Button
                  type="submit"
                  disabled={
                    disabled || (action.kind === "rename" && !name.trim())
                  }
                  variant={action.kind === "delete" ? "destructive" : "default"}
                >
                  {action.kind === "delete"
                    ? t("common.delete")
                    : action.kind === "rename"
                      ? t("common.save")
                      : t("profiles.activate")}
                </Button>
              </DialogFooter>
            </form>
          </DialogContent>
        )}
      </Dialog>
    </main>
  );
}
