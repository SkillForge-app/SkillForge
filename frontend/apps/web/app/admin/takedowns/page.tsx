"use client";

import { Ban } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import type { AdminApi, AdminTakedown } from "@/lib/api/admin";
import { useI18n } from "@/lib/i18n/client";
import { AdminList, useAdminList, useDateTime } from "../admin-shell";

const loadTakedowns = (
  api: AdminApi,
  query: { limit: number; offset: number },
  signal: AbortSignal,
) => api.takedowns(query, signal);

function TakedownCard({ takedown }: { takedown: AdminTakedown }) {
  const { t } = useI18n();
  const { dateTime } = useDateTime();
  return (
    <article className="my-skills-card">
      <span className="my-skills-card-icon">
        <Ban size={19} aria-hidden="true" />
      </span>
      <div className="my-skills-card-main">
        <div className="my-skills-card-title">
          {takedown.skill_name ? (
            <AutoDir as="h3">{takedown.skill_name}</AutoDir>
          ) : (
            <h3>{t("admin.takedowns.deletedSkill")}</h3>
          )}
        </div>
        <AutoDir as="p">{takedown.reason}</AutoDir>
        <div className="my-skills-card-meta">
          <span>{t("admin.takedowns.on", { date: dateTime(takedown.created_at) })}</span>
          <span>
            {takedown.admin_email
              ? t("admin.takedowns.by", { email: takedown.admin_email })
              : t("admin.takedowns.deletedAdmin")}
          </span>
          <span title={takedown.skill_id}>
            {t("admin.takedowns.skillId", { id: takedown.skill_id.slice(0, 8) })}
          </span>
        </div>
      </div>
    </article>
  );
}

export default function AdminTakedownsPage() {
  const list = useAdminList(loadTakedowns);
  return (
    <AdminList titleKey="admin.takedowns.title" emptyKey="admin.takedowns.empty" list={list}>
      {(items) => items.map((takedown) => <TakedownCard key={takedown.id} takedown={takedown} />)}
    </AdminList>
  );
}
