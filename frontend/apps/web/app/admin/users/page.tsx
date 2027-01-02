"use client";

import { useState } from "react";
import { UserRound } from "lucide-react";
import type { AdminApi, AdminRole, AdminUser } from "@/lib/api/admin";
import { classifyApiError, errorLine, type ApiErrorInfo } from "@/lib/api/errors";
import { useI18n } from "@/lib/i18n/client";
import type { MessageKey } from "@/lib/i18n/translate";
import { AdminList, useAdmin, useAdminList, useDateTime } from "../admin-shell";

const loadUsers = (api: AdminApi, query: { limit: number; offset: number }, signal: AbortSignal) =>
  api.users(query, signal);

/** The role switch's own 409s (P1-8): matched on the Backend's error_code, never on its detail. */
const roleCodes = new Set(["cannot_change_own_role", "last_admin_required"]);

type RoleMessage = { error: boolean; key: MessageKey } | { error: true; info: ApiErrorInfo };

function roleErrorKey(status: number | null): MessageKey {
  if (status === 403) return "admin.users.errors.forbidden";
  if (status === 404) return "admin.users.errors.notFound";
  return "admin.users.errors.failed";
}

function UserCard({ user, onChanged }: { user: AdminUser; onChanged: (user: AdminUser) => void }) {
  const { t, plural, locale } = useI18n();
  const { api, adminId } = useAdmin();
  const { date } = useDateTime();
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<RoleMessage | null>(null);
  const isSelf = user.id === adminId;
  const nextRole: AdminRole = user.role === "admin" ? "user" : "admin";
  const titleId = `user-${user.id}`;
  const email = <span dir="ltr">{user.email}</span>;

  async function change() {
    setSaving(true);
    setMessage(null);
    try {
      const { data, error, response } = await api.setRole(user.id, nextRole);
      if (!response.ok || !data) {
        const info = classifyApiError(response, error);
        setMessage(
          info.errorCode && roleCodes.has(info.errorCode)
            ? { error: true, info }
            : { error: true, key: roleErrorKey(info.status) },
        );
        return;
      }
      onChanged(data);
      setMessage({
        error: false,
        key: data.role === "admin" ? "admin.users.nowAdmin" : "admin.users.nowUser",
      });
    } catch {
      setMessage({ error: true, key: "admin.users.errors.failed" });
    } finally {
      setSaving(false);
      setConfirming(false);
    }
  }

  return (
    <article className="my-skills-card">
      <span className="my-skills-card-icon">
        <UserRound size={19} aria-hidden="true" />
      </span>
      <div className="my-skills-card-main">
        <div className="my-skills-card-title">
          <h3 id={titleId}>{email}</h3>
          <span className={`my-skills-status ${user.role === "admin" ? "is-action" : "is-draft"}`}>
            {user.role === "admin" ? t("admin.users.admin") : t("admin.users.user")}
          </span>
          {!user.is_active && (
            <span className="my-skills-status is-stopped">{t("admin.users.inactive")}</span>
          )}
        </div>
        <div className="my-skills-card-meta">
          <span>{t("admin.users.joined", { date: date(user.created_at) })}</span>
          <span>{plural("admin.users.projects", user.project_count)}</span>
          {isSelf && <span>{t("admin.users.you")}</span>}
        </div>
        {confirming && (
          <p className="admin-confirm" id={`${titleId}-confirm`}>
            {t(nextRole === "admin" ? "admin.users.confirmAdmin" : "admin.users.confirmUser", {
              email: user.email,
            })}
          </p>
        )}
        {message && (
          <p
            className={message.error ? "admin-card-alert" : "my-skills-note"}
            role={message.error ? "alert" : "status"}
          >
            {"info" in message
              ? errorLine(message.info, "change_role", { locale })
              : t(message.key, { email: user.email })}
          </p>
        )}
      </div>
      <div className="my-skills-card-actions">
        {confirming ? (
          <>
            <button
              type="button"
              onClick={change}
              disabled={saving}
              aria-describedby={`${titleId}-confirm`}
            >
              {saving ? t("admin.users.saving") : t("admin.users.confirm")}
            </button>
            <button type="button" onClick={() => setConfirming(false)} disabled={saving}>
              {t("admin.users.cancel")}
            </button>
          </>
        ) : (
          <button
            type="button"
            onClick={() => {
              setMessage(null);
              setConfirming(true);
            }}
            // The Backend refuses a change to your own role (409); the button says so first.
            disabled={isSelf}
            aria-describedby={titleId}
          >
            {nextRole === "admin" ? t("admin.users.makeAdmin") : t("admin.users.makeUser")}
          </button>
        )}
      </div>
    </article>
  );
}

export default function AdminUsersPage() {
  const list = useAdminList(loadUsers);
  return (
    <AdminList titleKey="admin.users.title" emptyKey="admin.users.empty" list={list}>
      {(items) =>
        items.map((user) => (
          <UserCard
            key={user.id}
            user={user}
            onChanged={(changed) =>
              list.update((all) => all.map((item) => (item.id === changed.id ? changed : item)))
            }
          />
        ))
      }
    </AdminList>
  );
}
