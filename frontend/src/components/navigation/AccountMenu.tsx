/**
 * The floating account control: change password, admin shortcuts, log out.
 *
 * Deliberately independent of the microscope's rekuest scope (unlike
 * `AppNavigationChrome`, which it lives inside) so the same menu also works standalone
 * on the admin pages, which do not connect to the microscope backend at all.
 */

import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import {
  FolderOpen,
  Link2,
  LogOut,
  ScrollText,
  ShieldUser,
  KeyRound,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAuth } from "@/lib/auth/context";
import { getOIDCIssuer } from "@/lib/auth/oidc";
import { authFetch } from "@/lib/auth/authFetch";
import { BACKEND_API } from "@/constants";
import { cn } from "@/lib/utils";
import { ChangePasswordDialog } from "./ChangePasswordDialog";
import { LanguageMenu } from "./LanguageMenu";
import { LinkOpenUC2Dialog } from "./LinkOpenUC2Dialog";

export function AccountMenu({ className }: { className?: string }) {
  const { username, role, logout } = useAuth();
  const navigate = useNavigate();
  const { t } = useTranslation();
  const [passwordDialogOpen, setPasswordDialogOpen] = useState(false);
  const [linkDialogOpen, setLinkDialogOpen] = useState(false);
  const [oidcConfigured, setOIDCConfigured] = useState(false);

  const [onlineEnabled, setOnlineEnabled] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    if (role && role !== "admin") {
      void authFetch(`${BACKEND_API}/online-profiles/status`, {
        signal: controller.signal,
      })
        .then(async (r) => {
          if (r.ok) setOnlineEnabled((await r.json()).enabled);
        })
        .catch(() => {});
    }
    void getOIDCIssuer(controller.signal)
      .then((issuer) => setOIDCConfigured(issuer !== null))
      .catch(() => {});
    return () => controller.abort();
  }, [role]);

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("auth.accountMenu")}
            className={cn(
              "fixed right-3 top-3 z-50 h-8 w-8 bg-background/70 backdrop-blur hover:bg-background",
              className,
            )}
          >
            <ShieldUser className="h-4 w-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {username && (
            <div className="px-2 py-1.5 text-xs text-muted-foreground">
              {username} · {role ? t(`roles.${role}`) : ""}
            </div>
          )}
          {role !== "admin" && onlineEnabled && (
            <DropdownMenuItem onClick={() => navigate("/profiles/online")}>
              <FolderOpen />
              {t("profiles.onlineTitle")}
            </DropdownMenuItem>
          )}
          {role === "admin" && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={() => navigate("/admin/profiles")}>
                <FolderOpen className="h-4 w-4" />
                {t("profiles.title")}
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => navigate("/admin/users")}>
                <ShieldUser className="h-4 w-4" />
                {t("navigation.manageUsers")}
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => navigate("/admin/audit")}>
                <ScrollText className="h-4 w-4" />
                {t("navigation.auditLog")}
              </DropdownMenuItem>
            </>
          )}
          <DropdownMenuSeparator />
          {oidcConfigured && (
            <DropdownMenuItem onClick={() => setLinkDialogOpen(true)}>
              <Link2 className="h-4 w-4" />
              {t("auth.linkOpenUC2")}
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onClick={() => setPasswordDialogOpen(true)}>
            <KeyRound className="h-4 w-4" />
            {t("auth.changePassword")}
          </DropdownMenuItem>
          <DropdownMenuItem variant="destructive" onClick={logout}>
            <LogOut className="h-4 w-4" />
            {t("auth.logOut")}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <LanguageMenu className="fixed right-12 top-3 z-50 hover:bg-background" />
      <ChangePasswordDialog
        open={passwordDialogOpen}
        onOpenChange={setPasswordDialogOpen}
      />
      {linkDialogOpen && (
        <LinkOpenUC2Dialog onClose={() => setLinkDialogOpen(false)} />
      )}
    </>
  );
}
