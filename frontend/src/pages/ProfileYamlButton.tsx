import { useEffect, useState } from "react";
import { FileCode2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { BACKEND_API } from "@/constants";
import { authFetch } from "@/lib/auth/authFetch";

function YamlDocument({ path }: { path: string }) {
  const { t } = useTranslation();
  const [yaml, setYaml] = useState<string>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void authFetch(BACKEND_API + path, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error();
        const { yaml } = await response.json();
        if (typeof yaml !== "string") throw new Error();
        if (!controller.signal.aborted) setYaml(yaml);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [path]);

  if (failed) return <p role="alert">{t("profiles.yamlError")}</p>;
  if (yaml === undefined) return <p role="status">{t("common.loading")}</p>;
  return (
    <pre
      tabIndex={0}
      aria-label={t("profiles.yamlDescription")}
      className="max-h-[65vh] overflow-auto rounded-md border bg-muted p-4 text-sm"
    >
      <code>{yaml}</code>
    </pre>
  );
}

export function ProfileYamlButton({
  name,
  path,
  disabled,
}: {
  name: string;
  path: string;
  disabled: boolean;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button size="sm" variant="outline" disabled={disabled}>
          <FileCode2 aria-hidden="true" />
          {t("profiles.viewYaml")}
        </Button>
      </DialogTrigger>
      <DialogContent className="min-w-0 sm:max-w-3xl">
        <DialogHeader className="min-w-0">
          <DialogTitle className="break-all pr-6">{name}</DialogTitle>
          <DialogDescription>{t("profiles.yamlDescription")}</DialogDescription>
        </DialogHeader>
        {open && <YamlDocument key={path} path={path} />}
      </DialogContent>
    </Dialog>
  );
}
