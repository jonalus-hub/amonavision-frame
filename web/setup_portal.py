"""Set-up portal: the page a phone gets on the frame's own Wi-Fi hotspot.

Started and stopped by the set-up daemon (amonavision-setup-portal.service,
as the app user, on http://10.42.0.1/ while the hotspot is up). Any other URL
redirects here, so phones show their "sign in to network" prompt.

- Wi-Fi network and Wi-Fi country, Tailscale: handed to the daemon (root) as
  validated requests (app/netsetup/common.py).
- Telegram bot (token, family group, admin chat) and the dashboard password:
  written to the app's .env here, then the frame is restarted by the daemon.

Secrets already set are never shown, only whether they are set. Only people on
the hotspot can reach the page, and joining it needs the password shown on the
frame's own screen.
"""

from __future__ import annotations

import argparse
import re
import secrets
import sys
from pathlib import Path

from flask import Flask, redirect, render_template, request, session

ROOT = Path(__file__).resolve().parents[1]
# Run as a script (the unit does), web/ is first on sys.path and "import app"
# would find web/app.py — the dashboard — before the app/ package (which has no
# __init__.py). Take web/ off the path and put the project root first.
sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != Path(__file__).resolve().parent]
sys.path.insert(0, str(ROOT))

from app.netsetup import common, envfile  # noqa: E402

BOT_TOKEN = re.compile(r"\d{5,12}:[A-Za-z0-9_-]{30,60}")
CHAT_ID = re.compile(r"-?\d{4,20}")
COUNTRIES = ["ES", "DE", "FR", "IT", "PT", "GB", "IE", "NL", "BE", "AT", "CH", "US"]

T = {
    "es": {
        "title": "Configurar AmonaVision", "intro": "Desde aquí puedes conectar el marco a una red Wi-Fi y cambiar sus ajustes.",
        "status": "Estado", "mode_hotspot_offline": "El marco no encuentra ninguna red Wi-Fi conocida.",
        "mode_hotspot_manual": "Modo configuración activado con los botones.",
        "saved": "Redes guardadas", "none": "ninguna",
        "wifi": "Red Wi-Fi", "network": "Red", "other": "Otra (escribe el nombre)", "name": "Nombre de la red",
        "password": "Contraseña", "open_hint": "Déjala vacía si la red es abierta.",
        "connect": "Guardar y conectar", "country": "País del Wi-Fi", "country_hint": "Código de 2 letras: ES, DE, FR…",
        "save": "Guardar", "bot": "Bot de Telegram", "token": "Token del bot", "group": "ID del grupo familiar",
        "admin": "ID del chat de administración (opcional)", "set": "configurado", "unset": "sin configurar",
        "keep_hint": "Deja un campo vacío para no cambiarlo.", "bot_hint": "Al guardar, el marco se reinicia (unos segundos).",
        "tailscale": "Tailscale", "authkey": "Clave de autorización (tskey-…)", "hostname": "Nombre de la máquina",
        "ts_hint": "Si el marco no tiene internet ahora, se aplicará en cuanto se conecte.",
        "ts_pending": "pendiente: se aplicará al conectarse", "panel": "Contraseña del panel web",
        "new_pw": "Nueva contraseña (mín. 8 caracteres)", "repeat": "Repítela", "exit": "Salir del modo configuración",
        "exit_hint": "El marco dejará el punto de acceso y volverá a su red.",
        "connecting_title": "Conectando…", "connecting": "El marco está conectándose a «{ssid}». Este punto de acceso desaparecerá unos segundos.",
        "connecting_ok": "Si conecta, el marco vuelve a mostrar las fotos y ya no verás la red {hotspot}.",
        "connecting_fail": "Si la contraseña no era correcta, la red {hotspot} volverá en un minuto: conéctate otra vez y entra en {url} para ver el error.",
        "left": "Saliendo del modo configuración…",
        "r_connected": "Conectado a «{ssid}».", "r_no_connect": "No se pudo conectar a «{ssid}». Revisa la contraseña.",
        "r_saved": "Guardado.", "r_pending": "Guardado. Se aplicará cuando el marco tenga internet.",
        "r_failed": "No se pudo aplicar.", "r_restarted": "Ajustes guardados. El marco se está reiniciando.",
        "e_ssid": "Escribe el nombre de la red.", "e_password": "La contraseña Wi-Fi debe tener entre 8 y 63 caracteres (sin acentos ni ñ).",
        "e_country": "El país son 2 letras, por ejemplo ES.", "e_token": "El token no parece válido (123456789:AA…).",
        "e_chat": "Los ID de chat son números (los de grupo empiezan por -100).", "e_authkey": "La clave debe empezar por tskey-.",
        "e_hostname": "Nombre: minúsculas, números y guiones.", "e_pw_short": "La contraseña es demasiado corta.",
        "e_pw_match": "Las contraseñas no coinciden.", "e_nothing": "No has cambiado nada.", "e_csrf": "La página caducó: vuelve a intentarlo.",
        "e_interp": "La contraseña no puede contener «${».",
    },
    "en": {
        "title": "Set up AmonaVision", "intro": "Connect the frame to a Wi-Fi network and change its settings.",
        "status": "Status", "mode_hotspot_offline": "The frame can't find any known Wi-Fi network.",
        "mode_hotspot_manual": "Set-up mode started with the buttons.",
        "saved": "Saved networks", "none": "none",
        "wifi": "Wi-Fi network", "network": "Network", "other": "Other (type its name)", "name": "Network name",
        "password": "Password", "open_hint": "Leave empty for an open network.",
        "connect": "Save and connect", "country": "Wi-Fi country", "country_hint": "2-letter code: ES, DE, FR…",
        "save": "Save", "bot": "Telegram bot", "token": "Bot token", "group": "Family group ID",
        "admin": "Admin chat ID (optional)", "set": "set", "unset": "not set",
        "keep_hint": "Leave a field empty to keep it.", "bot_hint": "Saving restarts the frame (a few seconds).",
        "tailscale": "Tailscale", "authkey": "Auth key (tskey-…)", "hostname": "Machine name",
        "ts_hint": "If the frame has no internet right now, it is applied as soon as it connects.",
        "ts_pending": "pending: applied once online", "panel": "Dashboard password",
        "new_pw": "New password (min. 8 characters)", "repeat": "Repeat it", "exit": "Leave set-up mode",
        "exit_hint": "The frame drops the hotspot and goes back to its network.",
        "connecting_title": "Connecting…", "connecting": "The frame is joining “{ssid}”. This hotspot goes away for a few seconds.",
        "connecting_ok": "If it works, the frame shows its photos again and the {hotspot} network is gone.",
        "connecting_fail": "If the password was wrong, {hotspot} comes back within a minute: join it again and open {url} to see the error.",
        "left": "Leaving set-up mode…",
        "r_connected": "Connected to “{ssid}”.", "r_no_connect": "Couldn't join “{ssid}”. Check the password.",
        "r_saved": "Saved.", "r_pending": "Saved. Applied once the frame is online.",
        "r_failed": "Couldn't apply it.", "r_restarted": "Settings saved. The frame is restarting.",
        "e_ssid": "Type the network name.", "e_password": "Wi-Fi passwords are 8 to 63 plain characters.",
        "e_country": "The country is 2 letters, e.g. DE.", "e_token": "That doesn't look like a bot token (123456789:AA…).",
        "e_chat": "Chat IDs are numbers (group IDs start with -100).", "e_authkey": "The key starts with tskey-.",
        "e_hostname": "Name: lower-case letters, digits and hyphens.", "e_pw_short": "The password is too short.",
        "e_pw_match": "The passwords don't match.", "e_nothing": "Nothing changed.", "e_csrf": "The page expired: try again.",
        "e_interp": "The password can't contain “${”.",
    },
    "de": {
        "title": "AmonaVision einrichten", "intro": "Verbinde den Rahmen mit einem WLAN und ändere seine Einstellungen.",
        "status": "Status", "mode_hotspot_offline": "Der Rahmen findet kein bekanntes WLAN.",
        "mode_hotspot_manual": "Einrichtungsmodus über die Tasten gestartet.",
        "saved": "Gespeicherte Netze", "none": "keine",
        "wifi": "WLAN", "network": "Netz", "other": "Anderes (Namen eingeben)", "name": "Netzname",
        "password": "Passwort", "open_hint": "Leer lassen bei offenem Netz.",
        "connect": "Speichern und verbinden", "country": "WLAN-Land", "country_hint": "2 Buchstaben: DE, ES, FR…",
        "save": "Speichern", "bot": "Telegram-Bot", "token": "Bot-Token", "group": "ID der Familiengruppe",
        "admin": "ID des Admin-Chats (optional)", "set": "gesetzt", "unset": "nicht gesetzt",
        "keep_hint": "Leere Felder bleiben unverändert.", "bot_hint": "Beim Speichern startet der Rahmen neu (ein paar Sekunden).",
        "tailscale": "Tailscale", "authkey": "Auth-Key (tskey-…)", "hostname": "Gerätename",
        "ts_hint": "Hat der Rahmen gerade kein Internet, wird es angewendet, sobald er online ist.",
        "ts_pending": "ausstehend: wird online angewendet", "panel": "Passwort des Web-Panels",
        "new_pw": "Neues Passwort (mind. 8 Zeichen)", "repeat": "Wiederholen", "exit": "Einrichtungsmodus beenden",
        "exit_hint": "Der Rahmen beendet den Hotspot und geht zurück in sein Netz.",
        "connecting_title": "Verbinde…", "connecting": "Der Rahmen verbindet sich mit „{ssid}“. Dieser Hotspot verschwindet ein paar Sekunden.",
        "connecting_ok": "Klappt es, zeigt der Rahmen wieder Fotos und {hotspot} ist weg.",
        "connecting_fail": "War das Passwort falsch, kommt {hotspot} in einer Minute zurück: erneut verbinden und {url} öffnen.",
        "left": "Einrichtungsmodus wird beendet…",
        "r_connected": "Mit „{ssid}“ verbunden.", "r_no_connect": "Keine Verbindung mit „{ssid}“. Passwort prüfen.",
        "r_saved": "Gespeichert.", "r_pending": "Gespeichert. Wird angewendet, sobald der Rahmen online ist.",
        "r_failed": "Konnte nicht angewendet werden.", "r_restarted": "Gespeichert. Der Rahmen startet neu.",
        "e_ssid": "Netznamen eingeben.", "e_password": "WLAN-Passwörter haben 8 bis 63 einfache Zeichen.",
        "e_country": "Das Land sind 2 Buchstaben, z. B. DE.", "e_token": "Das sieht nicht wie ein Bot-Token aus (123456789:AA…).",
        "e_chat": "Chat-IDs sind Zahlen (Gruppen beginnen mit -100).", "e_authkey": "Der Key beginnt mit tskey-.",
        "e_hostname": "Name: Kleinbuchstaben, Ziffern, Bindestriche.", "e_pw_short": "Das Passwort ist zu kurz.",
        "e_pw_match": "Die Passwörter stimmen nicht überein.", "e_nothing": "Nichts geändert.", "e_csrf": "Seite abgelaufen: bitte erneut.",
        "e_interp": "Das Passwort darf kein „${“ enthalten.",
    },
}

ERROR_CODES = {"bad_ssid": "e_ssid", "bad_password": "e_password", "bad_country": "e_country",
               "bad_authkey": "e_authkey", "bad_hostname": "e_hostname"}


def lang() -> str:
    best = request.accept_languages.best_match(["es", "en", "de"])
    return best or "es"


def create_app(app_dir: Path = ROOT) -> Flask:
    app = Flask(__name__, template_folder=str(ROOT / "web" / "templates"))
    app.secret_key = secrets.token_bytes(32)      # sessions only live while the hotspot does
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024   # forms are tiny; refuse anything big
    env_path = Path(app_dir) / ".env"

    def t() -> dict:
        return T[lang()]

    def flash(kind: str, text: str) -> None:
        session.setdefault("msgs", []).append([kind, text])
        session.modified = True

    def csrf_token() -> str:
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return session["csrf"]

    @app.before_request
    def check_csrf():
        if request.method == "POST":
            sent = request.form.get("csrf", "")
            expected = session.get("csrf", "")
            if not sent or not secrets.compare_digest(sent.encode(), expected.encode()):
                flash("error", t()["e_csrf"])
                return redirect("/", 303)

    def submit(action: str, **data) -> str | None:
        """Queue a daemon request; on a validation error flash it and return None."""
        try:
            return common.submit_request(action, **data)
        except ValueError as e:
            flash("error", t()[ERROR_CODES.get(str(e), "r_failed")])
        except OSError:                 # run dir missing or not writable: daemon not set up
            flash("error", t()["r_failed"])
        return None

    def view_state() -> dict:
        """The daemon's state, with anything malformed dropped (the page must always render)."""
        st = common.read_state()
        scan = [n for n in st.get("scan") or [] if isinstance(n, dict) and isinstance(n.get("ssid"), str)
                and n.get("ssid")] if isinstance(st.get("scan"), list) else []
        saved = [x for x in st.get("saved") or [] if isinstance(x, str)] if isinstance(st.get("saved"), list) else []
        ts = st.get("tailscale") if isinstance(st.get("tailscale"), dict) else {}
        res = st.get("last_result") if isinstance(st.get("last_result"), dict) else {}
        return {**st, "scan": scan, "saved": saved, "tailscale": ts, "last_result": res,
                "ssid": st.get("ssid") if isinstance(st.get("ssid"), str) else None}

    @app.get("/")
    def index():
        st = view_state()
        res = st["last_result"]
        seen = session.get("seen_result")
        if res and res.get("at") != seen and res.get("action") in ("wifi", "country", "tailscale"):
            session["seen_result"] = res.get("at")
            key = "r_" + str(res.get("code"))
            if key in t():
                flash("ok" if res.get("ok") else "error", t()[key].format(ssid=str(res.get("ssid", ""))))
        msgs = session.pop("msgs", [])
        bot = {k: envfile.has_key(env_path, k)
               for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_GROUP_CHAT_ID", "TELEGRAM_ADMIN_CHAT_ID", "WEB_PASSWORD")}
        return render_template("setup_portal.html", t=t(), lang=lang(), st=st, msgs=msgs, bot=bot,
                               csrf=csrf_token(), countries=COUNTRIES)

    @app.post("/wifi")
    def wifi():
        # From the list: exactly as the network broadcasts it (leading/trailing spaces are
        # legal in an SSID). Typed by hand: trimmed, stray spaces are far more likely.
        ssid = request.form.get("ssid_other", "").strip() or request.form.get("ssid", "")
        if submit("wifi", ssid=ssid, password=request.form.get("password", "")) is None:
            return redirect("/", 303)
        st = view_state()
        return render_template("setup_portal_wait.html", t=t(), lang=lang(), ssid=ssid,
                               hotspot=st.get("ssid") or "AmonaVision", url=common.HOTSPOT_URL)

    @app.post("/country")
    def country():
        if submit("country", country=request.form.get("country", "").strip().upper()):
            flash("ok", t()["r_saved"])
        return redirect("/", 303)

    @app.post("/tailscale")
    def tailscale():
        if submit("tailscale", authkey=request.form.get("authkey", "").strip(),
                  hostname=request.form.get("hostname", "").strip().lower()):
            flash("ok", t()["r_saved"])
        return redirect("/", 303)

    @app.post("/bot")
    def bot():
        updates = {}
        token = request.form.get("token", "").strip()
        group = request.form.get("group", "").strip()
        admin = request.form.get("admin", "").strip()
        if token:
            if not BOT_TOKEN.fullmatch(token):
                flash("error", t()["e_token"])
                return redirect("/", 303)
            updates["TELEGRAM_BOT_TOKEN"] = token
        for key, value in (("TELEGRAM_GROUP_CHAT_ID", group), ("TELEGRAM_ADMIN_CHAT_ID", admin)):
            if value:
                if not CHAT_ID.fullmatch(value):
                    flash("error", t()["e_chat"])
                    return redirect("/", 303)
                updates[key] = value
        return save_env(updates)

    @app.post("/panel")
    def panel():
        pw, again = request.form.get("web_password", ""), request.form.get("web_password2", "")
        if len(pw) < 8:
            flash("error", t()["e_pw_short"])
            return redirect("/", 303)
        if pw != again:
            flash("error", t()["e_pw_match"])
            return redirect("/", 303)
        if "${" in pw:
            flash("error", t()["e_interp"])
            return redirect("/", 303)
        return save_env({"WEB_PASSWORD": pw})

    def save_env(updates: dict):
        if not updates:
            flash("error", t()["e_nothing"])
            return redirect("/", 303)
        try:
            envfile.update_env(env_path, updates)
        except (OSError, ValueError):
            flash("error", t()["r_failed"])
            return redirect("/", 303)
        if submit("restart_app"):
            flash("ok", t()["r_restarted"])
        return redirect("/", 303)

    @app.post("/exit")
    def exit_setup():
        submit("exit_setup")
        return render_template("setup_portal_wait.html", t=t(), lang=lang(), ssid=None,
                               hotspot="", url=common.HOTSPOT_URL)

    # Captive portal: anything else (phones' connectivity checks too) lands on the page
    @app.errorhandler(404)
    @app.errorhandler(405)
    def elsewhere(_e):
        return redirect(common.HOTSPOT_URL, 302)

    return app


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=common.HOTSPOT_IP)
    ap.add_argument("--port", type=int, default=80)
    args = ap.parse_args()
    create_app().run(host=args.host, port=args.port, threaded=True)


if __name__ == "__main__":
    main()
