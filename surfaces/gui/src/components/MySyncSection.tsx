import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  getMySyncStatus,
  mySyncLogin,
  mySyncLogout,
  mySyncNow,
  type MySyncStatus,
} from "../api";

// Settings ▸ Sync: a service the user hosts themselves. Conversations + three
// settings files travel; secrets.json never does (the backend enforces the list).
const CARD = "rounded-xl2 border border-line bg-panel";
const INPUT =
  "px-3 py-1.5 rounded-lg border border-line bg-paper text-ui text-ink outline-none focus:border-accent";
const BTN = "text-ui px-3 py-1.5 rounded-lg bg-accent text-white disabled:opacity-50";
const BTN2 =
  "text-ui px-3 py-1.5 rounded-lg border border-line bg-panel text-ink hover:bg-paper disabled:opacity-50";

export function MySyncSection() {
  const { t } = useTranslation();
  const [status, setStatus] = useState<MySyncStatus | null>(null);
  const [server, setServer] = useState("http://127.0.0.1:8787");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const refresh = () =>
    getMySyncStatus()
      .then((s) => {
        setStatus(s);
        if (s.server) setServer(s.server);
        if (s.username) setUsername(s.username);
      })
      .catch(() => setStatus(null));

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const runLogin = async (register: boolean) => {
    setBusy(true);
    setError("");
    setMsg("");
    try {
      const saved = await mySyncLogin(server, username, password, register);
      if (!saved.ok) {
        setError(saved.error || "登录失败");
      } else {
        await refresh();
        setPassword("");
        setMsg(register ? "注册成功，已登录" : "已登录");
      }
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  };

  const runSync = async () => {
    setBusy(true);
    setError("");
    setMsg(t("mysync.syncing"));
    try {
      const res = await mySyncNow();
      if (!res.ok) {
        setError(res.error || "同步失败");
        setMsg("");
      } else {
        setMsg(
          t("mysync.done", {
            ps: res.pushed_sessions ?? 0,
            pg: res.pushed_settings ?? 0,
            ls: res.pulled_sessions ?? 0,
            lg: res.pulled_settings ?? 0,
          }),
        );
        await refresh();
      }
    } catch (err) {
      setError(String(err));
      setMsg("");
    } finally {
      setBusy(false);
    }
  };

  const runLogout = async () => {
    setBusy(true);
    setError("");
    setMsg("");
    try {
      await mySyncLogout();
      await refresh();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  };

  const lastSync =
    status?.last_sync && status.last_sync > 0
      ? t("mysync.last_sync", {
          time: new Date(status.last_sync * 1000).toLocaleString(),
        })
      : t("mysync.never");

  return (
    <section>
      <div className="mb-4">
        <h2 className="text-title font-semibold tracking-tight">{t("mysync.title")}</h2>
        <p className="text-ui text-muted mt-0.5">{t("mysync.sub")}</p>
      </div>

      <div className={CARD + " p-4"}>
        {status?.configured ? (
          <>
            <p className="text-ui text-ink mb-1">
              {t("mysync.configured", { name: status.username, server: status.server })}
            </p>
            <p className="text-meta text-muted mb-3">{lastSync}</p>
            <div className="flex items-center gap-2">
              <button className={BTN} disabled={busy} onClick={runSync}>
                {busy ? t("mysync.syncing") : t("mysync.sync_now")}
              </button>
              <button className={BTN2} disabled={busy} onClick={runLogout}>
                {t("mysync.sign_out")}
              </button>
            </div>
          </>
        ) : (
          <>
            <p className="text-meta text-muted mb-3">{t("mysync.not_configured")}</p>
            <div className="grid gap-2 max-w-md">
              <label className="text-meta text-muted">
                {t("mysync.server")}
                <input
                  className={INPUT + " w-full mt-1"}
                  value={server}
                  placeholder={t("mysync.server_placeholder")}
                  onChange={(e) => setServer(e.target.value)}
                />
              </label>
              <label className="text-meta text-muted">
                {t("mysync.username")}
                <input
                  className={INPUT + " w-full mt-1"}
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                />
              </label>
              <label className="text-meta text-muted">
                {t("mysync.password")}
                <input
                  className={INPUT + " w-full mt-1"}
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </label>
            </div>
            <div className="flex items-center gap-2 mt-3">
              <button className={BTN} disabled={busy} onClick={() => void runLogin(false)}>
                {t("mysync.sign_in")}
              </button>
              <button className={BTN2} disabled={busy} onClick={() => void runLogin(true)}>
                {t("mysync.register")}
              </button>
            </div>
          </>
        )}
      </div>

      {msg && <p className="text-ui text-ok mt-3">{msg}</p>}
      {error && <p className="text-ui text-warnInk mt-3">{error}</p>}
      <p className="text-meta text-faint mt-4">{t("mysync.secret_note")}</p>
    </section>
  );
}