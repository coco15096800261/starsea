import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  accountLogout,
  announceProfileChanged,
  getAccountMe,
  getAccountStats,
  getAccountStatus,
  saveAccountProfile,
  type AccountProfile,
  type AccountStats,
  type AccountStatus,
} from "../api";
import { downscaleAvatar } from "../avatar";
import { PanelHead } from "./IntegrationsView";

// The account's own page: who you are on this account, and what it has spent.
// The four numbers come from the account service, which adds up every device's
// per-day token totals — the conversations themselves never leave a machine.
const CARD = "rounded-xl2 border border-line bg-panel";
const INPUT =
  "px-3 py-1.5 rounded-lg border border-line bg-paper text-ui text-ink outline-none focus:border-accent";
const BTN_ACCENT = "text-ui px-3 py-1.5 rounded-lg bg-accent text-white shrink-0 disabled:opacity-40";
const BTN_BORDERED =
  "text-ui px-3 py-1.5 rounded-lg border border-line bg-paper hover:border-lineStrong shrink-0";

const compact = (n: number, lang: string) => {
  if (lang.startsWith("zh") && n >= 10000) {
    const wan = n / 10000;
    return `${wan >= 10 ? Math.round(wan) : wan.toFixed(1).replace(/\.0$/, "")}万`;
  }
  return n.toLocaleString(lang || undefined);
};

export function ProfileView({ onOpenSettings }: { onOpenSettings: () => void }) {
  const { t, i18n } = useTranslation();
  const [status, setStatus] = useState<AccountStatus | null>(null);
  const [profile, setProfile] = useState<AccountProfile | null>(null);
  const [stats, setStats] = useState<AccountStats | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [signingOut, setSigningOut] = useState(false);

  const [nickname, setNickname] = useState("");
  const [label, setLabel] = useState("");
  const [bio, setBio] = useState("");
  const [avatar, setAvatar] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const refreshStatus = () =>
    getAccountStatus()
      .then(async (s) => {
        setStatus(s);
        if (!s.signed_in) return;
        const [me, st] = await Promise.all([getAccountMe(), getAccountStats()]);
        if (me.ok && me.profile) {
          setProfile(me.profile);
          setNickname(me.profile.nickname);
          setLabel(me.profile.label);
          setBio(me.profile.bio);
          setAvatar(me.profile.avatar);
        } else if (me.error) {
          setError(me.error);
        }
        if (st.ok) setStats(st);
        else if (st.error) setError(st.error);
      })
      .catch(() => setStatus(null));

  useEffect(() => {
    refreshStatus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const pickAvatar = async (file: File | undefined) => {
    if (!file) return;
    setError("");
    try {
      setAvatar(await downscaleAvatar(file));
    } catch {
      setError(t("profile.avatar_read_failed"));
    }
  };

  const save = async () => {
    setBusy(true);
    setError("");
    try {
      const res = await saveAccountProfile({ nickname: nickname.trim(), avatar, label: label.trim(), bio: bio.trim() });
      if (!res.ok || !res.profile) {
        setError(res.error || t("profile.save_failed"));
      } else {
        setProfile(res.profile);
        setEditing(false);
        announceProfileChanged();
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  };

  const signOut = async () => {
    setSigningOut(true);
    setError("");
    try {
      await accountLogout();
      // The server forgets the token and the backend clears the mirrored name/avatar,
      // so the sidebar drops back to "Local" as soon as it refetches.
      announceProfileChanged();
      await refreshStatus();
      setEditing(false);
    } catch (err) {
      setError(String(err));
    } finally {
      setSigningOut(false);
    }
  };

  if (status && !status.signed_in) {
    return (
      <main className="flex-1 min-w-0 flex bg-paper">
        <div className="flex-1 min-w-0 overflow-y-auto hairline-scroll">
          <div className="max-w-4xl mx-auto px-7 py-6">
            <PanelHead title={t("profile.title")} sub={t("profile.sub")} />
            <div className={CARD + " p-4"} data-testid="profile-need-login">
              <p className="text-ui text-ink">{t("profile.not_signed_in")}</p>
              <p className="text-meta text-muted mt-1">{t("profile.not_signed_in_help")}</p>
              <button className={BTN_ACCENT + " mt-3"} onClick={onOpenSettings}>
                {t("profile.go_sign_in")}
              </button>
            </div>
          </div>
        </div>
      </main>
    );
  }

  const tiles = [
    { value: stats ? compact(stats.total_1y, i18n.language) : "—", label: t("profile.stat_total") },
    {
      value: stats ? compact(stats.peak_tokens, i18n.language) : "—",
      label: t("profile.stat_peak"),
      note: stats?.peak_day || "",
    },
    { value: stats ? String(stats.streak_days) : "—", label: t("profile.stat_streak") },
    { value: stats ? String(stats.active_days) : "—", label: t("profile.stat_active_days") },
  ];

  return (
    <main className="flex-1 min-w-0 flex bg-paper">
      <div className="flex-1 min-w-0 overflow-y-auto hairline-scroll">
        <div className="max-w-4xl mx-auto px-7 py-6" data-testid="profile-page">
          <div className="flex items-start gap-4 mb-5">
            <span className="w-14 h-14 rounded-full overflow-hidden shrink-0 grid place-items-center border border-line bg-chromeHover text-title text-faint">
              {profile?.avatar ? (
                <img src={profile.avatar} alt="" className="w-full h-full object-cover" />
              ) : profile?.nickname ? (
                profile.nickname.slice(0, 1).toUpperCase()
              ) : (
                profile?.account.slice(0, 1).toUpperCase() || "?"
              )}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 flex-wrap">
                <h1 className="text-title font-semibold tracking-tight truncate">
                  {profile?.nickname || profile?.account || t("profile.anonymous")}
                </h1>
                {profile?.label ? (
                  <span className="text-meta px-2 py-0.5 rounded-full border border-line bg-panel text-muted">
                    {profile.label}
                  </span>
                ) : null}
              </div>
              <p className={"text-ui mt-0.5 " + (profile?.bio ? "text-ink" : "text-faint")}>
                {profile?.bio || t("profile.bio_unset")}
              </p>
            </div>
            {!editing && (
              <button className={BTN_BORDERED} onClick={() => setEditing(true)} data-testid="profile-edit">
                {t("profile.edit")}
              </button>
            )}
          </div>

          {editing ? (
            <div className={CARD + " p-4 mb-5"} data-testid="profile-editor">
              <div className="grid gap-2 max-w-lg">
                <label className="text-meta text-muted">
                  {t("profile.name")}
                  <input
                    className={INPUT + " w-full mt-1"}
                    value={nickname}
                    maxLength={40}
                    placeholder={t("profile.name_placeholder")}
                    onChange={(e) => setNickname(e.target.value)}
                  />
                </label>
                <label className="text-meta text-muted">
                  {t("profile.label")}
                  <input
                    className={INPUT + " w-full mt-1"}
                    value={label}
                    maxLength={24}
                    placeholder={t("profile.label_placeholder")}
                    onChange={(e) => setLabel(e.target.value)}
                  />
                </label>
                <label className="text-meta text-muted">
                  {t("profile.bio")}
                  <textarea
                    className={INPUT + " w-full mt-1 resize-y"}
                    rows={2}
                    maxLength={200}
                    value={bio}
                    placeholder={t("profile.bio_placeholder")}
                    onChange={(e) => setBio(e.target.value)}
                  />
                </label>
                <div className="flex items-center gap-2 mt-1">
                  <span className="w-10 h-10 rounded-full overflow-hidden shrink-0 grid place-items-center border border-line bg-chromeHover text-ui text-faint">
                    {avatar ? (
                      <img src={avatar} alt="" className="w-full h-full object-cover" />
                    ) : nickname.trim() ? (
                      nickname.trim().slice(0, 1).toUpperCase()
                    ) : (
                      "?"
                    )}
                  </span>
                  <button className={BTN_BORDERED} onClick={() => fileRef.current?.click()}>
                    {t("profile.choose_avatar")}
                  </button>
                  {avatar && (
                    <button className={BTN_BORDERED} onClick={() => setAvatar("")}>
                      {t("profile.remove_avatar")}
                    </button>
                  )}
                  <input
                    ref={fileRef}
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={(e) => void pickAvatar(e.target.files?.[0])}
                  />
                </div>
              </div>
              <p className="text-meta text-faint mt-3">{t("profile.account_unchanged", { account: profile?.account || "" })}</p>
              <div className="flex items-center gap-2 mt-3">
                <button className={BTN_ACCENT} disabled={busy} onClick={() => void save()} data-testid="profile-save">
                  {busy ? t("profile.saving") : t("profile.save")}
                </button>
                <button
                  className={BTN_BORDERED}
                  disabled={busy}
                  onClick={() => {
                    setEditing(false);
                    setNickname(profile?.nickname || "");
                    setLabel(profile?.label || "");
                    setBio(profile?.bio || "");
                    setAvatar(profile?.avatar || "");
                  }}
                >
                  {t("profile.cancel")}
                </button>
              </div>
            </div>
          ) : null}

          <div className={CARD + " p-5"} data-testid="profile-stats">
            <div className="flex items-baseline justify-between gap-4 mb-4">
              <h2 className="text-ui font-semibold text-ink">{t("profile.usage_title")}</h2>
              <span className="text-meta text-muted">
                {stats
                  ? t("profile.devices", { n: stats.devices, since: stats.window_start })
                  : t("profile.loading")}
              </span>
            </div>
            <div className="grid grid-cols-4 gap-4">
              {tiles.map((tile) => (
                <div key={tile.label} className="text-center">
                  <div className="text-title font-semibold text-ink tabular-nums">{tile.value}</div>
                  <div className="text-meta text-muted mt-1">{tile.label}</div>
                  {tile.note ? <div className="text-meta text-faint mt-0.5">{tile.note}</div> : null}
                </div>
              ))}
            </div>
          </div>

          <div className={CARD + " mt-5 p-4"} data-testid="profile-session">
            <div className="flex items-center justify-between gap-4">
              <div className="min-w-0">
                <div className="text-ui font-medium text-ink">{t("profile.session_title")}</div>
                <p className="text-meta text-muted mt-0.5">{t("profile.session_note")}</p>
              </div>
              <button
                className={BTN_BORDERED + " text-warnInk"}
                disabled={signingOut}
                onClick={() => void signOut()}
                data-testid="profile-sign-out"
              >
                {t("profile.sign_out")}
              </button>
            </div>
          </div>

          {error && <p className="text-ui text-warnInk mt-3">{error}</p>}
        </div>
      </div>
    </main>
  );
}
