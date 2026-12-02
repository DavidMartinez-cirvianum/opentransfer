import os
import re
import sys
import time
import secrets
import base64
import sqlite3
import hmac
import hashlib
import csv
import io
import shutil
import subprocess
import zipfile
import tempfile
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
from getpass import getpass

import pyotp
import qrcode
from qrcode.image.svg import SvgPathImage
from flask import Response, Flask, abort, flash, g, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
from cryptography.fernet import Fernet, InvalidToken

DATA = Path(os.environ.get("OT_DATA", "/data"))
FILES = Path(os.environ.get("OT_FILES", "/files"))
DB = DATA / "opentransfer.db"
MAX_BYTES = int(os.environ.get("OT_MAX_UPLOAD_MB", "1024")) * 1024**2
SESSION_HOURS = max(1,min(168,int(os.environ.get("OT_SESSION_HOURS","8"))))
TRASH_DAYS = max(1,min(3650,int(os.environ.get("OT_TRASH_DAYS","30"))))
APP_VERSION = Path(__file__).with_name("VERSION").read_text().strip()
app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ["OT_SECRET"],
    MAX_CONTENT_LENGTH=MAX_BYTES + 1024**2,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("OT_SECURE_COOKIE", "0") == "1",
    PERMANENT_SESSION_LIFETIME=SESSION_HOURS*3600,
)
trusted=[x.strip() for x in os.environ.get("OT_TRUSTED_HOSTS","").split(",") if x.strip()]
if trusted:
    app.config["TRUSTED_HOSTS"]=trusted
if os.environ.get("OT_TRUST_PROXY","0")=="1":
    app.wsgi_app=ProxyFix(app.wsgi_app,x_for=1,x_proto=1,x_host=1,x_port=1)
if len(app.secret_key) < 32:
    raise RuntimeError("OT_SECRET must contain at least 32 characters")
# A separate root-owned MFA key is preferable; the OT_SECRET fallback keeps Docker usable.
mfa_key=os.environ.get("OT_MFA_KEY") or app.secret_key
if len(mfa_key)<32:
    raise RuntimeError("OT_MFA_KEY must contain at least 32 characters")
MFA_CIPHER=Fernet(base64.urlsafe_b64encode(hashlib.sha256(("opentransfer-mfa-v1:"+mfa_key).encode()).digest()))

def protect_totp(secret):
    return "fernet:"+MFA_CIPHER.encrypt(secret.encode("ascii")).decode("ascii")

def reveal_totp(secret):
    if not secret:
        return None
    if secret.startswith("fernet:"):
        try:
            return MFA_CIPHER.decrypt(secret[7:].encode("ascii")).decode("ascii")
        except (InvalidToken,ValueError,UnicodeDecodeError):
            return None
    # Backward compatibility: existing records are migrated to encryption during maintenance.
    return secret

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('admin','user')), enabled INTEGER NOT NULL DEFAULT 1,
 quota INTEGER NOT NULL DEFAULT 10737418240, version INTEGER NOT NULL DEFAULT 0,
 totp TEXT, last_totp INTEGER NOT NULL DEFAULT -1
);
CREATE TABLE IF NOT EXISTS groups (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS members (
 user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
 group_id INTEGER REFERENCES groups(id) ON DELETE CASCADE, PRIMARY KEY(user_id,group_id)
);
CREATE TABLE IF NOT EXISTS files (
 id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id), name TEXT NOT NULL,
 folder TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL, created INTEGER NOT NULL,
 sha256 TEXT
);
CREATE TABLE IF NOT EXISTS grants (
 file_id TEXT REFERENCES files(id) ON DELETE CASCADE,
 group_id INTEGER REFERENCES groups(id) ON DELETE CASCADE, PRIMARY KEY(file_id,group_id)
);
CREATE TABLE IF NOT EXISTS links (
 token TEXT PRIMARY KEY, file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
 password TEXT, expires INTEGER NOT NULL, max_downloads INTEGER NOT NULL DEFAULT 0,
 downloads INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS audit (
 id INTEGER PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL,
 detail TEXT NOT NULL, at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expires INTEGER NOT NULL, version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS session_details (
 token_hash TEXT PRIMARY KEY REFERENCES sessions(token_hash) ON DELETE CASCADE,
 created INTEGER NOT NULL, ip TEXT NOT NULL, agent TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS security_notices (
 id INTEGER PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 event TEXT NOT NULL, detail TEXT NOT NULL, created INTEGER NOT NULL,
 seen INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS notices_user_idx ON security_notices(user_id,seen,id);
CREATE TABLE IF NOT EXISTS favorites (
 user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
 file_id TEXT REFERENCES files(id) ON DELETE CASCADE, PRIMARY KEY(user_id,file_id)
);
CREATE TABLE IF NOT EXISTS trash (
 file_id TEXT PRIMARY KEY REFERENCES files(id) ON DELETE CASCADE, deleted INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS files_owner_idx ON files(owner);
CREATE INDEX IF NOT EXISTS links_file_idx ON links(file_id);
CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions(user_id);
CREATE TABLE IF NOT EXISTS folders (
 owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 path TEXT NOT NULL, PRIMARY KEY(owner,path)
);
CREATE TABLE IF NOT EXISTS direct_grants (
 file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 PRIMARY KEY(file_id,user_id)
);
CREATE TABLE IF NOT EXISTS requests (
 token TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id),
 title TEXT NOT NULL, folder TEXT NOT NULL, expires INTEGER NOT NULL,
 max_bytes INTEGER NOT NULL, received INTEGER NOT NULL DEFAULT 0,
 password TEXT
);
CREATE INDEX IF NOT EXISTS direct_grants_user_idx ON direct_grants(user_id);
CREATE TABLE IF NOT EXISTS upload_sessions (
 id TEXT PRIMARY KEY NOT NULL,
 owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 filename TEXT NOT NULL, folder TEXT NOT NULL,
 expected INTEGER NOT NULL, offset INTEGER NOT NULL DEFAULT 0,
 expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS upload_sessions_owner ON upload_sessions(owner);
CREATE TABLE IF NOT EXISTS mfa_enrollments (
 user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
 secret TEXT NOT NULL, expires INTEGER NOT NULL, session_hash TEXT
);
CREATE TABLE IF NOT EXISTS recovery_codes (
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 code_hash TEXT NOT NULL, created INTEGER NOT NULL,
 PRIMARY KEY(user_id,code_hash)
);
CREATE TABLE IF NOT EXISTS file_acl (
 file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 role TEXT NOT NULL CHECK(role IN ('viewer','editor','manager')),
 PRIMARY KEY(file_id,user_id)
);
CREATE TABLE IF NOT EXISTS group_file_acl (
 file_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
 group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
 role TEXT NOT NULL CHECK(role IN ('viewer','editor','manager')),
 PRIMARY KEY(file_id,group_id)
);
CREATE TABLE IF NOT EXISTS folder_acl (
 owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 path TEXT NOT NULL,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 role TEXT NOT NULL CHECK(role IN ('viewer','editor','manager')),
 PRIMARY KEY(owner,path,user_id)
);
CREATE TABLE IF NOT EXISTS group_folder_acl (
 owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 path TEXT NOT NULL,
 group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
 role TEXT NOT NULL CHECK(role IN ('viewer','editor','manager')),
 PRIMARY KEY(owner,path,group_id)
);
CREATE INDEX IF NOT EXISTS folder_acl_users ON folder_acl(user_id);
CREATE INDEX IF NOT EXISTS folder_acl_groups ON group_folder_acl(group_id);
CREATE TABLE IF NOT EXISTS site_settings (key TEXT PRIMARY KEY NOT NULL,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attempts (
 scope TEXT NOT NULL, bucket INTEGER NOT NULL, count INTEGER NOT NULL,
 PRIMARY KEY(scope,bucket)
);
"""

def connect():
    db = sqlite3.connect(DB, timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=30000")
    return db

def init_db():
    DATA.mkdir(parents=True, exist_ok=True)
    FILES.mkdir(parents=True, exist_ok=True)
    (FILES/".staging").mkdir(mode=0o700,parents=True,exist_ok=True)
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        try:
            if "sha256" not in {r[1] for r in db.execute("PRAGMA table_info(files)")}:
                db.execute("ALTER TABLE files ADD COLUMN sha256 TEXT")
            if "session_hash" not in {r[1] for r in db.execute("PRAGMA table_info(mfa_enrollments)")}:
                db.execute("ALTER TABLE mfa_enrollments ADD COLUMN session_hash TEXT")
                db.execute("DELETE FROM mfa_enrollments WHERE session_hash IS NULL")
            db.commit()
        except BaseException:
            db.rollback()
            raise

def db():
    if "db" not in g:
        g.db = connect()
    return g.db

@app.teardown_appcontext
def close_db(_err):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()

@contextmanager
def tx():
    conn = db()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise

def audit(action, detail="", actor=None):
    db().execute("INSERT INTO audit(actor,action,detail,at) VALUES(?,?,?,?)",
                 (actor or (g.user["username"] if g.get("user") else "anonymous"),
                  action, detail, int(time.time())))

def notify(conn, uid, event, detail=""):
    conn.execute("INSERT INTO security_notices(user_id,event,detail,created) VALUES(?,?,?,?)",
                 (uid,event,detail[:512],int(time.time())))
    conn.execute("""DELETE FROM security_notices WHERE user_id=? AND id NOT IN
                 (SELECT id FROM security_notices WHERE user_id=? ORDER BY id DESC LIMIT 200)""",(uid,uid))

def rate(scope, limit, identity=None):
    bucket = int(time.time()) // 300
    key = scope + ":" + (identity if identity is not None else (request.remote_addr or "unknown"))
    with tx() as conn:
        conn.execute("DELETE FROM attempts WHERE bucket < ?", (bucket-2,))
        conn.execute("INSERT INTO attempts VALUES(?,?,1) ON CONFLICT(scope,bucket) DO UPDATE SET count=count+1", (key,bucket))
        n = conn.execute("SELECT count FROM attempts WHERE scope=? AND bucket=?", (key,bucket)).fetchone()[0]
    if n > limit:
        abort(429, "Demasiados intentos. Prueba en unos minutos.")

def csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]

@app.context_processor
def common():
    unread=0
    if g.get("user"):
        unread=db().execute("SELECT COUNT(*) FROM security_notices WHERE user_id=? AND seen=0",(g.user["id"],)).fetchone()[0]
    return {"csrf": csrf, "user": g.get("user"), "fmt": fmt, "sizefmt": sizefmt, "version": APP_VERSION,"policies":policies(),"unread_notices":unread}

@app.before_request
def guard():
    g.user = None
    g.request_id = secrets.token_hex(8)
    if request.endpoint in ("health", "ready", "static"):
        return
    if session.get("sid"):
        row = db().execute("""SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id
            WHERE s.token_hash=? AND s.expires>? AND u.enabled=1 AND s.version=u.version""",
            (digest(session["sid"]),int(time.time()))).fetchone()
        if row:
            g.user = row
        else:
            session.clear()
    elif session.get("uid"):
        session.clear()
    if request.endpoint == "upload" and not g.user:
        abort(401)
    if request.endpoint=="upload_chunk" and request.content_length and request.content_length>2*1024**2+1024**2:
        abort(413)
    if request.method == "POST":
        expected = session.get("csrf", "")
        actual = request.form.get("csrf", "")
        if not expected or not hmac.compare_digest(expected.encode(), actual.encode()):
            abort(400, "Solicitud no válida (CSRF). Recarga la página.")
    if g.user and not g.user["totp"] and policy("require_mfa") and request.endpoint not in ("account","logout","mfa_qr"):
        if request.method in ("GET","HEAD"):
            return redirect(url_for("account"))
        abort(403,"Activa MFA para utilizar esta instancia.")

@app.after_request
def headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Request-ID"] = g.get("request_id","")
    response.headers["Cache-Control"] = "no-store"
    if app.config["SESSION_COOKIE_SECURE"]:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response

def fmt(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

def sizefmt(n):
    return f"{n / 1024**2:.2f} MiB" if n >= 1024**2 else f"{n / 1024:.1f} KiB"

# Security policies are persisted in SQLite and applied to every request.
POLICY_BOOL = {
    "require_mfa": ("Exigir MFA a todos los usuarios",False),
    "require_admin_mfa": ("Exigir MFA para administración",False),
    "allow_uploads": ("Permitir subir archivos internos",True),
    "allow_direct_sharing": ("Compartir directamente con usuarios",True),
    "allow_group_sharing": ("Compartir con grupos",True),
    "allow_public_links": ("Habilitar enlaces públicos",True),
    "require_link_password": ("Exigir contraseña en enlaces públicos",False),
    "allow_file_requests": ("Permitir solicitudes externas",True),
    "require_request_password": ("Exigir contraseña en solicitudes externas",False),
    "admin_file_access": ("Permitir a administradores leer archivos ajenos",True)
}
POLICY_INT = {
    "max_link_days": ("Duración máxima de enlaces (días)",1,365,30),
    "max_request_days": ("Duración máxima de solicitudes (días)",1,90,30),
    "max_upload_mb": ("Subida máxima por petición (MiB)",1,max(1,MAX_BYTES//(1024**2)),min(1024,max(1,MAX_BYTES//(1024**2)))),
    "default_quota_mib": ("Cuota inicial de nuevos usuarios (MiB)",1,1048576,10240)
}
POLICY_DEFAULTS={key:default for key,(_,default) in POLICY_BOOL.items()}
POLICY_DEFAULTS.update({key:v[3] for key,v in POLICY_INT.items()})
POLICY_DEFAULTS["workspace_name"]="OpenTransfer"

def policies():
    if "_policies" not in g:
        out=POLICY_DEFAULTS.copy()
        for row in db().execute("SELECT key,value FROM site_settings"):
            key,val=row["key"],row["value"]
            if key in POLICY_BOOL: out[key]=(val=="1")
            elif key in POLICY_INT:
                try:
                    num=int(val)
                    if POLICY_INT[key][1]<=num<=POLICY_INT[key][2]:out[key]=num
                except ValueError: pass
            elif key=="workspace_name":out[key]=val
        g._policies=out
    return g._policies

def policy(key):
    return policies()[key]

def gate(key):
    if not policy(key):
        abort(403,"Operación deshabilitada por la política del servidor.")

def auth(admin=False):
    if not g.user:
        abort(401)
    if admin and g.user["role"] != "admin":
        abort(403)
    if admin and policy("require_admin_mfa") and not g.user["totp"]:
        abort(403,"Activa MFA en tu cuenta antes de administrar.")

def username_valid(name):
    return bool(re.fullmatch(r"[a-zA-Z0-9_.-]{3,48}", name))

def password_valid(password):
    return 12 <= len(password) <= 256

def integer(value, low, high):
    try:
        n = int(value)
    except (ValueError, TypeError):
        abort(400, "Número inválido")
    if not low <= n <= high:
        abort(400, "Número fuera de rango")
    return n

def name_valid(name, maxlen=200):
    name = name.strip()
    if not name or len(name) > maxlen or name in (".","..") or any(c in "/\\" or ord(c)<32 or ord(c)==127 for c in name):
        abort(400, "Nombre inválido")
    return name

def folder_valid(folder):
    folder = folder.strip().strip("/")
    if not folder:
        return ""
    if len(folder)>300:
        abort(400)
    return "/".join(name_valid(part, 80) for part in folder.split("/"))

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def recovery_hash(uid, code):
    normalized=re.sub(r"[^a-fA-F0-9]","",code).lower()
    return hmac.new(app.secret_key.encode(),f"{uid}:{normalized}".encode(),hashlib.sha256).hexdigest()

def new_recovery_codes(conn, uid):
    codes=[]
    conn.execute("DELETE FROM recovery_codes WHERE user_id=?",(uid,))
    for _ in range(8):
        raw=secrets.token_hex(10)
        code="-".join(raw[i:i+5] for i in range(0,20,5))
        codes.append(code)
        conn.execute("INSERT INTO recovery_codes VALUES(?,?,?)",(uid,recovery_hash(uid,code),int(time.time())))
    return codes

def revoke_current():
    if session.get("sid"):
        db().execute("DELETE FROM sessions WHERE token_hash=?",(digest(session["sid"]),))

def login_user(row):
    revoke_current()
    session.clear()
    session.permanent = True
    sid = secrets.token_urlsafe(32)
    session["sid"] = sid
    with tx() as conn:
        conn.execute("DELETE FROM sessions WHERE expires<=?",(int(time.time()),))
        conn.execute("INSERT INTO sessions VALUES(?,?,?,?)",(digest(sid),row["id"],int(time.time())+SESSION_HOURS*3600,row["version"]))
        conn.execute("INSERT INTO session_details VALUES(?,?,?,?)",(digest(sid),int(time.time()),(request.remote_addr or "unknown")[:80],request.user_agent.string[:250]))
        notify(conn,row["id"],"login",(request.remote_addr or "unknown")[:80])
        audit("login", request.remote_addr or "unknown", actor=row["username"])
    csrf()
    return redirect(url_for("home"))

def totp_step(secret, code):
    if not re.fullmatch(r"[0-9]{6}", code):
        return None
    actual=reveal_totp(secret)
    if actual is None:
        return None
    now = int(time.time()) // 30
    totp = pyotp.TOTP(actual)
    for step in (now, now-1, now+1):
        if hmac.compare_digest(totp.at(step*30), code):
            return step
    return None

@app.get("/healthz")
def health():
    return {"status":"ok","version":APP_VERSION}

@app.get("/robots.txt")
def robots():
    return Response("User-agent: *\nDisallow: /\n",mimetype="text/plain")

@app.get("/.well-known/security.txt")
def security_txt():
    return Response("Contact: https://github.com/DavidMartinez-cirvianum/opentransfer/security/advisories/new\nPolicy: https://github.com/DavidMartinez-cirvianum/opentransfer/blob/main/SECURITY.md\n",mimetype="text/plain")

@app.get("/readyz")
def ready():
    db().execute("SELECT id FROM users LIMIT 1").fetchone()
    if not os.access(FILES, os.W_OK) or not os.access(DATA, os.W_OK):
        return {"status":"not ready"}, 503
    return {"status":"ready"}

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "GET":
        return render_template("page.html", page="login")
    rate("login", 15)
    name = request.form.get("username","").strip().lower()
    rate("login_user",8,digest(name+":"+(request.remote_addr or "unknown"))[:24])
    password = request.form.get("password","")
    row = db().execute("SELECT * FROM users WHERE username=? AND enabled=1", (name,)).fetchone()
    if not row or len(password)>256 or not check_password_hash(row["password"],password):
        audit("login_failed",request.remote_addr or "unknown",actor=name[:48] or "anonymous")
        flash("Credenciales incorrectas.")
        return redirect(url_for("login"))
    if row["totp"]:
        revoke_current()
        session.clear()
        session["pending"] = [row["id"], row["version"], int(time.time())+300]
        csrf()
        return redirect(url_for("mfa_login"))
    return login_user(row)

@app.route("/mfa-login", methods=["GET","POST"])
def mfa_login():
    pending = session.get("pending")
    if not pending or pending[2] < time.time():
        session.clear()
        return redirect(url_for("login"))
    if request.method == "GET":
        return render_template("page.html", page="mfa_login")
    rate("mfa", 12)
    with tx() as conn:
        row = conn.execute("SELECT * FROM users WHERE id=? AND version=? AND enabled=1", pending[:2]).fetchone()
        if not row or not row["totp"]:
            abort(403)
        code=request.form.get("code","").strip()
        step = totp_step(row["totp"], code)
        if step is not None and step > row["last_totp"]:
            conn.execute("UPDATE users SET last_totp=? WHERE id=?", (step,row["id"]))
        else:
            code_hash=recovery_hash(row["id"],code)
            recovery=conn.execute("SELECT 1 FROM recovery_codes WHERE user_id=? AND code_hash=?",(row["id"],code_hash)).fetchone()
            if not recovery:
                audit("mfa_failed",request.remote_addr or "unknown",actor=row["username"])
                flash("Código inválido o ya utilizado.")
                return redirect(url_for("mfa_login"))
            conn.execute("DELETE FROM recovery_codes WHERE user_id=? AND code_hash=?",(row["id"],code_hash))
            conn.execute("INSERT INTO audit(actor,action,detail,at) VALUES(?,?,?,?)",(row["username"],"mfa_recovery_used","",int(time.time())))
            notify(conn,row["id"],"mfa_recovery_used")
    return login_user(row)

@app.post("/logout")
def logout():
    if g.user:
        audit("logout")
    revoke_current()
    session.clear()
    return redirect(url_for("login"))

@app.get("/")
def home():
    if not g.user:
        return redirect(url_for("login"))
    uid = g.user["id"]
    rows = db().execute("""
       SELECT DISTINCT f.*,u.username AS owner_name FROM files f JOIN users u ON u.id=f.owner
       WHERE NOT EXISTS (SELECT 1 FROM trash t WHERE t.file_id=f.id)
       AND (
         f.owner=? OR (?=1 AND ?='admin')
         OR (?=1 AND (
              EXISTS (SELECT 1 FROM direct_grants d WHERE d.file_id=f.id AND d.user_id=?)
           OR EXISTS (SELECT 1 FROM file_acl a WHERE a.file_id=f.id AND a.user_id=?)
           OR EXISTS (SELECT 1 FROM folder_acl a WHERE a.owner=f.owner AND a.user_id=?
                 AND (f.folder=a.path OR substr(f.folder,1,length(a.path)+1)=a.path||'/'))
         ))
         OR (?=1 AND (
              EXISTS (SELECT 1 FROM grants a JOIN members m ON m.group_id=a.group_id
                      WHERE a.file_id=f.id AND m.user_id=?)
           OR EXISTS (SELECT 1 FROM group_file_acl a JOIN members m ON m.group_id=a.group_id
                      WHERE a.file_id=f.id AND m.user_id=?)
           OR EXISTS (SELECT 1 FROM group_folder_acl a JOIN members m ON m.group_id=a.group_id
                      WHERE a.owner=f.owner AND m.user_id=?
                      AND (f.folder=a.path OR substr(f.folder,1,length(a.path)+1)=a.path||'/'))
         ))
       ) ORDER BY f.created DESC
    """,(uid,int(policy("admin_file_access")),g.user["role"],
         int(policy("allow_direct_sharing")),uid,uid,uid,
         int(policy("allow_group_sharing")),uid,uid,uid)).fetchall()
    used = db().execute("SELECT COALESCE(SUM(size),0) FROM files WHERE owner=?", (uid,)).fetchone()[0]
    query = request.args.get("q","")[:200].casefold()
    view = request.args.get("view","all")
    folder = request.args.get("folder")
    favorites = {r[0] for r in db().execute("SELECT file_id FROM favorites WHERE user_id=?",(uid,))}
    own_folders={r[0] for r in db().execute("SELECT path FROM folders WHERE owner=?",(uid,))}
    folders = sorted(own_folders | {r["folder"] for r in rows if r["folder"]},key=str.casefold)
    if view == "favorites":
        rows = [r for r in rows if r["id"] in favorites]
    elif view == "mine":
        rows = [r for r in rows if r["owner"] == uid]
    elif view == "shared":
        rows = [r for r in rows if r["owner"] != uid]
    rows = [r for r in rows if (folder is None or r["folder"]==folder) and query in (r["name"]+" "+r["folder"]).casefold()]
    sort = request.args.get("sort","recent")
    if sort=="name":
        rows.sort(key=lambda r:r["name"].casefold())
    elif sort=="size":
        rows.sort(key=lambda r:r["size"],reverse=True)
    total=len(rows)
    p=integer(request.args.get("p","1"),1,1000000)
    visible=rows[(p-1)*50:p*50]
    editable={r["id"] for r in visible if FILE_ROLES[file_role(r)]>=FILE_ROLES["editor"]}
    return render_template("page.html",page="home",files=visible,used=used,query=query,view=view,folder=folder,folders=folders,favorites=favorites,sort=sort,p=p,total=total,editable=editable)


FILE_ROLES = {"none":0,"viewer":1,"editor":2,"manager":3,"owner":4}
OP_LEVEL = {"view":1,"download":1,"edit":2,"share":3,"delete":3}

def file_role(row):
    """Effective role: owner/admin override > strongest explicit file or inherited folder grant.
    Legacy direct/grants are read-only. Policies can disable grants without deleting them."""
    auth()
    uid=g.user["id"]
    if row["owner"]==uid or (g.user["role"]=="admin" and policy("admin_file_access")):
        return "owner"
    roles=[]
    conn=db()
    if policy("allow_direct_sharing"):
        roles += [r[0] for r in conn.execute(
            "SELECT role FROM file_acl WHERE file_id=? AND user_id=?",(row["id"],uid))]
        roles += [r[0] for r in conn.execute(
            """SELECT role FROM folder_acl WHERE owner=? AND user_id=?
               AND (?=path OR substr(?,1,length(path)+1)=path||'/')""",
            (row["owner"],uid,row["folder"],row["folder"]))]
        if conn.execute("SELECT 1 FROM direct_grants WHERE file_id=? AND user_id=?",(row["id"],uid)).fetchone():
            roles.append("viewer")
    if policy("allow_group_sharing"):
        roles += [r[0] for r in conn.execute(
            "SELECT a.role FROM group_file_acl a JOIN members m ON m.group_id=a.group_id WHERE a.file_id=? AND m.user_id=?",
            (row["id"],uid))]
        roles += [r[0] for r in conn.execute(
            """SELECT a.role FROM group_folder_acl a JOIN members m ON m.group_id=a.group_id
               WHERE a.owner=? AND m.user_id=?
               AND (?=a.path OR substr(?,1,length(a.path)+1)=a.path||'/')""",
            (row["owner"],uid,row["folder"],row["folder"]))]
        if conn.execute("SELECT 1 FROM grants a JOIN members m ON a.group_id=m.group_id WHERE a.file_id=? AND m.user_id=?",
                        (row["id"],uid)).fetchone():
            roles.append("viewer")
    return max(roles,key=lambda x:FILE_ROLES[x]) if roles else "none"

def require_file(row,action):
    if FILE_ROLES[file_role(row)] < OP_LEVEL[action]:
        abort(403,"No tienes permisos para esta operación.")

def get_file(fid, manage=False):
    auth()
    row = db().execute("SELECT * FROM files WHERE id=? AND NOT EXISTS (SELECT 1 FROM trash WHERE file_id=files.id)",(fid,)).fetchone()
    if not row:
        abort(404)
    if manage:
        if FILE_ROLES[file_role(row)]<FILE_ROLES["editor"]:
            abort(403)
    else:
        require_file(row,"view")
    return row

def antivirus_scan(path):
    """Fail closed if the administrator requires ClamAV and scanning fails."""
    if os.environ.get("OT_AV_REQUIRED","0") != "1":
        return
    binary=shutil.which("clamdscan")
    if not binary:
        abort(503,"El antivirus es obligatorio pero clamdscan no está instalado.")
    try:
        # --fdpass lets clamd read the private upload via the local Unix socket.
        result=subprocess.run([binary,"--fdpass","--no-summary","--stdout","--",str(path)],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=300,check=False)
    except (OSError,subprocess.TimeoutExpired):
        abort(503,"No es posible comprobar la seguridad del archivo.")
    if result.returncode==1:
        abort(422,"El antivirus ha rechazado un archivo sospechoso.")
    if result.returncode!=0:
        abort(503,"El antivirus no está disponible. Se ha cancelado la subida.")

def stream_sha256(path):
    h=hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda:source.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()

def save_uploads(owner, folder, uploads, request_token=None):
    gate("allow_file_requests" if request_token else "allow_uploads")
    if not uploads or any(not up.filename for up in uploads) or len(uploads)>50:
        abort(400,"Selecciona entre 1 y 50 archivos")
    if shutil.disk_usage(FILES).free < 16*1024**2:
        abort(503,"Espacio de disco insuficiente")
    names = [name_valid(up.filename) for up in uploads]
    staged = []
    total = 0
    committed = False
    try:
        for up,name in zip(uploads,names):
            fid=secrets.token_hex(24)
            path=FILES/fid
            count=0
            with path.open("xb") as out:
                staged.append((fid,name,0,None))
                hasher=hashlib.sha256()
                while True:
                    chunk=up.stream.read(1024*1024)
                    if not chunk:
                        break
                    count+=len(chunk)
                    total+=len(chunk)
                    if total>min(MAX_BYTES,policy("max_upload_mb")*1024**2):
                        abort(413)
                    out.write(chunk)
                    hasher.update(chunk)
                out.flush()
                os.fsync(out.fileno())
            antivirus_scan(path)
            staged[-1]=(fid,name,count,hasher.hexdigest())
        with tx() as conn:
            current=conn.execute("SELECT * FROM users WHERE id=?",(owner,)).fetchone()
            if not current or not current["enabled"]:
                abort(403)
            if request_token:
                req=conn.execute("SELECT * FROM requests WHERE token=? AND owner=?",(request_token,owner)).fetchone()
                if not req or req["expires"]<=time.time():
                    abort(404)
                if req["received"]+total>req["max_bytes"]:
                    abort(413,"Límite de la solicitud superado")
                conn.execute("UPDATE requests SET received=received+? WHERE token=?",(total,request_token))
            elif not g.user or current["version"]!=g.user["version"] or owner!=g.user["id"]:
                abort(403)
            used=conn.execute("SELECT COALESCE(SUM(size),0) FROM files WHERE owner=?",(owner,)).fetchone()[0]
            reserved=conn.execute("SELECT COALESCE(SUM(expected),0) FROM upload_sessions WHERE owner=? AND expires>?",(owner,int(time.time()))).fetchone()[0]
            if used+reserved+total>current["quota"]:
                abort(413,"Cuota de almacenamiento superada")
            if folder:
                conn.execute("INSERT OR IGNORE INTO folders VALUES(?,?)",(owner,folder))
            for fid,name,count,checksum in staged:
                conn.execute("INSERT INTO files(id,owner,name,folder,size,created,sha256) VALUES(?,?,?,?,?,?,?)",
                    (fid,owner,name,folder,count,int(time.time()),checksum))
                audit("request_upload" if request_token else "upload",fid,actor="external" if request_token else None)
        committed=True
    finally:
        if not committed:
            for fid,_,_,_ in staged:
                (FILES/fid).unlink(missing_ok=True)
    return len(staged)

@app.post("/uploads/start")
def upload_start():
    auth()
    gate("allow_uploads")
    rate("upload_start",60)
    name=name_valid(request.form.get("filename",""))
    folder=folder_valid(request.form.get("folder",""))
    size=integer(request.form.get("size"),1,min(MAX_BYTES,policy("max_upload_mb")*1024**2))
    sid=secrets.token_hex(24)
    with tx() as conn:
        user=conn.execute("SELECT enabled,quota,version FROM users WHERE id=?",(g.user["id"],)).fetchone()
        if not user or not user["enabled"] or user["version"]!=g.user["version"]:
            abort(403)
        used=conn.execute("SELECT COALESCE(SUM(size),0) FROM files WHERE owner=?",(g.user["id"],)).fetchone()[0]
        reserved=conn.execute("SELECT COALESCE(SUM(expected),0) FROM upload_sessions WHERE owner=? AND expires>?",(g.user["id"],int(time.time()))).fetchone()[0]
        if used+reserved+size>user["quota"]:
            abort(413,"Cuota superada: cancela subidas pendientes o amplía la cuota.")
        conn.execute("INSERT INTO upload_sessions VALUES(?,?,?,?,?,?,?)",
             (sid,g.user["id"],name,folder,size,0,int(time.time())+86400))
        audit("upload_started",sid)
    return {"id":sid,"offset":0,"size":size,"chunk_bytes":2*1024**2}

def upload_session(sid, require_uploads=True):
    auth()
    if require_uploads:
        gate("allow_uploads")
    if not re.fullmatch(r"[a-f0-9]{48}",sid):
        abort(404)
    row=db().execute("SELECT * FROM upload_sessions WHERE id=? AND owner=? AND expires>?",
                    (sid,g.user["id"],int(time.time()))).fetchone()
    if not row:
        abort(404,"Subida no encontrada o caducada.")
    return row

@app.get("/uploads/<sid>/status")
def upload_status(sid):
    row=upload_session(sid)
    return {"id":sid,"offset":row["offset"],"size":row["expected"],
            "filename":row["filename"],"folder":row["folder"]}

@app.post("/uploads/<sid>/cancel")
def upload_cancel(sid):
    upload_session(sid,False)
    with tx() as conn:
        deleted=conn.execute("DELETE FROM upload_sessions WHERE id=? AND owner=?",(sid,g.user["id"]))
        if not deleted.rowcount:
            abort(404)
        audit("upload_cancelled",sid)
    (FILES/".staging"/sid).unlink(missing_ok=True)
    if request.form.get("return_to")=="transfers":
        flash("Transferencia cancelada y cuota liberada.")
        return redirect(url_for("transfers"))
    return {"cancelled":True}

@app.get("/transfers")
def transfers():
    auth()
    uid=g.user["id"]
    now=int(time.time())
    uploads=db().execute("SELECT * FROM upload_sessions WHERE owner=? AND expires>? ORDER BY expires DESC",(uid,now)).fetchall()
    links=db().execute("""SELECT l.*,f.name,f.id AS fid FROM links l JOIN files f ON f.id=l.file_id
        WHERE f.owner=? AND l.expires>? AND NOT EXISTS (SELECT 1 FROM trash WHERE file_id=f.id)
        ORDER BY l.expires ASC""",(uid,now)).fetchall()
    requests=db().execute("SELECT * FROM requests WHERE owner=? AND expires>? ORDER BY expires ASC",(uid,now)).fetchall()
    return render_template("page.html",page="transfers",uploads=uploads,links=links,requests=requests,
        reserved=sum(r["expected"] for r in uploads),now=now)

@app.post("/transfers/revoke-link")
def revoke_transfer_link():
    auth()
    token=request.form.get("token","")
    with tx() as conn:
        result=conn.execute("DELETE FROM links WHERE token=? AND file_id IN (SELECT id FROM files WHERE owner=?)",(token,g.user["id"]))
        if not result.rowcount:
            abort(404)
        audit("link_revoked")
    flash("Enlace revocado.")
    return redirect(url_for("transfers"))

@app.post("/uploads/<sid>/chunk")
def upload_chunk(sid):
    row=upload_session(sid)
    rate("upload_chunk",1500)
    offset=integer(request.form.get("offset"),0,row["expected"])
    part=request.files.get("chunk")
    if part is None:
        abort(400,"Falta el fragmento.")
    chunk=part.stream.read(2*1024**2+1)
    if not chunk or len(chunk)>2*1024**2:
        abort(413,"Fragmento inválido (máximo 2 MiB).")
    if row["expected"]>min(MAX_BYTES,policy("max_upload_mb")*1024**2):
        abort(413,"El límite de subida ha cambiado.")
    stage=FILES/".staging"/sid
    with tx() as conn:
        fresh=conn.execute("SELECT * FROM upload_sessions WHERE id=? AND owner=? AND expires>?",
                    (sid,g.user["id"],int(time.time()))).fetchone()
        if not fresh:
            abort(404)
        active=conn.execute("SELECT 1 FROM users u JOIN sessions s ON s.user_id=u.id WHERE u.id=? AND u.enabled=1 AND u.version=? AND s.token_hash=? AND s.version=u.version AND s.expires>?",(g.user["id"],g.user["version"],digest(session.get("sid","")),int(time.time()))).fetchone()
        if not active:
            abort(401)
        if fresh["offset"]!=offset:
            return {"error":"offset_conflict","offset":fresh["offset"]},409
        if offset+len(chunk)>fresh["expected"]:
            abort(413)
        if shutil.disk_usage(FILES).free<len(chunk)+16*1024**2:
            abort(503,"Espacio insuficiente")
        if offset==0:
            with stage.open("wb") as target:
                target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
        else:
            if not stage.is_file():
                abort(409,"Se ha perdido el archivo temporal. Cancela y reinicia esta subida.")
            with stage.open("r+b") as target:
                target.truncate(offset)
                target.seek(offset)
                target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
        end=offset+len(chunk)
        if end<fresh["expected"]:
            conn.execute("UPDATE upload_sessions SET offset=?,expires=? WHERE id=?",(end,int(time.time())+86400,sid))
            return {"id":sid,"offset":end,"complete":False}
        antivirus_scan(stage)
        checksum=stream_sha256(stage)
        user=conn.execute("SELECT enabled,quota,version FROM users WHERE id=?",(g.user["id"],)).fetchone()
        used=conn.execute("SELECT COALESCE(SUM(size),0) FROM files WHERE owner=?",(g.user["id"],)).fetchone()[0]
        if not user or not user["enabled"] or user["version"]!=g.user["version"] or used+fresh["expected"]>user["quota"]:
            abort(413,"Cuota o permisos modificados. Subida no completada.")
        os.replace(stage,FILES/sid)
        try:
            if fresh["folder"]:
                conn.execute("INSERT OR IGNORE INTO folders VALUES(?,?)",(g.user["id"],fresh["folder"]))
            conn.execute("INSERT INTO files(id,owner,name,folder,size,created,sha256) VALUES(?,?,?,?,?,?,?)",
                 (sid,g.user["id"],fresh["filename"],fresh["folder"],fresh["expected"],int(time.time()),checksum))
            conn.execute("DELETE FROM upload_sessions WHERE id=?",(sid,))
            audit("upload_completed",sid)
        except BaseException:
            (FILES/sid).unlink(missing_ok=True)
            raise
    return {"id":sid,"offset":end,"complete":True}

@app.post("/upload")
def upload():
    auth()
    uploads = request.files.getlist("file")
    folder=folder_valid(request.form.get("folder",""))
    count=save_uploads(g.user["id"],folder,uploads)
    flash(f"{count} archivo(s) subido(s).")
    return redirect(url_for("home"))

@app.route("/folders/permissions",methods=["GET","POST"])
def folder_permissions():
    auth()
    folder=folder_valid(request.values.get("folder",""))
    if not folder:
        abort(400,"Selecciona una carpeta válida.")
    # Only the folder owner can change inherited ACLs.
    owner=g.user["id"]
    conn=db()
    present=conn.execute("""SELECT 1 FROM folders WHERE owner=? AND path=?
       UNION SELECT 1 FROM files WHERE owner=? AND (folder=? OR substr(folder,1,length(?)+1)=?||'/')
       LIMIT 1""",(owner,folder,owner,folder,folder,folder)).fetchone()
    if not present:
        abort(404,"Carpeta no encontrada o no te pertenece.")
    if request.method=="POST":
        rate("folder_acl",30)
        action=request.form.get("action")
        subject=request.form.get("subject")
        sid=integer(request.form.get("subject_id"),1,2**31-1)
        role=request.form.get("role","viewer")
        if action not in ("grant","revoke") or subject not in ("user","group"):
            abort(400)
        if action=="grant" and role not in ("viewer","editor","manager"):
            abort(400)
        if subject=="user" and sid==owner:
            abort(400)
        if action=="grant":
            gate("allow_direct_sharing" if subject=="user" else "allow_group_sharing")
        table="folder_acl" if subject=="user" else "group_folder_acl"
        idcol="user_id" if subject=="user" else "group_id"
        origin="users" if subject=="user" else "groups"
        with tx() as conn:
            if not conn.execute(f"SELECT 1 FROM {origin} WHERE id=?"+(" AND enabled=1" if subject=="user" else ""),(sid,)).fetchone():
                abort(404)
            if action=="revoke":
                conn.execute(f"DELETE FROM {table} WHERE owner=? AND path=? AND {idcol}=?",(owner,folder,sid))
            else:
                conn.execute(f"INSERT INTO {table}(owner,path,{idcol},role) VALUES(?,?,?,?) ON CONFLICT(owner,path,{idcol}) DO UPDATE SET role=excluded.role",(owner,folder,sid,role))
            audit("folder_acl_"+action,f"{folder}:{subject}:{sid}")
        return redirect(url_for("folder_permissions",folder=folder))
    people=conn.execute("SELECT id,username FROM users WHERE enabled=1 AND id!=? ORDER BY username",(owner,)).fetchall()
    groups=conn.execute("SELECT id,name FROM groups ORDER BY name").fetchall()
    acl=conn.execute("""SELECT a.user_id AS subject_id,'user' AS subject_type,u.username AS name,a.role
        FROM folder_acl a JOIN users u ON a.user_id=u.id WHERE a.owner=? AND a.path=?
        UNION ALL
        SELECT a.group_id,'group',g.name,a.role FROM group_folder_acl a JOIN groups g ON a.group_id=g.id WHERE a.owner=? AND a.path=?
        ORDER BY subject_type,name""",(owner,folder,owner,folder)).fetchall()
    return render_template("page.html",page="folder_perms",folder=folder,people=people,groups=groups,folder_roles=acl)

@app.post("/folders")
def folder_create():
    auth()
    folder=folder_valid(request.form.get("folder",""))
    if not folder:
        abort(400,"Escribe un nombre de carpeta")
    with tx() as conn:
        conn.execute("INSERT OR IGNORE INTO folders VALUES(?,?)",(g.user["id"],folder))
        audit("folder_created",folder)
    return redirect(url_for("home",folder=folder,view="mine"))

@app.post("/folders/delete")
def folder_delete():
    auth()
    folder=folder_valid(request.form.get("folder",""))
    if not folder:
        abort(400)
    uid=g.user["id"]
    with tx() as conn:
        if conn.execute("SELECT 1 FROM files WHERE owner=? AND (folder=? OR substr(folder,1,length(?)+1)=?||'/')",(uid,folder,folder,folder)).fetchone():
            abort(409,"La carpeta contiene archivos, incluidos los de la papelera")
        if conn.execute("SELECT 1 FROM folders WHERE owner=? AND substr(path,1,length(?)+1)=?||'/'",(uid,folder,folder)).fetchone():
            abort(409,"La carpeta contiene subcarpetas")
        if conn.execute("SELECT 1 FROM requests WHERE owner=? AND folder=? AND expires>?",(uid,folder,int(time.time()))).fetchone():
            abort(409,"Hay solicitudes de archivos activas para esta carpeta")
        if conn.execute("SELECT 1 FROM folder_acl WHERE owner=? AND path=? UNION SELECT 1 FROM group_folder_acl WHERE owner=? AND path=?",(uid,folder,uid,folder)).fetchone():
            abort(409,"Revoca los permisos compartidos antes de eliminar la carpeta")
        conn.execute("DELETE FROM folders WHERE owner=? AND path=?",(uid,folder))
        audit("folder_removed",folder)
    return redirect(url_for("home"))

@app.route("/requests",methods=["GET","POST"])
def requests_page():
    auth()
    if request.method=="POST" and request.form.get("action")=="create":
        gate("allow_file_requests")
    if request.method=="POST":
        action=request.form.get("action")
        if action=="create":
            title=name_valid(request.form.get("title",""),100)
            folder=folder_valid(request.form.get("folder",""))
            days=integer(request.form.get("days"),1,policy("max_request_days"))
            limit=integer(request.form.get("limit"),1,1048576)*1024**2
            password=request.form.get("password","")
            if policy("require_request_password") and not password:
                abort(400,"La política exige contraseña en las solicitudes.")
            if password and not password_valid(password):
                abort(400,"Contraseña de 12 a 256 caracteres")
            token=secrets.token_urlsafe(32)
            with tx() as conn:
                conn.execute("INSERT INTO requests(token,owner,title,folder,expires,max_bytes,password) VALUES(?,?,?,?,?,?,?)",(token,g.user["id"],title,folder,int(time.time())+days*86400,limit,generate_password_hash(password) if password else None))
                audit("request_created",title)
        elif action=="revoke":
            with tx() as conn:
                conn.execute("DELETE FROM requests WHERE token=? AND owner=?",(request.form.get("token",""),g.user["id"]))
                audit("request_revoked")
        else:
            abort(400)
        return redirect(url_for("requests_page"))
    rows=db().execute("SELECT * FROM requests WHERE owner=? ORDER BY expires DESC",(g.user["id"],)).fetchall()
    return render_template("page.html",page="requests",requests=rows)

@app.route("/r/<token>",methods=["GET","POST"])
def receive(token):
    gate("allow_file_requests")
    if len(token)>100:
        abort(404)
    req=db().execute("SELECT r.* FROM requests r JOIN users u ON u.id=r.owner WHERE token=? AND u.enabled=1",(token,)).fetchone()
    if not req or req["expires"]<=time.time() or req["received"]>=req["max_bytes"] or (policy("require_request_password") and not req["password"]):
        abort(404,"Solicitud no disponible")
    if request.method=="POST":
        rate("receive",20)
        pw=request.form.get("password","")
        if req["password"] and (len(pw)>256 or not check_password_hash(req["password"],pw)):
            abort(403,"Contraseña incorrecta")
        count=save_uploads(req["owner"],req["folder"],request.files.getlist("file"),token)
        return render_template("page.html",page="received",count=count)
    return render_template("page.html",page="receive",req=req)

@app.get("/files/<fid>/preview")
def preview(fid):
    row=get_file(fid)
    path=FILES/fid
    if not path.is_file():
        abort(404)
    if row["size"]>256*1024 or Path(row["name"]).suffix.lower() not in (".txt",".md",".log",".csv",".json",".xml",".yaml",".yml",".ini",".conf",".py",".js",".html",".css",".sh"):
        abort(415,"Vista previa disponible para texto de hasta 256 KiB")
    with path.open("rb") as stream:
        content=stream.read(256*1024+1)
    if len(content)>256*1024:
        abort(415)
    return render_template("page.html",page="preview",file=row,content=content.decode("utf-8",errors="replace"))

@app.post("/files/zip")
def bundle():
    auth()
    ids=list(dict.fromkeys(request.form.getlist("fid")))
    if not ids or len(ids)>50:
        abort(400,"Selecciona entre 1 y 50 archivos")
    rows=[get_file(fid) for fid in ids]
    if sum(r["size"] for r in rows)>min(MAX_BYTES,512*1024**2):
        abort(413,"ZIP limitado a 512 MiB o al límite de la instancia")
    archive=tempfile.TemporaryFile()
    try:
        with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_STORED) as z:
            for index,row in enumerate(rows,1):
                name=f"{index:02d}-{row['name']}"
                if not (FILES/row["id"]).is_file():
                    abort(404)
                z.write(FILES/row["id"],arcname=name)
                audit("download_zip",row["id"])
        archive.seek(0)
        response=send_file(archive,mimetype="application/zip",as_attachment=True,download_name="OpenTransfer.zip")
        response.call_on_close(archive.close)
        return response
    except BaseException:
        archive.close()
        raise

@app.post("/files/<fid>/favorite")
def favorite(fid):
    get_file(fid)
    with tx() as conn:
        key=(g.user["id"],fid)
        if conn.execute("SELECT 1 FROM favorites WHERE user_id=? AND file_id=?",key).fetchone():
            conn.execute("DELETE FROM favorites WHERE user_id=? AND file_id=?",key)
        else:
            conn.execute("INSERT INTO favorites VALUES(?,?)",key)
    return redirect(url_for("home",view="favorites" if request.form.get("view")=="favorites" else "all"))

@app.route("/trash",methods=["GET","POST"])
def trash_page():
    auth()
    if request.method=="POST":
        fid=request.form.get("fid","")
        action=request.form.get("action")
        with tx() as conn:
            row=conn.execute("SELECT f.* FROM files f JOIN trash t ON t.file_id=f.id WHERE f.id=?",(fid,)).fetchone()
            if not row:
                abort(404)
            if row["owner"]!=g.user["id"] and (g.user["role"]!="admin" or not policy("admin_file_access")):
                abort(403)
            if action=="restore":
                conn.execute("DELETE FROM trash WHERE file_id=?",(fid,))
                audit("file_restored",fid)
            elif action=="purge":
                conn.execute("DELETE FROM files WHERE id=?",(fid,))
                audit("file_purged",fid)
            else:
                abort(400)
        if action=="purge":
            (FILES/fid).unlink(missing_ok=True)
        return redirect(url_for("trash_page"))
    rows=db().execute("""SELECT f.*,t.deleted FROM files f JOIN trash t ON t.file_id=f.id
        WHERE f.owner=? OR (?=1 AND ?='admin') ORDER BY t.deleted DESC""",(g.user["id"],int(policy("admin_file_access")),g.user["role"])).fetchall()
    return render_template("page.html",page="trash",files=rows)

@app.get("/admin/audit.csv")
def audit_export():
    auth(True)
    def clean(value):
        s=str(value)
        return "'"+s if s.lstrip().startswith(("=","+","-","@")) or s.startswith(("\t","\r","\n")) else s
    out=io.StringIO()
    writer=csv.writer(out)
    writer.writerow(["Fecha UTC","Usuario","Acción","Detalle"])
    for row in db().execute("SELECT * FROM audit ORDER BY id DESC LIMIT 100000"):
        writer.writerow([fmt(row["at"]),clean(row["actor"]),clean(row["action"]),clean(row["detail"])])
    return Response(out.getvalue(),mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=opentransfer-audit.csv"})

def download_response(row):
    path = FILES / row["id"]
    if not path.is_file():
        abort(404)
    return send_file(path, as_attachment=True, download_name=row["name"], mimetype="application/octet-stream", conditional=False)

@app.get("/files/<fid>/download")
def download(fid):
    row = get_file(fid)
    audit("download",fid)
    return download_response(row)

@app.route("/files/<fid>", methods=["GET","POST"])
def manage(fid):
    row = get_file(fid, True)
    if request.method == "POST":
        action = request.form.get("action")
        if action in ("rename",):
            require_file(row,"edit")
        elif action == "trash":
            require_file(row,"delete")
        elif action == "delete":
            if file_role(row)!="owner":
                abort(403,"Solo el propietario o un administrador autorizado puede borrar definitivamente.")
        elif action in ("grant_user","ungrant_user","grant","ungrant","share","revoke","set_file_role","remove_file_role"):
            require_file(row,"share")
        if action == "rename":
            name = name_valid(request.form.get("name",""))
            folder = folder_valid(request.form.get("folder",""))
            if folder != row["folder"] and file_role(row)!="owner":
                abort(403,"No puedes mover un archivo fuera del área que te han compartido.")
            with tx() as conn:
                conn.execute("UPDATE files SET name=?,folder=? WHERE id=?", (name,folder,fid))
                audit("file_edited",fid)
        elif action == "trash":
            with tx() as conn:
                conn.execute("INSERT OR IGNORE INTO trash VALUES(?,?)",(fid,int(time.time())))
                conn.execute("DELETE FROM links WHERE file_id=?",(fid,))
                conn.execute("DELETE FROM grants WHERE file_id=?",(fid,))
                conn.execute("DELETE FROM direct_grants WHERE file_id=?",(fid,))
                conn.execute("DELETE FROM file_acl WHERE file_id=?",(fid,))
                conn.execute("DELETE FROM group_file_acl WHERE file_id=?",(fid,))
                audit("file_trashed",fid)
            return redirect(url_for("trash_page"))
        elif action == "delete":
            with tx() as conn:
                conn.execute("DELETE FROM files WHERE id=?", (fid,))
                audit("file_deleted",fid)
            (FILES/fid).unlink(missing_ok=True)
            return redirect(url_for("home"))
        elif action in ("set_file_role","remove_file_role"):
            subject=request.form.get("subject")
            sid=integer(request.form.get("subject_id"),1,2**31-1)
            role=request.form.get("role","viewer")
            if subject not in ("user","group") or (action=="set_file_role" and role not in ("viewer","editor","manager")):
                abort(400)
            if subject=="user" and sid==row["owner"]:
                abort(400,"El propietario ya tiene todos los permisos.")
            if action=="set_file_role":
                gate("allow_direct_sharing" if subject=="user" else "allow_group_sharing")
            table="file_acl" if subject=="user" else "group_file_acl"
            idcol="user_id" if subject=="user" else "group_id"
            origin="users" if subject=="user" else "groups"
            with tx() as conn:
                if not conn.execute(f"SELECT 1 FROM {origin} WHERE id=?"+(" AND enabled=1" if subject=="user" else ""),(sid,)).fetchone():
                    abort(404)
                if action=="remove_file_role":
                    conn.execute(f"DELETE FROM {table} WHERE file_id=? AND {idcol}=?",(fid,sid))
                    conn.execute(f"DELETE FROM {'direct_grants' if subject=='user' else 'grants'} WHERE file_id=? AND {idcol}=?",(fid,sid))
                else:
                    conn.execute(f"INSERT INTO {table}(file_id,{idcol},role) VALUES(?,?,?) ON CONFLICT(file_id,{idcol}) DO UPDATE SET role=excluded.role",(fid,sid,role))
                    conn.execute(f"DELETE FROM {'direct_grants' if subject=='user' else 'grants'} WHERE file_id=? AND {idcol}=?",(fid,sid))
                audit(action,f"{fid}:{subject}:{sid}:{role if action=='set_file_role' else 'revoke'}")
        elif action in ("grant_user","ungrant_user"):
            if action=="grant_user":
                gate("allow_direct_sharing")
            uid=integer(request.form.get("uid"),1,2**31-1)
            with tx() as conn:
                if not conn.execute("SELECT 1 FROM users WHERE id=? AND enabled=1",(uid,)).fetchone():
                    abort(404)
                if action=="grant_user":
                    conn.execute("INSERT OR IGNORE INTO direct_grants VALUES(?,?)",(fid,uid))
                else:
                    conn.execute("DELETE FROM direct_grants WHERE file_id=? AND user_id=?",(fid,uid))
                audit(action,fid)
        elif action in ("grant","ungrant"):
            if action=="grant":
                gate("allow_group_sharing")
            gid = integer(request.form.get("group"),1,2**31-1)
            with tx() as conn:
                if not conn.execute("SELECT 1 FROM groups WHERE id=?", (gid,)).fetchone():
                    abort(404)
                if action == "grant":
                    conn.execute("INSERT OR IGNORE INTO grants VALUES(?,?)",(fid,gid))
                else:
                    conn.execute("DELETE FROM grants WHERE file_id=? AND group_id=?",(fid,gid))
                audit(action,fid)
        elif action == "share":
            gate("allow_public_links")
            days = integer(request.form.get("days"),1,policy("max_link_days"))
            limit = integer(request.form.get("limit"),0,100000)
            pw = request.form.get("password","")
            if policy("require_link_password") and not pw:
                abort(400,"La política exige contraseña en los enlaces públicos.")
            if pw and not password_valid(pw):
                abort(400,"La contraseña debe tener entre 12 y 256 caracteres")
            token = secrets.token_urlsafe(32)
            with tx() as conn:
                conn.execute("INSERT INTO links VALUES(?,?,?,?,?,0)",(token,fid,generate_password_hash(pw) if pw else None,int(time.time())+days*86400,limit))
                audit("link_created",fid)
        elif action == "revoke":
            with tx() as conn:
                conn.execute("DELETE FROM links WHERE token=? AND file_id=?", (request.form.get("token"),fid))
                audit("link_revoked",fid)
        else:
            abort(400)
        return redirect(url_for("manage",fid=fid))
    groups = db().execute("SELECT * FROM groups ORDER BY name").fetchall()
    grants = {r[0] for r in db().execute("SELECT group_id FROM grants WHERE file_id=?", (fid,))}
    links = db().execute("SELECT * FROM links WHERE file_id=?", (fid,)).fetchall()
    recipients=db().execute("SELECT id,username FROM users WHERE enabled=1 AND id!=? ORDER BY username",(row["owner"],)).fetchall()
    direct={r[0] for r in db().execute("SELECT user_id FROM direct_grants WHERE file_id=?",(fid,))}
    roles_file=db().execute("""SELECT a.user_id AS subject_id,'user' AS subject_type,u.username AS name,a.role
            FROM file_acl a JOIN users u ON a.user_id=u.id WHERE a.file_id=?
            UNION ALL
            SELECT a.group_id,'group',g.name,a.role FROM group_file_acl a JOIN groups g ON a.group_id=g.id WHERE a.file_id=?
            ORDER BY subject_type,name""",(fid,fid)).fetchall()
    return render_template("page.html",page="manage",file=row,groups=groups,grants=grants,links=links,recipients=recipients,direct=direct,roles_file=roles_file,can_share=FILE_ROLES[file_role(row)]>=3,can_delete=FILE_ROLES[file_role(row)]>=3,can_move=file_role(row)=="owner")

@app.route("/s/<token>",methods=["GET","POST"])
def shared(token):
    gate("allow_public_links")
    if len(token)>100:
        abort(404)
    sql = """SELECT f.*,l.password AS link_password,l.expires,l.max_downloads,l.downloads
        FROM links l JOIN files f ON f.id=l.file_id WHERE l.token=?
        AND NOT EXISTS (SELECT 1 FROM trash WHERE file_id=f.id)"""
    row = db().execute(sql,(token,)).fetchone()
    def valid(r):
        return r and r["expires"]>time.time() and (not r["max_downloads"] or r["downloads"]<r["max_downloads"])
    if not valid(row) or (policy("require_link_password") and not row["link_password"]):
        abort(404,"Enlace caducado o no disponible")
    if request.method == "GET":
        return render_template("page.html",page="shared",file=row)
    rate("share",60)
    password = request.form.get("password","")
    if row["link_password"] and (len(password)>256 or not check_password_hash(row["link_password"],password)):
        flash("Contraseña incorrecta.")
        return redirect(url_for("shared",token=token))
    with tx() as conn:
        row = conn.execute(sql,(token,)).fetchone()
        if not valid(row) or not (FILES/row["id"]).is_file():
            abort(404)
        conn.execute("UPDATE links SET downloads=downloads+1 WHERE token=?", (token,))
        audit("shared_download",row["id"])
    return download_response(row)

@app.get("/account/mfa/qr.svg")
def mfa_qr():
    auth()
    row=db().execute("SELECT secret FROM mfa_enrollments WHERE user_id=? AND expires>? AND session_hash=?",(g.user["id"],int(time.time()),digest(session.get("sid","")))).fetchone()
    if not row or g.user["totp"]:
        abort(404)
    secret=reveal_totp(row["secret"])
    if not secret:
        abort(404)
    uri=pyotp.TOTP(secret).provisioning_uri(name=g.user["username"],issuer_name="OpenTransfer")
    qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=8,border=4)
    qr.add_data(uri)
    qr.make(fit=True)
    stream=io.BytesIO()
    qr.make_image(image_factory=SvgPathImage).save(stream)
    return Response(stream.getvalue(),mimetype="image/svg+xml")

@app.route("/notifications",methods=["GET","POST"])
def notifications():
    auth()
    if request.method=="POST":
        action=request.form.get("action")
        if action=="read_all":
            db().execute("UPDATE security_notices SET seen=1 WHERE user_id=?",(g.user["id"],))
        elif action=="read":
            nid=integer(request.form.get("id"),1,2**63-1)
            db().execute("UPDATE security_notices SET seen=1 WHERE id=? AND user_id=?",(nid,g.user["id"]))
        else:
            abort(400)
        return redirect(url_for("notifications"))
    notices=db().execute("SELECT id,event,detail,created,seen FROM security_notices WHERE user_id=? ORDER BY id DESC LIMIT 200",(g.user["id"],)).fetchall()
    return render_template("page.html",page="notifications",notices=notices)

@app.route("/account",methods=["GET","POST"])
def account():
    auth()
    # Discard enrollment secrets held by older, readable Flask session cookies.
    session.pop("enroll",None)
    session.pop("enroll_at",None)
    if request.method == "POST":
        rate("account",15)
        if not check_password_hash(g.user["password"],request.form.get("current","")[:257]):
            abort(403,"Contraseña incorrecta")
        action = request.form.get("action")
        if action == "revoke_session":
            token_hash=request.form.get("session_id","")
            if not re.fullmatch(r"[a-f0-9]{64}",token_hash):
                abort(400)
            with tx() as conn:
                result=conn.execute("DELETE FROM sessions WHERE token_hash=? AND user_id=?",(token_hash,g.user["id"]))
                if not result.rowcount:
                    abort(404)
                audit("session_revoked")
                notify(conn,g.user["id"],"session_revoked")
            if token_hash==digest(session.get("sid","")):
                session.clear()
                return redirect(url_for("login"))
            flash("Sesión revocada.")
            return redirect(url_for("account"))
        if action == "logout_all":
            audit("sessions_revoked")
            notify(db(),g.user["id"],"sessions_revoked")
            db().execute("UPDATE users SET version=version+1 WHERE id=?",(g.user["id"],))
            revoke_current()
            session.clear()
            return redirect(url_for("login"))
        if action == "password":
            new = request.form.get("new","")
            if not password_valid(new):
                abort(400,"Usa entre 12 y 256 caracteres")
            db().execute("UPDATE users SET password=?,version=version+1 WHERE id=?", (generate_password_hash(new),g.user["id"]))
            audit("password_changed")
            notify(db(),g.user["id"],"password_changed")
            session.clear()
            return redirect(url_for("login"))
        if action == "mfa_start":
            if g.user["totp"]:
                abort(400)
            secret=pyotp.random_base32()
            with tx() as conn:
                conn.execute("""INSERT INTO mfa_enrollments(user_id,secret,expires,session_hash) VALUES(?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET secret=excluded.secret,expires=excluded.expires,session_hash=excluded.session_hash""",
                (g.user["id"],protect_totp(secret),int(time.time())+600,digest(session.get("sid",""))))
                audit("mfa_enrollment_started")
        elif action == "mfa_enable":
            pending=db().execute("SELECT secret FROM mfa_enrollments WHERE user_id=? AND expires>? AND session_hash=?",(g.user["id"],int(time.time()),digest(session.get("sid","")))).fetchone()
            if not pending or g.user["totp"]:
                abort(400,"La configuración MFA caducó. Iníciala de nuevo.")
            secret=reveal_totp(pending["secret"])
            if not secret:
                abort(400,"No se puede descifrar la configuración MFA.")
            step=totp_step(secret,request.form.get("code",""))
            if step is None:
                abort(400,"Código inválido")
            with tx() as conn:
                enrollment=conn.execute("SELECT secret FROM mfa_enrollments WHERE user_id=? AND expires>? AND session_hash=?",(g.user["id"],int(time.time()),digest(session.get("sid","")))).fetchone()
                if not enrollment or enrollment["secret"]!=pending["secret"]:
                    abort(409,"La configuración MFA ha cambiado. Iníciala de nuevo.")
                changed=conn.execute("UPDATE users SET totp=?,last_totp=?,version=version+1 WHERE id=? AND version=? AND enabled=1 AND totp IS NULL", (protect_totp(secret),step,g.user["id"],g.user["version"]))
                if not changed.rowcount:
                    abort(409,"La cuenta ha cambiado.")
                conn.execute("DELETE FROM mfa_enrollments WHERE user_id=?",(g.user["id"],))
                codes=new_recovery_codes(conn,g.user["id"])
                audit("mfa_enabled")
                notify(conn,g.user["id"],"mfa_enabled")
            session.clear()
            g.user=None
            return render_template("page.html",page="mfa_recovery",codes=codes)
        elif action == "mfa_recovery":
            step=totp_step(g.user["totp"],request.form.get("code","")) if g.user["totp"] else None
            if step is None or step <= g.user["last_totp"]:
                abort(403,"Código TOTP inválido o reutilizado")
            with tx() as conn:
                updated=conn.execute("UPDATE users SET last_totp=? WHERE id=? AND last_totp<? AND version=?",(step,g.user["id"],step,g.user["version"]))
                if updated.rowcount!=1:
                    abort(403,"Código ya utilizado o sesión modificada.")
                codes=new_recovery_codes(conn,g.user["id"])
                audit("mfa_recovery_regenerated")
                notify(conn,g.user["id"],"mfa_recovery_regenerated")
            return render_template("page.html",page="mfa_recovery",codes=codes)
        elif action == "mfa_disable":
            if policy("require_mfa") or (g.user["role"]=="admin" and policy("require_admin_mfa")):
                abort(403,"La política de seguridad exige mantener MFA activo.")
            step = totp_step(g.user["totp"],request.form.get("code","")) if g.user["totp"] else None
            if step is None or step <= g.user["last_totp"]:
                abort(403,"Código inválido o reutilizado")
            with tx() as conn:
                g.pop("_policies",None)
                if policy("require_mfa") or (g.user["role"]=="admin" and policy("require_admin_mfa")):
                    abort(403,"La política de seguridad exige mantener MFA activo.")
                updated=conn.execute("UPDATE users SET totp=NULL,last_totp=-1,version=version+1 WHERE id=? AND last_totp<? AND version=? AND enabled=1 AND totp=?",(g.user["id"],step,g.user["version"],g.user["totp"]))
                if updated.rowcount!=1:
                    abort(403,"Código ya utilizado o sesión modificada.")
                conn.execute("DELETE FROM recovery_codes WHERE user_id=?",(g.user["id"],))
                audit("mfa_disabled")
                notify(conn,g.user["id"],"mfa_disabled")
            session.clear()
            return redirect(url_for("login"))
        else:
            abort(400)
        return redirect(url_for("account"))
    pending=db().execute("SELECT secret FROM mfa_enrollments WHERE user_id=? AND expires>? AND session_hash=?",(g.user["id"],int(time.time()),digest(session.get("sid","")))).fetchone()
    enroll=reveal_totp(pending["secret"]) if pending else None
    recent=db().execute("SELECT at,action,detail FROM audit WHERE actor=? ORDER BY id DESC LIMIT 25",(g.user["username"],)).fetchall()
    active_sessions=db().execute("""SELECT s.token_hash,s.expires,d.created,d.ip,d.agent
        FROM sessions s LEFT JOIN session_details d ON d.token_hash=s.token_hash
        WHERE s.user_id=? AND s.version=? AND s.expires>? ORDER BY d.created DESC""",
        (g.user["id"],g.user["version"],int(time.time()))).fetchall()
    return render_template("page.html",page="account",enroll=enroll,recent=recent,active_sessions=active_sessions,current_session=digest(session.get("sid","")))

@app.route("/admin/settings",methods=["GET","POST"])
def admin_settings():
    auth(True)
    if request.method=="POST":
        rate("admin_settings",10)
        submitted=request.form.get("current_password","")
        if len(submitted)>256 or not check_password_hash(g.user["password"],submitted):
            abort(403,"Contraseña de administrador incorrecta.")
        values={key:("1" if request.form.get(key)=="on" else "0") for key in POLICY_BOOL}
        for key,(_,low,high,_) in POLICY_INT.items():
            values[key]=str(integer(request.form.get(key),low,high))
        values["workspace_name"]=name_valid(request.form.get("workspace_name",""),64)
        if (values["require_admin_mfa"]=="1" or values["require_mfa"]=="1") and not g.user["totp"]:
            abort(409,"Activa primero MFA en tu propia cuenta antes de exigirlo.")
        with tx() as conn:
            for key,value in values.items():
                previous=str(int(policies()[key])) if key in POLICY_BOOL else str(policies()[key])
                if previous!=value:
                    conn.execute("INSERT INTO site_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,value))
                    audit("policy_change",key+"="+value)
        g.pop("_policies",None)
        flash("Configuración guardada y aplicada.")
        return redirect(url_for("admin_settings"))
    return render_template("page.html",page="settings",policy_bool=POLICY_BOOL,policy_int=POLICY_INT,site=policies())

@app.route("/admin",methods=["GET","POST"])
def admin():
    auth(True)
    if request.method == "POST":
        action = request.form.get("action")
        try:
            with tx() as conn:
                if action == "create":
                    name = request.form.get("username","").strip().lower()
                    pw = request.form.get("password","")
                    role = request.form.get("role","user")
                    quota = integer(request.form.get("quota") or policy("default_quota_mib"),1,1048576)*1024**2
                    if not username_valid(name) or not password_valid(pw) or role not in ("admin","user"):
                        abort(400,"Usuario, contraseña o rol inválido")
                    conn.execute("INSERT INTO users(username,password,role,quota) VALUES(?,?,?,?)",(name,generate_password_hash(pw),role,quota))
                    audit("user_created",name)
                elif action in ("toggle","quota","reset","role","sessions"):
                    uid = integer(request.form.get("uid"),1,2**31-1)
                    row = conn.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
                    if not row:
                        abort(404)
                    if action == "toggle":
                        if uid == g.user["id"]:
                            abort(400,"No puedes desactivar tu propia cuenta")
                        if row["role"]=="admin" and row["enabled"] and conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND enabled=1").fetchone()[0] <= 1:
                            abort(409,"Debe existir al menos un administrador activo")
                        conn.execute("UPDATE users SET enabled=1-enabled,version=version+1 WHERE id=?",(uid,))
                    elif action == "role":
                        new_role=request.form.get("role")
                        password=request.form.get("current_password","")
                        if uid==g.user["id"]:
                            abort(400,"No puedes modificar tu propio rol.")
                        if new_role not in ("admin","user"):
                            abort(400,"Rol desconocido.")
                        if len(password)>256 or not check_password_hash(g.user["password"],password):
                            abort(403,"Confirma tu contraseña para cambiar el rol.")
                        if row["role"]=="admin" and new_role=="user" and row["enabled"] and conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND enabled=1").fetchone()[0]<=1:
                            abort(409,"Debe existir al menos un administrador activo.")
                        conn.execute("UPDATE users SET role=?,version=version+1 WHERE id=?",(new_role,uid))
                        conn.execute("DELETE FROM sessions WHERE user_id=?",(uid,))
                        audit("role_changed",f"{row['username']}:{row['role']}->{new_role}")
                        notify(conn,uid,"role_changed",new_role)
                    elif action == "sessions":
                        if uid==g.user["id"]:
                            abort(400,"Cierra tus sesiones desde Mi seguridad.")
                        conn.execute("UPDATE users SET version=version+1 WHERE id=?",(uid,))
                        conn.execute("DELETE FROM sessions WHERE user_id=?",(uid,))
                        audit("user_sessions_revoked",row["username"])
                        notify(conn,uid,"sessions_revoked_by_admin")
                    elif action == "reset":
                        if uid == g.user["id"]:
                            abort(400,"Usa tu perfil")
                        pw = request.form.get("password","")
                        if not password_valid(pw):
                            abort(400,"Contraseña inválida")
                        conn.execute("UPDATE users SET password=?,totp=NULL,last_totp=-1,version=version+1 WHERE id=?",(generate_password_hash(pw),uid))
                        conn.execute("DELETE FROM recovery_codes WHERE user_id=?",(uid,))
                        conn.execute("DELETE FROM mfa_enrollments WHERE user_id=?",(uid,))
                        notify(conn,uid,"credentials_reset")
                        conn.execute("DELETE FROM mfa_enrollments WHERE user_id=?",(uid,))
                    else:
                        conn.execute("UPDATE users SET quota=? WHERE id=?",(integer(request.form.get("quota"),1,1048576)*1024**2,uid))
                    audit(action,row["username"])
                elif action == "group":
                    name = name_valid(request.form.get("name",""),80)
                    conn.execute("INSERT INTO groups(name) VALUES(?)",(name,))
                    audit("group_created",name)
                elif action in ("member","remove_member"):
                    uid = integer(request.form.get("uid"),1,2**31-1)
                    gid = integer(request.form.get("gid"),1,2**31-1)
                    if action == "member":
                        conn.execute("INSERT OR IGNORE INTO members VALUES(?,?)",(uid,gid))
                    else:
                        conn.execute("DELETE FROM members WHERE user_id=? AND group_id=?",(uid,gid))
                    audit(action,f"{uid}:{gid}")
                elif action == "delete_group":
                    gid = integer(request.form.get("gid"),1,2**31-1)
                    conn.execute("DELETE FROM groups WHERE id=?",(gid,))
                    audit(action,str(gid))
                else:
                    abort(400)
        except sqlite3.IntegrityError:
            flash("El registro ya existe o no es válido.")
        return redirect(url_for("admin"))
    users = db().execute("SELECT u.*,COALESCE((SELECT SUM(size) FROM files WHERE owner=u.id),0) AS used FROM users u ORDER BY username").fetchall()
    groups = db().execute("SELECT * FROM groups ORDER BY name").fetchall()
    members = {(r[0],r[1]) for r in db().execute("SELECT user_id,group_id FROM members")}
    logs = db().execute("SELECT * FROM audit ORDER BY id DESC LIMIT 200").fetchall()
    usage=shutil.disk_usage(FILES)
    stats={"files":db().execute("SELECT COUNT(*) FROM files").fetchone()[0],"bytes":db().execute("SELECT COALESCE(SUM(size),0) FROM files").fetchone()[0],"free":usage.free,"links":db().execute("SELECT COUNT(*) FROM links WHERE expires>?",(int(time.time()),)).fetchone()[0]}
    return render_template("page.html",page="admin",users=users,groups=groups,members=members,logs=logs,stats=stats)

@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(429)
@app.errorhandler(409)
@app.errorhandler(415)
@app.errorhandler(422)
@app.errorhandler(503)
def error(exc):
    return render_template("page.html",page="error",error=exc),exc.code

@app.errorhandler(500)
def server_error(exc):
    app.logger.exception("Unhandled server error request_id=%s",g.get("request_id","unknown"))
    safe=type("SafeError",(),{"code":500,"description":"Error interno. Identificador: "+g.get("request_id","unknown")})()
    return render_template("page.html",page="error",error=safe),500

def maintenance():
    now=int(time.time())
    cutoff=now-TRASH_DAYS*86400
    conn=connect()
    doomed=[]
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        doomed=[r[0] for r in conn.execute("SELECT file_id FROM trash WHERE deleted<?",(cutoff,))]
        for fid in doomed:
            conn.execute("DELETE FROM files WHERE id=?",(fid,))
        conn.execute("DELETE FROM sessions WHERE expires<=? OR NOT EXISTS (SELECT 1 FROM users u WHERE u.id=sessions.user_id AND u.enabled=1 AND u.version=sessions.version)",(now,))
        conn.execute("DELETE FROM links WHERE expires<=?",(now,))
        conn.execute("DELETE FROM requests WHERE expires<=?",(now,))
        conn.execute("DELETE FROM attempts WHERE bucket<?",(now//300-2,))
        audit_days=max(30,min(3650,int(os.environ.get("OT_AUDIT_RETENTION_DAYS","365"))))
        conn.execute("DELETE FROM audit WHERE at<?",(now-audit_days*86400,))
        conn.execute("DELETE FROM security_notices WHERE created<?",(now-90*86400,))
        conn.execute("DELETE FROM mfa_enrollments WHERE expires<=?",(now,))
        expired_uploads=[r[0] for r in conn.execute("SELECT id FROM upload_sessions WHERE expires<=?",(now,))]
        conn.execute("DELETE FROM upload_sessions WHERE expires<=?",(now,))
        # Upgrade legacy unencrypted MFA secrets in place without invalidating TOTP.
        old=conn.execute("SELECT id,totp FROM users WHERE totp IS NOT NULL AND totp NOT LIKE 'fernet:%'").fetchall()
        for row in old:
            conn.execute("UPDATE users SET totp=? WHERE id=?",(protect_totp(row["totp"]),row["id"]))
        conn.execute("INSERT INTO audit(actor,action,detail,at) VALUES('system','maintenance',?,?)",(f"purged={len(doomed)}",now))
    for fid in doomed:
        (FILES/fid).unlink(missing_ok=True)
    for sid in expired_uploads:
        (FILES/".staging"/sid).unlink(missing_ok=True)
    conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
    conn.execute("PRAGMA optimize")
    print(f"Maintenance complete. Purged {len(doomed)} file(s).")

def doctor():
    conn=connect()
    check=conn.execute("PRAGMA quick_check").fetchone()[0]
    expected={r[0] for r in conn.execute("SELECT id FROM files")}
    actual={p.name for p in FILES.iterdir() if p.is_file()}
    missing=expected-actual
    orphans=actual-expected
    size_mismatch=0
    hash_mismatch=0
    verify_hash=os.environ.get("OT_CHECK_HASH","0")=="1"
    for row in conn.execute("SELECT id,size,sha256 FROM files"):
        path=FILES/row["id"]
        if not path.is_file():
            continue
        if path.stat().st_size!=row["size"]:
            size_mismatch+=1
        if verify_hash and row["sha256"] and stream_sha256(path)!=row["sha256"]:
            hash_mismatch+=1
    invalid_mfa=sum(1 for row in conn.execute("SELECT totp FROM users WHERE totp IS NOT NULL")
        if reveal_totp(row["totp"]) is None)
    admins=conn.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND enabled=1").fetchone()[0]
    free=shutil.disk_usage(FILES).free
    av_required=os.environ.get("OT_AV_REQUIRED","0")=="1"
    scanner_missing=av_required and not shutil.which("clamdscan")
    print(f"version={APP_VERSION} db={check} files={len(expected)} missing={len(missing)} orphans={len(orphans)} size_errors={size_mismatch} hash_errors={hash_mismatch} mfa_key_errors={invalid_mfa} av_required={int(av_required)} scanner_missing={int(bool(scanner_missing))} active_admins={admins} free_bytes={free}")
    if check!="ok" or missing or orphans or size_mismatch or hash_mismatch or invalid_mfa or scanner_missing or admins<1 or free<16*1024**2:
        raise SystemExit(2)

def cli_create_user():
    """Create an ordinary OpenTransfer account from the native root-only wrapper."""
    name=input("Nuevo usuario: ").strip().lower()
    if not username_valid(name):
        raise SystemExit("Usuario inválido. Usa 3-48 caracteres: letras, números, _, . o -.")
    conn=connect()
    try:
        if conn.execute("SELECT 1 FROM users WHERE username=?",(name,)).fetchone():
            raise SystemExit("Ya existe ese usuario. No se modificó nada.")
        password=getpass("Contraseña (mínimo 12 caracteres): ")
        if not password_valid(password) or password!=getpass("Repite contraseña: "):
            raise SystemExit("La contraseña es inválida o no coincide.")
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM users WHERE username=?",(name,)).fetchone():
                raise SystemExit("El usuario ya existe; no se modificó nada.")
            default=int(POLICY_DEFAULTS["default_quota_mib"])
            setting=conn.execute("SELECT value FROM site_settings WHERE key='default_quota_mib'").fetchone()
            if setting:
                try:
                    candidate=int(setting["value"])
                    if 1<=candidate<=1048576:
                        default=candidate
                except ValueError:
                    pass
            conn.execute("INSERT INTO users(username,password,role,quota) VALUES(?,?,'user',?)",
                         (name,generate_password_hash(password),default*1024**2))
            conn.execute("INSERT INTO audit(actor,action,detail,at) VALUES('system-cli','user_created',?,?)",
                         (name,int(time.time())))
        print("Usuario creado: "+name+" (rol usuario, cuota "+str(default)+" MiB).")
    finally:
        conn.close()

def cli_list_users():
    conn=connect()
    try:
        for row in conn.execute("SELECT id,username,role,enabled,quota FROM users ORDER BY id"):
            status="activo" if row["enabled"] else "bloqueado"
            print(f"{row['id']:>4}  {row['username']:<25} {row['role']:<6} {status:<9} {row['quota']//1048576} MiB")
    finally:
        conn.close()

def cli():
    init_db()
    if len(sys.argv)!=2 or sys.argv[1] not in ("init","reset-admin","maintain","doctor","create-user","list-users"):
        raise SystemExit("Usage: python app.py init | reset-admin | maintain | doctor | create-user | list-users")
    if sys.argv[1]=="create-user":
        cli_create_user()
        return
    if sys.argv[1]=="list-users":
        cli_list_users()
        return
    if sys.argv[1]=="maintain":
        maintenance()
        return
    if sys.argv[1]=="doctor":
        doctor()
        return
    name=input("Usuario administrador: ").strip().lower()
    pw=getpass("Contraseña (mínimo 12 caracteres): ")
    if not username_valid(name) or not password_valid(pw) or pw!=getpass("Repite contraseña: "):
        raise SystemExit("Datos inválidos")
    conn=connect()
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if sys.argv[1]=="init":
            if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                raise SystemExit("Ya existe una cuenta. No se modificó nada.")
            conn.execute("INSERT INTO users(username,password,role) VALUES(?,?,'admin')",(name,generate_password_hash(pw)))
        else:
            cur=conn.execute("UPDATE users SET password=?,totp=NULL,last_totp=-1,enabled=1,version=version+1 WHERE username=? AND role='admin'",(generate_password_hash(pw),name))
            if cur.rowcount:
                uid=conn.execute("SELECT id FROM users WHERE username=?",(name,)).fetchone()[0]
                conn.execute("DELETE FROM recovery_codes WHERE user_id=?",(uid,))
            if not cur.rowcount:
                raise SystemExit("Administrador no encontrado")
    print("Administrador preparado.")

init_db()
if __name__=="__main__":
    cli()
