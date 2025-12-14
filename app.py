import os
import sqlite3
import uuid
from functools import wraps
from datetime import datetime

from flask import (
    Flask, render_template, request, redirect, url_for,
    session, flash, send_from_directory
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

from PIL import Image, ImageDraw, ImageFont


# =======================
# Config
# =======================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "photobox.db")

STATIC_DIR = os.path.join(BASE_DIR, "static")
UPLOAD_DIR = os.path.join(STATIC_DIR, "uploads")
OUTPUT_DIR = os.path.join(STATIC_DIR, "outputs")
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(OUTPUT_DIR, exist_ok=True)

ALLOWED_EXT = {"png", "jpg", "jpeg", "webp"}

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET", "dev-secret-change-me")


# =======================
# DB
# =======================
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = db()
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      name TEXT NOT NULL,
      email TEXT NOT NULL UNIQUE,
      password_hash TEXT NOT NULL,
      created_at TEXT NOT NULL
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS strips (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      user_id INTEGER NOT NULL,
      user_name TEXT NOT NULL,
      partner_name TEXT NOT NULL,
      frame_count INTEGER NOT NULL DEFAULT 4,
      output_path TEXT NOT NULL,
      created_at TEXT NOT NULL,
      FOREIGN KEY(user_id) REFERENCES users(id)
    )
    """)
    conn.commit()
    conn.close()

init_db()

def ensure_column_strips_frame_count():
    conn = db()
    cur = conn.cursor()

    cur.execute("PRAGMA table_info(strips)")
    cols = [row["name"] for row in cur.fetchall()]

    if "frame_count" not in cols:
        cur.execute("ALTER TABLE strips ADD COLUMN frame_count INTEGER DEFAULT 4")
        conn.commit()

    conn.close()


# =======================
# Auth
# =======================
def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

def allowed_file(filename: str) -> bool:
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in ALLOWED_EXT


# =======================
# Photostrip generator
# =======================
def _load_font(size: int):
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except Exception:
        return ImageFont.load_default()

def generate_strip(image_paths, user_name, partner_name, frame_count=4):
    """
    Photostrip 2x6 inch @300dpi -> 600x1800 px
    frame_count: 2/3/4
    """
    W, H = 600, 1800
    padding = 40
    gap = 20
    header_h = 90
    footer_h = 240

    photo_area_top = padding + header_h
    photo_area_bottom = H - (padding + footer_h)
    photo_area_h = photo_area_bottom - photo_area_top

    frames = max(2, min(4, int(frame_count)))
    frame_h = (photo_area_h - gap * (frames - 1)) // frames
    frame_w = W - 2 * padding

    canvas = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(canvas)

    font_title = _load_font(30)
    font_text = _load_font(34)
    font_small = _load_font(18)

    # header
    title = "PHOTOBOX"
    tw = draw.textlength(title, font=font_title)
    draw.text(((W - tw) / 2, padding), title, fill="black", font=font_title)

    # frames
    for i in range(frames):
        x = padding
        y = photo_area_top + i * (frame_h + gap)

        draw.rectangle([x-2, y-2, x + frame_w + 2, y + frame_h + 2], outline="black", width=2)

        if i < len(image_paths):
            img = Image.open(image_paths[i]).convert("RGB")

            # cover crop to fit
            img_ratio = img.width / img.height
            frame_ratio = frame_w / frame_h

            if img_ratio > frame_ratio:
                new_w = int(img.height * frame_ratio)
                left = (img.width - new_w) // 2
                img = img.crop((left, 0, left + new_w, img.height))
            else:
                new_h = int(img.width / frame_ratio)
                top = (img.height - new_h) // 2
                img = img.crop((0, top, img.width, top + new_h))

            img = img.resize((frame_w, frame_h))
            canvas.paste(img, (x, y))

    # footer
    footer_top = H - (padding + footer_h) + 45
    line = f"{user_name} ❤ {partner_name}"
    lw = draw.textlength(line, font=font_text)
    draw.text(((W - lw) / 2, footer_top), line, fill="black", font=font_text)

    stamp = datetime.now().strftime("%d %b %Y • %H:%M")
    sw = draw.textlength(stamp, font=font_small)
    draw.text(((W - sw) / 2, footer_top + 75), stamp, fill="black", font=font_small)

    out_name = f"strip_{uuid.uuid4().hex}.png"
    out_path = os.path.join(OUTPUT_DIR, out_name)
    canvas.save(out_path, "PNG")
    return f"outputs/{out_name}"


# =======================
# Routes
# =======================
@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email or not password:
            flash("Semua field wajib diisi.", "error")
            return redirect(url_for("register"))

        pw_hash = generate_password_hash(password)

        try:
            conn = db()
            conn.execute(
                "INSERT INTO users (name, email, password_hash, created_at) VALUES (?,?,?,?)",
                (name, email, pw_hash, datetime.now().isoformat())
            )
            conn.commit()
            conn.close()
            flash("Daftar berhasil. Silakan login.", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email sudah terdaftar.", "error")
            return redirect(url_for("register"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = db()
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        conn.close()

        if not user or not check_password_hash(user["password_hash"], password):
            flash("Email atau password salah.", "error")
            return redirect(url_for("login"))

        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        return redirect(url_for("dashboard"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/dashboard", methods=["GET", "POST"])
@login_required
def dashboard():
    if request.method == "POST":
        user_name = request.form.get("user_name", "").strip()
        partner_name = request.form.get("partner_name", "").strip()
        frame_count = request.form.get("frame_count", "4").strip()
        files = request.files.getlist("photos")

        if frame_count not in {"2", "3", "4"}:
            frame_count = "4"
        frame_count = int(frame_count)

        if not user_name or not partner_name:
            flash("Nama kamu & nama pasangan/sahabat wajib diisi.", "error")
            return redirect(url_for("dashboard"))

        saved_paths = []
        for f in files[:4]:
            if not f or f.filename == "":
                continue
            if not allowed_file(f.filename):
                flash("Format file harus jpg/png/jpeg/webp.", "error")
                return redirect(url_for("dashboard"))

            fn = secure_filename(f.filename)
            unique = f"{uuid.uuid4().hex}_{fn}"
            path = os.path.join(UPLOAD_DIR, unique)
            f.save(path)
            saved_paths.append(path)

        if len(saved_paths) == 0:
            flash("Upload minimal 1 foto.", "error")
            return redirect(url_for("dashboard"))

        out_rel = generate_strip(saved_paths, user_name, partner_name, frame_count=frame_count)

        conn = db()
        conn.execute(
            "INSERT INTO strips (user_id, user_name, partner_name, frame_count, output_path, created_at) VALUES (?,?,?,?,?,?)",
            (session["user_id"], user_name, partner_name, frame_count, out_rel, datetime.now().isoformat())
        )
        conn.commit()
        conn.close()

        return redirect(url_for("result", path=out_rel))

    conn = db()
    rows = conn.execute(
        "SELECT * FROM strips WHERE user_id = ? ORDER BY id DESC LIMIT 10",
        (session["user_id"],)
    ).fetchall()
    conn.close()

    return render_template("dashboard.html", rows=rows)


@app.route("/result")
@login_required
def result():
    path = request.args.get("path", "")
    if not path:
        return redirect(url_for("dashboard"))
    return render_template("result.html", path=path)


@app.route("/download/<filename>")
@login_required
def download(filename):
    return send_from_directory(OUTPUT_DIR, filename, as_attachment=True)


if __name__ == "__main__":
    app.run(debug=True)
