/**
 * Route guard for admin-only pages (user/role management, the audit log).
 *
 * Layered inside `RequireAuth`: by the time this runs, a token already exists, so the
 * only question left is the role `AuthProvider` fetched from `/auth/me`.
 */

import { Navigate, Outlet } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useAuth } from "./context";

export function RequireAdmin() {
  const { role } = useAuth();
  const { t } = useTranslation();

  // `role` is also null while /auth/me is still loading; wait rather than bounce.
  if (role === null) {
    return (
      <p role="status" className="p-6">
        {t("common.loading")}
      </p>
    );
  }

  if (role !== "admin") {
    return <Navigate to="/" replace />;
  }

  return <Outlet />;
}
