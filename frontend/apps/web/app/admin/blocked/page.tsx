"use client";

import { useMemo } from "react";
import { ShieldAlert } from "lucide-react";
import type { AdminApi, AdminBlockedAttempt } from "@/lib/api/admin";
import { harmCategories, type HarmCategory } from "@/lib/api/errors";
import { useI18n } from "@/lib/i18n/client";
import { intlLocale } from "@/lib/i18n/config";
import { AdminList, useAdminList, useDateTime } from "../admin-shell";

const loadBlocked = (
  api: AdminApi,
  query: { limit: number; offset: number },
  signal: AbortSignal,
) => api.blockedAttempts(query, signal);

const shortId = (id: string) => id.slice(0, 8);

// "other" is stored as otherHarm: a key named other would read as a plural entry.
const categoryKey = (category: HarmCategory) => (category === "other" ? "otherHarm" : category);

function BlockedCard({ attempt }: { attempt: AdminBlockedAttempt }) {
  const { t, locale, formatNumber } = useI18n();
  const { dateTime } = useDateTime();
  const cost = useMemo(
    () =>
      new Intl.NumberFormat(intlLocale[locale], {
        style: "currency",
        currency: "USD",
        maximumFractionDigits: 4,
      }),
    [locale],
  );
  const category = attempt.category;
  // The Backend can add a category before this page knows it: show its code.
  const categoryText = !category
    ? t("admin.blocked.noCategory")
    : (harmCategories as readonly string[]).includes(category)
      ? t(`admin.blocked.categories.${categoryKey(category as HarmCategory)}`)
      : category;

  return (
    <article className="my-skills-card">
      <span className="my-skills-card-icon">
        <ShieldAlert size={19} aria-hidden="true" />
      </span>
      <div className="my-skills-card-main">
        <div className="my-skills-card-title">
          <h3>{attempt.user_email ?? t("admin.blocked.deletedUser")}</h3>
          <span className="my-skills-status is-stopped">{categoryText}</span>
        </div>
        <div className="my-skills-card-meta">
          <span>{dateTime(attempt.created_at)}</span>
          <span>{t(`admin.blocked.stage.${attempt.stage}`)}</span>
          <span title={attempt.project_id}>
            {t("admin.blocked.project", { id: shortId(attempt.project_id) })}
          </span>
          {attempt.design_run_id && (
            <span title={attempt.design_run_id}>
              {t("admin.blocked.run", { id: shortId(attempt.design_run_id) })}
            </span>
          )}
          <span>{t("admin.blocked.calls", { calls: formatNumber(attempt.calls) })}</span>
          <span>
            {t("admin.blocked.tokens", {
              input: formatNumber(attempt.input_tokens),
              output: formatNumber(attempt.output_tokens),
            })}
          </span>
          <span>{t("admin.blocked.cost", { cost: cost.format(attempt.cost_usd) })}</span>
        </div>
      </div>
    </article>
  );
}

export default function AdminBlockedPage() {
  const { t } = useI18n();
  const list = useAdminList(loadBlocked);
  return (
    <AdminList
      titleKey="admin.blocked.title"
      emptyKey="admin.blocked.empty"
      lead={t("admin.blocked.lead")}
      list={list}
    >
      {(items) => items.map((attempt) => <BlockedCard key={attempt.id} attempt={attempt} />)}
    </AdminList>
  );
}
