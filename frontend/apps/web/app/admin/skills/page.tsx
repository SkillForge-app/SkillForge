"use client";

import { useCallback, useState, type FormEvent } from "react";
import { Code2 } from "lucide-react";
import AutoDir from "@/components/auto-dir";
import type { AdminApi, AdminSkill, AdminSkillFilter } from "@/lib/api/admin";
import { useI18n } from "@/lib/i18n/client";
import type { MessageKey } from "@/lib/i18n/translate";
import { AdminList, useAdmin, useAdminList, useDateTime } from "../admin-shell";

const maxReason = 1000;
const filters: { value: AdminSkillFilter; key: MessageKey }[] = [
  { value: "all", key: "admin.skills.all" },
  { value: "published", key: "admin.skills.published" },
  { value: "taken_down", key: "admin.skills.takenDown" },
];

function takedownErrorKey(status: number): MessageKey {
  if (status === 503) return "admin.skills.errors.ledger";
  if (status === 404) return "admin.skills.errors.notFound";
  if (status === 422) return "admin.skills.errors.invalid";
  if (status === 403) return "admin.skills.errors.forbidden";
  return "admin.skills.errors.failed";
}

function TakedownForm({
  skill,
  onDone,
  onCancel,
}: {
  skill: AdminSkill;
  onDone: () => void;
  onCancel: () => void;
}) {
  const { t, formatNumber } = useI18n();
  const { api } = useAdmin();
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<MessageKey | null>(null);
  const fieldId = `takedown-${skill.id}`;

  async function submit(event: FormEvent) {
    event.preventDefault();
    const trimmed = reason.trim();
    if (!trimmed) return setError("admin.skills.errors.reasonRequired");
    if (trimmed.length > maxReason) return setError("admin.skills.errors.reasonTooLong");
    setSaving(true);
    setError(null);
    try {
      const { response } = await api.takedown(skill.id, trimmed);
      if (!response.ok) return setError(takedownErrorKey(response.status));
      onDone();
    } catch {
      setError("admin.skills.errors.failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="admin-reason" onSubmit={submit} noValidate>
      <label htmlFor={fieldId}>{t("admin.skills.takedownLabel", { name: skill.name })}</label>
      <textarea
        id={fieldId}
        dir="auto"
        value={reason}
        onChange={(event) => setReason(event.target.value)}
        aria-describedby={`${fieldId}-hint`}
        aria-invalid={error === "admin.skills.errors.reasonRequired" || undefined}
        disabled={saving}
      />
      <span id={`${fieldId}-hint`}>
        {t("admin.skills.takedownHint")} ({formatNumber(reason.trim().length)}/
        {formatNumber(maxReason)})
      </span>
      {error && (
        <p className="admin-card-alert" role="alert">
          {t(error)}
        </p>
      )}
      <div className="my-skills-card-actions">
        <button type="submit" disabled={saving}>
          {saving ? t("admin.skills.takingDown") : t("admin.skills.confirmTakedown")}
        </button>
        <button type="button" onClick={onCancel} disabled={saving}>
          {t("admin.skills.cancel")}
        </button>
      </div>
    </form>
  );
}

function SkillCard({ skill, onTakenDown }: { skill: AdminSkill; onTakenDown: () => void }) {
  const { t } = useI18n();
  const { date } = useDateTime();
  const [open, setOpen] = useState(false);
  const titleId = `skill-${skill.id}`;
  const takenDown = skill.status === "taken_down";
  return (
    <article className="my-skills-card">
      <span className="my-skills-card-icon">
        <Code2 size={19} aria-hidden="true" />
      </span>
      <div className="my-skills-card-main">
        <div className="my-skills-card-title">
          <AutoDir as="h3" id={titleId}>
            {skill.name}
          </AutoDir>
          <span className={`my-skills-status ${takenDown ? "is-stopped" : "is-ready"}`}>
            {takenDown ? t("admin.skills.takenDown") : t("admin.skills.published")}
          </span>
        </div>
        <div className="my-skills-card-meta">
          {skill.author_deleted || !skill.owner_email ? (
            <span>{t("admin.skills.authorDeleted")}</span>
          ) : (
            <span>{t("admin.skills.by", { email: skill.owner_email })}</span>
          )}
          <span>{t("admin.skills.created", { date: date(skill.created_at) })}</span>
          {skill.taken_down_at && (
            <span>{t("admin.skills.takenDownOn", { date: date(skill.taken_down_at) })}</span>
          )}
        </div>
        {skill.takedown_reason && (
          <AutoDir as="p">{t("admin.skills.reason", { reason: skill.takedown_reason })}</AutoDir>
        )}
        {open && (
          <TakedownForm skill={skill} onDone={onTakenDown} onCancel={() => setOpen(false)} />
        )}
      </div>
      {!takenDown && !open && (
        <div className="my-skills-card-actions">
          <button type="button" onClick={() => setOpen(true)} aria-describedby={titleId}>
            {t("admin.skills.takedown")}
          </button>
        </div>
      )}
    </article>
  );
}

export default function AdminSkillsPage() {
  const { t } = useI18n();
  const [status, setStatus] = useState<AdminSkillFilter>("all");
  const [done, setDone] = useState<string | null>(null);
  const load = useCallback(
    (api: AdminApi, query: { limit: number; offset: number }, signal: AbortSignal) =>
      api.skills({ ...query, status }, signal),
    [status],
  );
  const list = useAdminList(load, status);

  const toolbar = (
    <div className="my-skills-toolbar admin-toolbar">
      <label className="my-skills-filter">
        <span>{t("admin.skills.filter")}</span>
        <select
          value={status}
          onChange={(event) => {
            setDone(null);
            setStatus(event.target.value as AdminSkillFilter);
          }}
        >
          {filters.map((filter) => (
            <option key={filter.value} value={filter.value}>
              {t(filter.key)}
            </option>
          ))}
        </select>
      </label>
    </div>
  );

  return (
    <>
      {done && (
        <p className="my-skills-note" role="status">
          {t("admin.skills.takenDownDone", { name: done })}
        </p>
      )}
      <AdminList
        titleKey="admin.skills.title"
        emptyKey="admin.skills.empty"
        list={list}
        toolbar={toolbar}
      >
        {(items) =>
          items.map((skill) => (
            <SkillCard
              key={skill.id}
              skill={skill}
              onTakenDown={() => {
                setDone(skill.name);
                list.reload();
              }}
            />
          ))
        }
      </AdminList>
    </>
  );
}
