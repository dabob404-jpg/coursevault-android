#!/usr/bin/env python3
"""CourseVault - self-hosted academic organizer (Flask + local JSON + local files)."""
import json, mimetypes, os, re, shutil, threading, uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, abort, g, jsonify, redirect, render_template, request, send_file, send_from_directory, session
from werkzeug.utils import secure_filename

from auth import DATA_DIR, bp as auth_bp, get_user, schedule_backup, secret, user_root

BASE = Path(__file__).resolve().parent
DEFAULT_FOLDERS = ["Notes", "Timetables", "Assignments", "Past Papers", "Labs & Practicals"]
IMG_EXT = {"png", "jpg", "jpeg", "webp", "gif"}
# Only these open in the browser; everything else (HTML, SVG, ...) is forced to download.
INLINE = {"image/png", "image/jpeg", "image/webp", "image/gif", "application/pdf"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = int(os.environ.get("COURSEVAULT_MAX_MB", "1024")) * 1024 * 1024
app.secret_key = secret()
app.config.update(SESSION_COOKIE_SAMESITE="Lax", PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30)
app.register_blueprint(auth_bp)
lock = threading.RLock()
PUBLIC = ("/login", "/reset", "/verify", "/sw.js", "/static/", "/api/auth/", "/auth/google")


@app.before_request
def require_login():
    if session.get("uid") and get_user(session["uid"]):
        g.uid = session["uid"]
        return None
    session.pop("uid", None)
    if request.path.startswith(PUBLIC):
        return None
    return err("Please sign in.", 401) if request.path.startswith("/api/") else redirect("/login")


def datafile(): return user_root(g.uid) / "data.json"
def uploads(): return user_root(g.uid) / "uploads"


def _load():
    f = datafile()
    try:
        return json.loads(f.read_text("utf-8"))
    except FileNotFoundError:
        return {"version": 1, "modules": []}
    except ValueError:  # corrupt file: keep it for recovery, start fresh
        f.rename(f.with_suffix(".json.corrupt"))
        return {"version": 1, "modules": []}


@contextmanager
def store(write=False):
    """Locked read (or read-modify-write, saved atomically) of data.json."""
    with lock:
        d = _load()
        yield d
        if write:
            tmp = datafile().with_suffix(".tmp")
            tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False), "utf-8")
            os.replace(tmp, datafile())
            schedule_backup(g.uid)


def now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")
def err(msg, code=400): return jsonify(error=msg), code
def find(d, mid): return next((m for m in d["modules"] if m["id"] == mid), None)
def ext(n): return n.rsplit(".", 1)[-1].lower() if "." in n else ""


def slug(name, taken):
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "folder"
    s, i = base, 2
    while s in taken:
        s, i = f"{base}-{i}", i + 1
    return s


def pub(m):
    o = dict(m)
    o["cover_url"] = f"/media/{m['id']}/cover?v={m.get('cover_v', 0)}" if m.get("cover") else None
    o["files"] = [dict(f, url=f"/api/modules/{m['id']}/files/{f['id']}") for f in m["files"]]
    return o


def save_cover(m, fs):
    e = ext(fs.filename or "")
    if e not in IMG_EXT:
        return False
    d = uploads() / m["id"]
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("cover.*"):
        old.unlink()
    fs.save(d / f"cover.{e}")
    m["cover"], m["cover_v"] = f"cover.{e}", m.get("cover_v", 0) + 1
    return True


@app.after_request
def no_cache_api(r):
    if request.path.startswith("/api/"):
        r.headers["Cache-Control"] = "no-store"
    return r


@app.errorhandler(413)
def too_big(_): return err("That upload is too large.", 413)


@app.errorhandler(404)
def not_found(_):
    if request.path.startswith("/api/"):
        return err("Not found.", 404)
    return '<body style="font:16px sans-serif;background:#0F172A;color:#F8FAFC;padding:2rem"><h1>Not found</h1><a style="color:#38BDF8" href="/">Back to CourseVault</a>', 404


# ---------- pages ----------
@app.get("/")
def index(): return render_template("index.html")


@app.get("/module/<mid>")
def module_page(mid):
    with store() as d:
        if not find(d, mid):
            abort(404)
    return render_template("module.html", mid=mid)


@app.get("/sw.js")
def service_worker():
    r = send_from_directory(app.static_folder, "js/sw.js")
    r.headers["Service-Worker-Allowed"] = "/"
    return r


# ---------- modules ----------
@app.get("/api/rev")
def revision():
    try: return jsonify(rev=str(datafile().stat().st_mtime_ns))
    except FileNotFoundError: return jsonify(rev="0")


@app.get("/api/modules")
def list_modules():
    with store() as d:
        return jsonify([pub(m) for m in d["modules"]])


@app.post("/api/modules")
def create_module():
    name = request.form.get("name", "").strip()[:80]
    code = request.form.get("code", "").strip().upper()[:20]
    if not name:
        return err("Module name is required.")
    m = {"id": uuid.uuid4().hex[:10], "name": name, "code": code, "cover": None,
         "cover_v": 0, "created": now(), "folders": [], "files": []}
    taken = set()
    for n in DEFAULT_FOLDERS:
        s = slug(n, taken)
        taken.add(s)
        m["folders"].append({"name": n, "slug": s})
    cv = request.files.get("cover")
    if cv and cv.filename and not save_cover(m, cv):
        shutil.rmtree(uploads() / m["id"], ignore_errors=True)
        return err("Cover must be a PNG, JPG, WEBP or GIF image.")
    (uploads() / m["id"]).mkdir(parents=True, exist_ok=True)
    with store(True) as d:
        d["modules"].append(m)
    return jsonify(pub(m)), 201


@app.get("/api/modules/<mid>")
def get_module(mid):
    with store() as d:
        m = find(d, mid)
        return jsonify(pub(m)) if m else err("Module not found.", 404)


@app.patch("/api/modules/<mid>")
def update_module(mid):
    j = request.get_json(silent=True) or {}
    with store(True) as d:
        m = find(d, mid)
        if not m:
            return err("Module not found.", 404)
        if str(j.get("name", "")).strip():
            m["name"] = str(j["name"]).strip()[:80]
        if "code" in j:
            m["code"] = str(j["code"]).strip().upper()[:20]
        return jsonify(pub(m))


@app.post("/api/modules/<mid>/cover")
def set_cover(mid):
    cv = request.files.get("cover")
    with store(True) as d:
        m = find(d, mid)
        if not m:
            return err("Module not found.", 404)
        if not cv or not save_cover(m, cv):
            return err("Choose a PNG, JPG, WEBP or GIF image.")
        return jsonify(pub(m))


@app.delete("/api/modules/<mid>")
def delete_module(mid):
    with store(True) as d:
        m = find(d, mid)
        if not m:
            return err("Module not found.", 404)
        d["modules"].remove(m)
    shutil.rmtree(uploads() / mid, ignore_errors=True)
    return jsonify(ok=True)


@app.get("/media/<mid>/cover")
def cover(mid):
    with store() as d:
        m = find(d, mid)
    if not m or not m.get("cover"):
        abort(404)
    return send_from_directory(uploads() / mid, m["cover"], max_age=31536000)


# ---------- folders ----------
@app.post("/api/modules/<mid>/folders")
def add_folder(mid):
    name = str((request.get_json(silent=True) or {}).get("name") or "").strip()[:40]
    if not name:
        return err("Folder name is required.")
    with store(True) as d:
        m = find(d, mid)
        if not m:
            return err("Module not found.", 404)
        if name.lower() in {f["name"].lower() for f in m["folders"]}:
            return err("That folder already exists.")
        f = {"name": name, "slug": slug(name, {x["slug"] for x in m["folders"]})}
        m["folders"].append(f)
        return jsonify(f), 201


# ---------- files ----------
@app.post("/api/modules/<mid>/folders/<fslug>/files")
def upload(mid, fslug):
    with store() as d:
        m = find(d, mid)
        if not m:
            return err("Module not found.", 404)
        if fslug not in {f["slug"] for f in m["folders"]}:
            return err("Folder not found.", 404)
    dest = uploads() / mid / fslug
    dest.mkdir(parents=True, exist_ok=True)
    added = []
    for fs in request.files.getlist("files"):
        orig = os.path.basename((fs.filename or "").replace("\\", "/")).strip()
        if not orig:
            continue
        stored = secure_filename(orig) or ("file." + ext(orig) if ext(orig) else "file")
        stem, e = os.path.splitext(stored)
        n = 0
        while True:  # reserve a unique filename atomically
            cand = stored if n == 0 else f"{stem}_{n}{e}"
            try:
                os.close(os.open(dest / cand, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except FileExistsError:
                n += 1
        fs.save(dest / cand)
        added.append({"id": uuid.uuid4().hex[:12], "folder": fslug, "name": orig[:150],
                      "stored": cand, "size": (dest / cand).stat().st_size,
                      "mime": mimetypes.guess_type(cand)[0] or "application/octet-stream",
                      "uploaded": now()})
    if not added:
        return err("No files received.")
    with store(True) as d:
        m = find(d, mid)
        if not m:  # module deleted mid-upload
            shutil.rmtree(dest, ignore_errors=True)
            return err("Module not found.", 404)
        m["files"].extend(added)
    return jsonify(added), 201


def _file(d, mid, fid):
    m = find(d, mid)
    return m, (next((x for x in m["files"] if x["id"] == fid), None) if m else None)


@app.get("/api/modules/<mid>/files/<fid>")
def serve_file(mid, fid):
    with store() as d:
        _, f = _file(d, mid, fid)
    if not f:
        abort(404)
    p = uploads() / mid / f["folder"] / f["stored"]
    if not p.is_file():
        abort(404)
    inline = f["mime"] in INLINE and not request.args.get("download")
    return send_file(p, mimetype=f["mime"], as_attachment=not inline, download_name=f["name"])


@app.patch("/api/modules/<mid>/files/<fid>")
def rename_file(mid, fid):
    raw = str((request.get_json(silent=True) or {}).get("name") or "")
    name = os.path.basename(raw.replace("\\", "/")).strip()[:150]
    if not name:
        return err("File name is required.")
    with store(True) as d:
        _, f = _file(d, mid, fid)
        if not f:
            return err("File not found.", 404)
        if "." not in name and ext(f["name"]):
            name += "." + ext(f["name"])
        f["name"] = name
        return jsonify(f)


@app.delete("/api/modules/<mid>/files/<fid>")
def delete_file(mid, fid):
    with store(True) as d:
        m, f = _file(d, mid, fid)
        if not f:
            return err("File not found.", 404)
        m["files"].remove(f)
    (uploads() / mid / f["folder"] / f["stored"]).unlink(missing_ok=True)
    return jsonify(ok=True)


if __name__ == "__main__":
    host = os.environ.get("COURSEVAULT_HOST", "0.0.0.0")
    port = int(os.environ.get("COURSEVAULT_PORT", "5000"))
    print(f"CourseVault running on http://{host}:{port}")
    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=8, channel_timeout=600,
              max_request_body_size=app.config["MAX_CONTENT_LENGTH"])
    except ImportError:
        app.run(host=host, port=port, threaded=True)
