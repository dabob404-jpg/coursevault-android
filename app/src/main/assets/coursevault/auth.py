"""Accounts (email+password, Google sign-in) and Google Drive backup for CourseVault."""
import hashlib, hmac, json, os, re, secrets, shutil, smtplib, tempfile, threading, time, urllib.error, urllib.parse, urllib.request, uuid, zipfile
from email.message import EmailMessage
from pathlib import Path

from flask import Blueprint, g, jsonify, redirect, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

DATA_DIR = Path(os.environ.get("COURSEVAULT_DATA_DIR", Path(__file__).resolve().parent))
DATA_DIR.mkdir(parents=True, exist_ok=True)
USERS_FILE = DATA_DIR / "users.json"
SCOPES = "openid email profile https://www.googleapis.com/auth/drive.appdata"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.appdata"
BACKUP_NAME = "coursevault-backup.zip"
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ulock = threading.RLock()
fails = {}
bp = Blueprint("auth", __name__)


def err(msg, code=400): return jsonify(error=msg), code


def secret():
    f = DATA_DIR / "secret.key"
    if not f.exists():
        f.write_text(secrets.token_hex(32)); os.chmod(f, 0o600)
    return f.read_text().strip()


# ---------- user store ----------
def load_users():
    try: return json.loads(USERS_FILE.read_text("utf-8"))
    except (FileNotFoundError, ValueError): return {"users": []}


def save_users(d):
    tmp = USERS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2), "utf-8")
    os.replace(tmp, USERS_FILE)
    try: os.chmod(USERS_FILE, 0o600)
    except OSError: pass


def get_user(uid):
    return next((u for u in load_users()["users"] if u["id"] == uid), None)


def find_email(email):
    return next((u for u in load_users()["users"] if u["email"] == email), None)


def update_user(uid, **kw):
    with ulock:
        d = load_users()
        for u in d["users"]:
            if u["id"] == uid: u.update(kw)
        save_users(d)


def user_root(uid):
    p = DATA_DIR / "users" / uid
    (p / "uploads").mkdir(parents=True, exist_ok=True)
    return p


def adopt_legacy(uid):
    """The first account inherits data created before accounts existed."""
    root, old = user_root(uid), DATA_DIR / "data.json"
    if old.exists(): shutil.move(str(old), str(root / "data.json"))
    ou = DATA_DIR / "uploads"
    if ou.is_dir():
        for p in ou.iterdir():
            if p.name != ".gitkeep": shutil.move(str(p), str(root / "uploads" / p.name))


def create_user(email, name, pw=None, verified=True):
    with ulock:
        d = load_users(); first = not d["users"]
        u = {"id": uuid.uuid4().hex[:12], "email": email, "name": name,
             "pw": generate_password_hash(pw) if pw else None, "verified": verified, "created": int(time.time())}
        d["users"].append(u); save_users(d)
    if first: adopt_legacy(u["id"])
    return u


def start(u):
    update_user(u["id"], logins=u.get("logins", 0) + 1, last=int(time.time()), prev=u.get("last"))
    session.clear(); session["uid"] = u["id"]; session.permanent = True


# ---------- email + password ----------
@bp.get("/login")
@bp.get("/reset")
def login_page():
    if request.path == "/login" and session.get("uid") and get_user(session["uid"]): return redirect("/")
    return render_template("login.html")


# ---------- email (verification + password reset) ----------
def smtp_cfg():
    h, u, p = (os.environ.get(f"COURSEVAULT_SMTP_{k}") for k in ("HOST", "USER", "PASS"))
    if not (h and u and p): return None
    return h, u, p, int(os.environ.get("COURSEVAULT_SMTP_PORT", "587")), os.environ.get("COURSEVAULT_SMTP_FROM") or u


def send_mail(to, subject, text, link):
    c = smtp_cfg()
    if not c:  # no mail server: the phone's owner gets the link in the Termux terminal
        print(f"\n[CourseVault] Email isn't set up. {subject} for {to}:\n  {link}\n", flush=True)
        return False
    def go():
        try:
            m = EmailMessage(); m["Subject"], m["From"], m["To"] = subject, f"CourseVault <{c[4]}>", to
            m.set_content(f"{text}\n\n{link}\n\nIf you didn't ask for this, you can ignore this email.")
            with (smtplib.SMTP_SSL if c[3] == 465 else smtplib.SMTP)(c[0], c[3], timeout=30) as s:
                if c[3] != 465: s.starttls()
                s.login(c[1], c[2]); s.send_message(m)
        except Exception as e: print("[CourseVault] Couldn't send email:", e, flush=True)
    threading.Thread(target=go, daemon=True).start()
    return True


def make_token(uid, kind, ttl):
    t = secrets.token_urlsafe(32)
    update_user(uid, **{kind: {"h": hashlib.sha256(t.encode()).hexdigest(), "exp": time.time() + ttl}})
    return t


def use_token(kind, t):
    h = hashlib.sha256(str(t).encode()).hexdigest()
    for u in load_users()["users"]:
        x = u.get(kind)
        if x and hmac.compare_digest(x["h"], h) and x["exp"] > time.time():
            update_user(u["id"], **{kind: None}); return u


def send_verify(u):
    send_mail(u["email"], "Verify your CourseVault account", "Welcome to CourseVault! Confirm your email to start using your account.",
              request.host_url.rstrip("/") + "/verify?token=" + make_token(u["id"], "vtok", 86400))


def throttle(key, limit=5):
    recent = [t for t in fails.get(key, []) if time.time() - t < 300]
    fails[key] = recent + [time.time()]
    return len(recent) >= limit


@bp.get("/api/auth/config")
def config():
    return jsonify(apk=bool(os.environ.get("COURSEVAULT_APK")))


@bp.post("/api/auth/signup")
def signup():
    j = request.get_json(silent=True) or {}
    email, pw, name = str(j.get("email", "")).strip().lower(), str(j.get("password", "")), str(j.get("name", "")).strip()[:60]
    if not EMAIL.match(email): return err("Enter a valid email address.")
    if len(pw) < 8: return err("Password must be at least 8 characters.")
    if find_email(email): return err("An account with this email already exists. Log in instead.", 409)
    needs = bool(smtp_cfg())
    u = create_user(email, name or email.split("@")[0], pw, verified=not needs)
    if needs:
        send_verify(u)
        return jsonify(verify=True, message="Account created. Check your email for a verification link, then log in."), 201
    start(u)
    return jsonify(ok=True), 201


@bp.post("/api/auth/login")
def login():
    j = request.get_json(silent=True) or {}
    email, pw = str(j.get("email", "")).strip().lower(), str(j.get("password", ""))
    if len([t for t in fails.get(email, []) if time.time() - t < 300]) >= 5: return err("Too many attempts. Try again in a few minutes.", 429)
    u = find_email(email)
    if not u or not u.get("pw") or not check_password_hash(u["pw"], pw):
        fails[email] = [t for t in fails.get(email, []) if time.time() - t < 300] + [time.time()]
        if u and not u.get("pw"): return err("This account uses Google. Choose Continue with Google.", 401)
        return err("Wrong email or password.", 401)
    if not u.get("verified", True):
        send_verify(u)
        return err("Please verify your email first. We've sent you a new link.", 403)
    fails.pop(email, None); start(u)
    return jsonify(ok=True)


@bp.post("/api/auth/forgot")
def forgot():
    email = str((request.get_json(silent=True) or {}).get("email", "")).strip().lower()
    if not EMAIL.match(email): return err("Enter a valid email address.")
    if throttle("f:" + email, 3): return err("Too many requests. Try again in a few minutes.", 429)
    u = find_email(email)
    if u:
        path = "/reset?token=" + make_token(u["id"], "rtok", 3600)
        send_mail(email, "Reset your CourseVault password", "Use this link to choose a new password. It works for one hour.", request.host_url.rstrip("/") + path)
        if os.environ.get("COURSEVAULT_APK") and not smtp_cfg():  # the Android app has no terminal, so reset on-device
            return jsonify(message="Email isn't available in this app, so you can set a new password right here.", link=path)
    hint = "" if smtp_cfg() or os.environ.get("COURSEVAULT_APK") else " Email isn't set up on this server, so the link was printed in the Termux terminal."
    return jsonify(message="If that email has an account, a reset link is on its way." + hint)


@bp.post("/api/auth/reset")
def reset():
    j = request.get_json(silent=True) or {}
    pw = str(j.get("password", ""))
    if len(pw) < 8: return err("Password must be at least 8 characters.")
    u = use_token("rtok", j.get("token", ""))
    if not u: return err("This reset link is invalid or has expired. Request a new one.")
    update_user(u["id"], pw=generate_password_hash(pw), verified=True); fails.pop(u["email"], None)
    return jsonify(ok=True)


@bp.get("/verify")
def verify():
    u = use_token("vtok", request.args.get("token", ""))
    if u:
        update_user(u["id"], verified=True)
        return redirect("/login?ok=" + urllib.parse.quote("Email verified. You can log in now."))
    return redirect("/login?error=" + urllib.parse.quote("That verification link is invalid or has expired."))


@bp.post("/api/auth/logout")
def logout():
    session.clear(); return jsonify(ok=True)


@bp.get("/api/me")
def me():
    u = get_user(g.uid)
    return jsonify(email=u["email"], name=u["name"], google=bool(gcfg()), drive=bool(u.get("refresh")), auto=u.get("auto", True),
                   backup_at=u.get("backup_at"), logins=u.get("logins", 1), prev=u.get("prev"))


# ---------- Google OAuth ----------
def gcfg():
    cid, sec = os.environ.get("COURSEVAULT_GOOGLE_CLIENT_ID"), os.environ.get("COURSEVAULT_GOOGLE_CLIENT_SECRET")
    f = DATA_DIR / "google.json"
    if not cid and f.exists():
        try: j = json.loads(f.read_text()); cid, sec = j.get("client_id"), j.get("client_secret")
        except ValueError: pass
    return (cid, sec) if cid and sec else None


def redirect_uri(): return request.host_url.rstrip("/") + "/auth/google/callback"


def _req(url, data=None, headers=None, method=None, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers or {}, method=method), timeout=timeout) as r:
        return r.read(), r.headers


def post_form(url, form): return json.loads(_req(url, urllib.parse.urlencode(form).encode())[0])
def get_json(url, tok): return json.loads(_req(url, headers={"Authorization": "Bearer " + tok})[0])


@bp.get("/auth/google")
def google_start():
    c = gcfg()
    if not c: return redirect("/login?error=" + urllib.parse.quote("Google sign-in isn't set up yet. See the README."))
    session["gstate"] = state = secrets.token_urlsafe(16)
    session["glink"] = bool(session.get("uid")) and request.args.get("link") == "1"
    q = urllib.parse.urlencode({"client_id": c[0], "redirect_uri": redirect_uri(), "response_type": "code", "scope": SCOPES,
                                "access_type": "offline", "prompt": "consent", "state": state})
    return redirect("https://accounts.google.com/o/oauth2/v2/auth?" + q)


@bp.get("/auth/google/callback")
def google_cb():
    c, link = gcfg(), session.pop("glink", False)
    back = ("/" if link else "/login") + "?error="
    if not c or "code" not in request.args or request.args.get("state") != session.pop("gstate", None):
        return redirect(back + urllib.parse.quote("Google sign-in was cancelled or failed."))
    try:
        tok = post_form("https://oauth2.googleapis.com/token", {"code": request.args["code"], "client_id": c[0], "client_secret": c[1],
                                                                 "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})
        info = get_json("https://openidconnect.googleapis.com/v1/userinfo", tok["access_token"])
    except Exception:
        return redirect(back + urllib.parse.quote("Couldn't reach Google. Check your internet connection."))
    email = str(info.get("email", "")).lower()
    if not email or not info.get("email_verified"):
        return redirect(back + urllib.parse.quote("Your Google email isn't verified."))
    fields = {"verified": True, "access": tok["access_token"], "exp": time.time() + tok.get("expires_in", 3600) - 60}
    if tok.get("refresh_token") and DRIVE_SCOPE in tok.get("scope", ""): fields["refresh"] = tok["refresh_token"]
    cur = get_user(session.get("uid", ""))
    if link and cur:
        update_user(cur["id"], **fields)
    else:
        u = find_email(email) or create_user(email, info.get("name") or email.split("@")[0])
        update_user(u["id"], **fields); start(get_user(u["id"]))
    return redirect("/")


# ---------- Google Drive backup (hidden app-data folder of the user's Drive) ----------
def drive_token(u):
    if u.get("access") and u.get("exp", 0) > time.time(): return u["access"]
    c = gcfg()
    if not (c and u.get("refresh")): raise PermissionError
    t = post_form("https://oauth2.googleapis.com/token", {"client_id": c[0], "client_secret": c[1], "refresh_token": u["refresh"], "grant_type": "refresh_token"})
    update_user(u["id"], access=t["access_token"], exp=time.time() + t.get("expires_in", 3600) - 60)
    return t["access_token"]


def drive_find(tok):
    q = urllib.parse.urlencode({"spaces": "appDataFolder", "q": f"name='{BACKUP_NAME}'", "fields": "files(id,size)"})
    return get_json("https://www.googleapis.com/drive/v3/files?" + q, tok)["files"]


def drive_call(fn):
    def wrapper():
        try: return fn(get_user(g.uid))
        except PermissionError: return err("Connect Google Drive first.", 403)
        except (urllib.error.URLError, OSError): return err("Google Drive request failed. Check your internet connection and try again.", 502)
    wrapper.__name__ = fn.__name__
    return wrapper


def do_backup(u):
    tok, root = drive_token(u), user_root(u["id"])
    auth = {"Authorization": "Bearer " + tok}
    with tempfile.TemporaryFile() as tmp:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for p in root.rglob("*"):
                if p.is_file(): z.write(p, p.relative_to(root).as_posix())
        size = tmp.tell(); tmp.seek(0)
        ex = drive_find(tok)
        if ex: url, meta, method = f"https://www.googleapis.com/upload/drive/v3/files/{ex[0]['id']}?uploadType=resumable", {}, "PATCH"
        else: url, meta, method = "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable", {"name": BACKUP_NAME, "parents": ["appDataFolder"]}, "POST"
        _, h = _req(url, json.dumps(meta).encode(), {**auth, "Content-Type": "application/json"}, method)
        _req(h["Location"], tmp, {"Content-Length": str(size), "Content-Type": "application/zip"}, "PUT", timeout=600)
    update_user(u["id"], backup_at=int(time.time()))
    return size


@bp.post("/api/drive/backup")
@drive_call
def backup(u):
    return jsonify(ok=True, size=do_backup(u))


@bp.post("/api/drive/auto")
def auto_toggle():
    on = bool((request.get_json(silent=True) or {}).get("on"))
    update_user(g.uid, auto=on)
    return jsonify(auto=on)


timers = {}


def schedule_backup(uid):
    """Back up to Drive 5 minutes after the user's last change (only if Drive is connected and auto-backup is on)."""
    u = get_user(uid)
    if not u or not u.get("refresh") or u.get("auto", True) is False: return
    if uid in timers: timers[uid].cancel()
    def run():
        timers.pop(uid, None)
        try: do_backup(get_user(uid))
        except Exception as e: print("[CourseVault] Auto-backup failed:", e, flush=True)
    timers[uid] = threading.Timer(300, run); timers[uid].daemon = True; timers[uid].start()


@bp.post("/api/drive/restore")
@drive_call
def restore(u):
    tok, root = drive_token(u), user_root(u["id"])
    ex = drive_find(tok)
    if not ex: return err("No backup found in your Google Drive yet.", 404)
    stage = root.with_name(root.name + ".restore")
    shutil.rmtree(stage, ignore_errors=True)
    try:
        with tempfile.TemporaryFile() as tmp:
            req = urllib.request.Request(f"https://www.googleapis.com/drive/v3/files/{ex[0]['id']}?alt=media", headers={"Authorization": "Bearer " + tok})
            with urllib.request.urlopen(req, timeout=600) as r: shutil.copyfileobj(r, tmp)
            tmp.seek(0)
            with zipfile.ZipFile(tmp) as z:
                if any(n.startswith("/") or ".." in Path(n).parts for n in z.namelist()): return err("The backup is corrupt.")
                z.extractall(stage)
        json.loads((stage / "data.json").read_text("utf-8"))
        for n in ("data.json", "uploads"):
            t = root / n
            shutil.rmtree(t) if t.is_dir() else t.unlink(missing_ok=True)
            if (stage / n).exists(): shutil.move(str(stage / n), str(t))
        (root / "uploads").mkdir(exist_ok=True)
    except (zipfile.BadZipFile, ValueError, FileNotFoundError):
        return err("The backup is corrupt.")
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return jsonify(ok=True)
