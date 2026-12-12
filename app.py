import os
import re
import io
import json
import base64
import logging
import secrets
import time
import threading
import ipaddress
import socket
from urllib.parse import urlparse, quote
from collections import defaultdict, deque
from functools import wraps

from datetime import datetime
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

load_dotenv()

from flask import (
    Flask,
    render_template,
    request,
    jsonify,
    redirect,
    url_for,
    flash,
    session
)

from flask_login import (
    LoginManager,
    login_user,
    logout_user,
    login_required,
    current_user
)

from pypdf import PdfReader
import requests

from chatbot import get_response, get_response_with_metadata, generate_title, detect_intent
from models import db, User, Conversation, Message, ShareLink, ImageGenerationQuota


# ==========================================
# CONFIGURATION
# ==========================================

app = Flask(__name__)

# Generate and persist a strong local secret when the user has not supplied one.
# The key is stored under instance/ (ignored by Git and excluded from ZIPs).
secret_key = os.getenv("SECRET_KEY", "").strip()
if not secret_key:
    os.makedirs(app.instance_path, exist_ok=True)
    secret_file = os.path.join(app.instance_path, "secret_key")
    try:
        with open(secret_file, "r", encoding="utf-8") as key_handle:
            secret_key = key_handle.read().strip()
    except FileNotFoundError:
        secret_key = secrets.token_urlsafe(48)
        with open(secret_file, "w", encoding="utf-8") as key_handle:
            key_handle.write(secret_key)
        try:
            os.chmod(secret_file, 0o600)
        except OSError:
            pass
app.config["SECRET_KEY"] = secret_key

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgres://",
        "postgresql+psycopg://",
        1
    )

elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace(
        "postgresql://",
        "postgresql+psycopg://",
        1
    )

app.config["SQLALCHEMY_DATABASE_URI"] = (
    DATABASE_URL if DATABASE_URL else "sqlite:///pearl_ai.db"
)

app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True,
    "pool_recycle": 300,
    "pool_timeout": 30,
    "connect_args": {
        "connect_timeout": 15
    } if DATABASE_URL else {}
}

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.getenv("COOKIE_SECURE", "0").lower() in ("1", "true", "yes")
app.config["PERMANENT_SESSION_LIFETIME"] = 60 * 60 * 12
app.config["MAX_CONTENT_LENGTH"] = 35 * 1024 * 1024

db.init_app(app)


@app.route("/favicon.ico")
def favicon():
    return redirect(url_for("static", filename="pearl-robot.png"))


login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"
login_manager.session_protection = "strong"

MAX_IMAGES = 3
MAX_IMAGE_SIZE = 5 * 1024 * 1024

MAX_PDF_SIZE = 8 * 1024 * 1024
MAX_PDF_PAGES = 30
MAX_PDF_TEXT_LENGTH = 60000

MAX_MESSAGES = 80
MAX_TEXT_LENGTH = 60000

ALLOWED_MIME_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp"
}


# ==========================================
# CSRF PROTECTION AND BASIC RATE LIMITING
# ==========================================

_rate_buckets = defaultdict(deque)
_rate_lock = threading.Lock()


def get_csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": get_csrf_token}


@app.before_request
def protect_state_changing_requests():
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRFToken") or request.form.get("csrf_token")
        if not expected or not supplied or not secrets.compare_digest(expected, supplied):
            if request.path.startswith("/api/") or request.path in {
                "/chat",
                "/generate-image",
                "/detect-intent"
            }:
                return jsonify({"error": "Security token expired. Refresh the page and try again."}), 400
            return "Security token expired or invalid. Please refresh the page and try again.", 400


def rate_limit(max_requests, window_seconds, key_builder=None):
    """Small single-process limiter; use a shared store for multi-worker deployment."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
                return view(*args, **kwargs)
            identity = key_builder() if key_builder else (request.remote_addr or "unknown")
            bucket_key = (request.endpoint, str(identity))
            now = time.monotonic()
            with _rate_lock:
                bucket = _rate_buckets[bucket_key]
                while bucket and now - bucket[0] >= window_seconds:
                    bucket.popleft()
                if len(bucket) >= max_requests:
                    response = jsonify({"error": "Too many attempts. Please wait and try again."})
                    response.status_code = 429
                    response.headers["Retry-After"] = str(max(1, int(window_seconds - (now - bucket[0]))))
                    return response
                bucket.append(now)
            return view(*args, **kwargs)
        return wrapped
    return decorator


@app.after_request
def add_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(self), geolocation=()")
    if app.config.get("SESSION_COOKIE_SECURE"):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


# ==========================================
# DATABASE INITIALIZATION
# ==========================================

@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


def initialize_database():
    try:
        print("Connecting to database...")

        with app.app_context():
            db.create_all()
            # Safe additive migration: preserve existing users, conversations and messages.
            from sqlalchemy import inspect, text
            inspector = inspect(db.engine)
            conversation_columns = {
                column["name"] for column in inspector.get_columns("conversation")
            }
            if "is_pinned" not in conversation_columns:
                default_value = "FALSE" if db.engine.dialect.name == "postgresql" else "0"
                db.session.execute(text(
                    f"ALTER TABLE conversation ADD COLUMN is_pinned BOOLEAN NOT NULL DEFAULT {default_value}"
                ))
                db.session.commit()
            user_columns = {column["name"] for column in inspector.get_columns("user")}
            if "profile_photo_data" not in user_columns:
                db.session.execute(text("ALTER TABLE \"user\" ADD COLUMN profile_photo_data TEXT"))
            if "preferences_json" not in user_columns:
                db.session.execute(text("ALTER TABLE \"user\" ADD COLUMN preferences_json TEXT NOT NULL DEFAULT '{}'"))
            db.session.commit()

        print("Database connected successfully!")
        print("Tables checked successfully!")

    except Exception:
        app.logger.exception("Database initialization failed")
        raise


def make_conversation_title(source_text):
    """Require an AI-generated title; never fall back to prompt text."""
    source_text = str(source_text or "").strip()
    if not source_text:
        raise ValueError("Please enter a message so Pearl AI can create a conversation title.")
    candidate = generate_title(source_text)
    candidate = re.sub(r"\s+", " ", str(candidate or "")).strip().strip("\"'`")
    generic_titles = {
        "", "conversation", "new chat", "new conversation",
        "general conversation", "general chat", "discussion",
        "image analysis", "untitled conversation", "generating title..."
    }
    if candidate.lower() in generic_titles or len(candidate) < 3:
        raise RuntimeError("Pearl AI could not generate a suitable conversation title. Please retry.")
    return candidate[:60]


# ==========================================
# PASSWORD VALIDATION
# ==========================================

def valid_password(password):
    return (
        isinstance(password, str)
        and len(password) >= 8
        and re.search(r"[A-Z]", password)
        and re.search(r"[a-z]", password)
        and re.search(r"[0-9]", password)
        and re.search(r"[^A-Za-z0-9]", password)
    )


# ==========================================
# PEARL ID GENERATION
# ==========================================

def generate_pearl_id(name, birthday):
    clean_name = re.sub(r"\s+", "", name)

    if not clean_name:
        raise ValueError("Name cannot be empty.")

    initials = (
        clean_name[0] + clean_name[-1]
    ).upper()

    birth_date = datetime.strptime(
        birthday,
        "%Y-%m-%d"
    )

    birthday_code = birth_date.strftime("%d%m")

    return f"PEARLAI-{initials}-{birthday_code}"


# ==========================================
# HOME
# ==========================================

@app.route("/")
def landing():
    """Public Pearl AI landing page."""
    if current_user.is_authenticated:
        return redirect(url_for("home"))
    return render_template("landing.html")


@app.route("/get-started")
def get_started():
    """Show Sign In and Register choices before authentication."""
    if current_user.is_authenticated:
        return redirect(url_for("home"))
    return render_template("get_started.html")


@app.route("/app")
@login_required
def home():
    return render_template("index.html")


# ==========================================
# REGISTER
# ==========================================

@app.route("/register", methods=["GET", "POST"])
@rate_limit(5, 3600)
def register():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":
        try:
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            birthday = request.form.get("birthday", "").strip()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not name or not email or not birthday:
                flash("Please fill in all required fields.")
                return redirect(url_for("register"))

            if len(name) > 100:
                flash("Name is too long.")
                return redirect(url_for("register"))

            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                flash("Enter a valid email address.")
                return redirect(url_for("register"))

            try:
                birth_date = datetime.strptime(birthday, "%Y-%m-%d")
                if birth_date.date() > datetime.today().date():
                    flash("Birthday cannot be in the future.")
                    return redirect(url_for("register"))
            except ValueError:
                flash("Please enter a valid birthday.")
                return redirect(url_for("register"))

            if not valid_password(password):
                flash(
                    "Password must contain 8+ characters, "
                    "uppercase, lowercase, number and special character."
                )
                return redirect(url_for("register"))

            if password != confirm_password:
                flash("Passwords do not match.")
                return redirect(url_for("register"))

            existing_email = User.query.filter_by(email=email).first()
            if existing_email:
                flash(
                    "An account with this email already exists. "
                    "Please log in using your Pearl ID or email."
                )
                return redirect(url_for("login"))

            pearl_id = generate_pearl_id(name, birthday)
            existing_id = User.query.filter_by(pearl_id=pearl_id).first()

            if existing_id:
                flash(
                    "This Pearl ID already exists. "
                    "Please contact support."
                )
                return redirect(url_for("register"))

            user = User(
                pearl_id=pearl_id,
                name=name,
                email=email,
                birthday=birth_date.strftime("%d%m")
            )

            user.set_password(password)
            db.session.add(user)
            db.session.commit()

            flash(
                f"Account created successfully! "
                f"Your Pearl ID is {pearl_id}"
            )
            return redirect(url_for("login"))

        except Exception:
            db.session.rollback()
            app.logger.exception("Registration failed")
            flash("Registration failed. Please try again.")
            return redirect(url_for("register"))

    return render_template("register.html")


# ==========================================
# LOGIN
# ==========================================

@app.route("/login", methods=["GET", "POST"])
@rate_limit(10, 60)
def login():
    if current_user.is_authenticated:
        return redirect(url_for("home"))

    if request.method == "POST":
        login_id = request.form.get("login_id", "").strip()
        password = request.form.get("password", "")

        if not login_id or not password:
            flash("Please enter your Login ID and password.")
            return redirect(url_for("login"))

        user = User.query.filter(
            db.or_(
                User.pearl_id == login_id.upper(),
                User.email == login_id.lower()
            )
        ).first()

        if user and user.check_password(password):
            session.clear()
            login_user(user)
            session.permanent = True
            session.pop("csrf_token", None)
            get_csrf_token()
            return redirect(url_for("home"))

        flash("Invalid Pearl ID/email or password.")
        return redirect(url_for("login"))

    return render_template("login.html")


# ==========================================
# LOGOUT
# ==========================================

@app.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.")
    return redirect(url_for("login"))


# ==========================================
# IMAGE VALIDATION
# ==========================================

def validate_image(image_url):
    if not isinstance(image_url, str):
        return False

    match = re.fullmatch(
        r"data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=]+)",
        image_url
    )

    if not match:
        return False

    mime_type, encoded_data = match.groups()
    max_encoded_size = ((MAX_IMAGE_SIZE + 2) // 3) * 4

    if len(encoded_data) > max_encoded_size:
        return False

    if mime_type not in ALLOWED_MIME_TYPES:
        return False

    try:
        image_data = base64.b64decode(encoded_data, validate=True)
    except Exception:
        return False

    if not image_data or len(image_data) > MAX_IMAGE_SIZE:
        return False

    if mime_type == "image/jpeg":
        return image_data.startswith(b"\xff\xd8\xff")

    if mime_type == "image/png":
        return image_data.startswith(b"\x89PNG\r\n\x1a\n")

    if mime_type == "image/webp":
        return (
            len(image_data) >= 12
            and image_data[:4] == b"RIFF"
            and image_data[8:12] == b"WEBP"
        )

    return False


# ==========================================
# PDF EXTRACTION
# ==========================================

def extract_pdf_text(pdf_data, filename="document.pdf"):
    if not isinstance(pdf_data, str):
        raise ValueError("Invalid PDF data.")

    match = re.fullmatch(
        r"data:application/pdf;base64,([A-Za-z0-9+/=]+)",
        pdf_data.strip(),
        re.IGNORECASE
    )

    if not match:
        raise ValueError("Invalid PDF upload format.")

    encoded_data = match.group(1)
    max_encoded_size = ((MAX_PDF_SIZE + 2) // 3) * 4

    if len(encoded_data) > max_encoded_size:
        raise ValueError("PDF size exceeds the 8MB limit.")

    try:
        pdf_bytes = base64.b64decode(encoded_data, validate=True)
    except Exception:
        raise ValueError("PDF data is corrupted.")

    if not pdf_bytes:
        raise ValueError("The PDF file is empty.")

    if len(pdf_bytes) > MAX_PDF_SIZE:
        raise ValueError("PDF size exceeds the 8MB limit.")

    header_sample = pdf_bytes[:1024].lstrip(b"\xef\xbb\xbf\x00\t\r\n ")
    if header_sample[:15].lower().startswith((b"<!doctype html", b"<html", b"<head", b"<body")):
        raise ValueError(
            "This file is a webpage, not a PDF. Download the original using the website's Download PDF option."
        )
    if b"%PDF-" not in pdf_bytes[:1024]:
        raise ValueError(
            "This file is not a genuine PDF. Please open the original document and export or download it as PDF."
        )

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes), strict=False)

        if reader.is_encrypted:
            raise ValueError("Password-protected PDFs are not supported.")

        if len(reader.pages) == 0:
            raise ValueError("The PDF has no pages.")

        if len(reader.pages) > MAX_PDF_PAGES:
            raise ValueError(
                f"Maximum {MAX_PDF_PAGES} PDF pages allowed."
            )

        text_parts = []

        for page_number, page in enumerate(reader.pages, start=1):
            page_text = page.extract_text() or ""
            if page_text.strip():
                text_parts.append(
                    f"\n--- Page {page_number} ---\n{page_text}"
                )

        full_text = "\n".join(text_parts).strip()

        if not full_text:
            raise ValueError(
                "No selectable text found. Scanned PDFs need OCR."
            )

        full_text = full_text[:MAX_PDF_TEXT_LENGTH]
        safe_filename = os.path.basename(filename or "document.pdf")

        return (
            f"[PDF Document: {safe_filename}]\n\n"
            f"{full_text}"
        )

    except ValueError:
        raise

    except Exception:
        app.logger.exception("PDF extraction failed")
        raise ValueError(
            "Unable to read this PDF. Please try another PDF file."
        )


# ==========================================
# VALIDATE AND PREPARE MESSAGES
# ==========================================

def prepare_messages(messages):
    if not isinstance(messages, list) or not messages:
        raise ValueError("No messages provided.")

    if len(messages) > MAX_MESSAGES:
        raise ValueError("Conversation is too long.")

    prepared_messages = []

    for message in messages:
        if not isinstance(message, dict):
            raise ValueError("Invalid message format.")

        role = message.get("role")
        if role not in ("user", "assistant"):
            raise ValueError("Invalid message role.")

        content = message.get("content", "")

        if isinstance(content, list):
            if role != "user":
                raise ValueError("Invalid attachment message.")

            normalized_content = []
            image_count = 0
            pdf_count = 0

            for item in content:
                if not isinstance(item, dict):
                    raise ValueError("Invalid content format.")

                item_type = item.get("type")

                if item_type == "text":
                    text_value = item.get("text")
                    if not isinstance(text_value, str):
                        raise ValueError("Invalid text content.")
                    if len(text_value) > MAX_TEXT_LENGTH:
                        raise ValueError("Message text is too long.")

                    normalized_content.append({
                        "type": "text",
                        "text": text_value
                    })

                elif item_type == "image_url":
                    image_url = (
                        item.get("image_url", {}).get("url", "")
                        if isinstance(item.get("image_url"), dict)
                        else ""
                    )

                    if not validate_image(image_url):
                        raise ValueError(
                            "Invalid image. Upload JPG, PNG "
                            "or WEBP under 5 MB."
                        )

                    image_count += 1
                    if image_count > MAX_IMAGES:
                        raise ValueError(
                            "Maximum 3 images allowed per message."
                        )

                    normalized_content.append({
                        "type": "image_url",
                        "image_url": {"url": image_url}
                    })

                elif item_type == "pdf_file":
                    pdf_count += 1
                    if pdf_count > 1:
                        raise ValueError(
                            "Only one PDF is allowed per message."
                        )

                    filename = item.get("filename", "document.pdf")
                    if not isinstance(filename, str):
                        raise ValueError("Invalid PDF filename.")
                    if not filename.lower().endswith(".pdf"):
                        raise ValueError("Please upload a PDF file.")

                    pdf_data = item.get("data", "")
                    extracted_text = extract_pdf_text(pdf_data, filename)

                    normalized_content.append({
                        "type": "text",
                        "text": extracted_text
                    })

                else:
                    raise ValueError("Unsupported content type.")

            prepared_messages.append({
                "role": role,
                "content": normalized_content
            })

        elif isinstance(content, str):
            if len(content) > MAX_TEXT_LENGTH:
                raise ValueError("Message text is too long.")

            prepared_messages.append({
                "role": role,
                "content": content
            })

        else:
            raise ValueError("Invalid message content.")

    return prepared_messages


# ==========================================
# FIRST USER MESSAGE
# ==========================================

def extract_first_user_message(messages):
    for message in messages:
        if not isinstance(message, dict):
            continue

        if message.get("role") != "user":
            continue

        content = message.get("content", "")

        if isinstance(content, str):
            return content.strip() or "New Chat"

        if isinstance(content, list):
            text_parts = [
                item.get("text", "").strip()
                for item in content
                if isinstance(item, dict)
                and item.get("type") == "text"
                and isinstance(item.get("text"), str)
                and item.get("text").strip()
            ]
            return " ".join(text_parts) or "New Chat"

    return "New Chat"


# ==========================================
# CONVERSATION LIST
# ==========================================

@app.route("/api/conversations", methods=["GET"])
@login_required
def get_conversations():
    conversations = (
        Conversation.query
        .filter_by(user_id=current_user.id)
        .order_by(Conversation.is_pinned.desc(), Conversation.created_at.desc())
        .all()
    )

    return jsonify({
        "conversations": [
            {
                "id": conversation.id,
                "title": conversation.title,
                "created_at": conversation.created_at.isoformat(),
                "is_pinned": bool(conversation.is_pinned)
            }
            for conversation in conversations
        ]
    })


# ==========================================
# LOAD CONVERSATION
# ==========================================

@app.route("/api/conversations/<int:conversation_id>", methods=["GET"])
@login_required
def get_conversation(conversation_id):
    conversation = Conversation.query.filter_by(
        id=conversation_id,
        user_id=current_user.id
    ).first()

    if not conversation:
        return jsonify({"error": "Conversation not found."}), 404

    messages = []

    for message in conversation.messages:
        try:
            content = json.loads(message.content)
        except (ValueError, TypeError):
            content = message.content

        messages.append({
            "role": message.role,
            "content": content
        })

    return jsonify({
        "id": conversation.id,
        "title": conversation.title,
        "is_pinned": bool(conversation.is_pinned),
        "messages": messages
    })


# ==========================================
# SHARE CONVERSATION
# ==========================================

@app.route("/api/conversations/<int:conversation_id>/share", methods=["POST"])
@login_required
@rate_limit(20, 60, key_builder=lambda: current_user.id)
def create_conversation_share(conversation_id):
    conversation = Conversation.query.filter_by(
        id=conversation_id,
        user_id=current_user.id
    ).first()
    if not conversation:
        return jsonify({"error": "Conversation not found."}), 404

    if not conversation.messages:
        return jsonify({"error": "Add at least one message before sharing this conversation."}), 400

    share = ShareLink.query.filter_by(
        conversation_id=conversation.id,
        is_active=True
    ).first()
    if share is None:
        share = ShareLink(
            conversation_id=conversation.id,
            token=secrets.token_urlsafe(32),
            is_active=True
        )
        db.session.add(share)
        db.session.commit()

    return jsonify({
        "success": True,
        "share_url": url_for("view_shared_conversation", token=share.token, _external=True)
    })


def _serialize_shared_message(message):
    """Keep the complete stored message payload for the public read-only renderer.

    In particular, do not flatten image attachments or generated-image data URLs
    into placeholder text: shared conversations should render like owner chats.
    """
    try:
        content = json.loads(message.content)
    except (ValueError, TypeError):
        content = message.content

    result = {"role": message.role, "text": "", "images": [], "pdf": None,
              "generatedImage": None, "provider": None, "model": None, "service": None}

    if message.role == "user" and isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                if isinstance(item, str):
                    result["text"] += ("\n\n" if result["text"] else "") + item
                continue
            item_type = item.get("type")
            if item_type == "text" and isinstance(item.get("text"), str):
                result["text"] += ("\n\n" if result["text"] else "") + item["text"]
            elif item_type == "image_url":
                image_info = item.get("image_url") or {}
                image_url = image_info.get("url") if isinstance(image_info, dict) else None
                if isinstance(image_url, str) and image_url:
                    result["images"].append(image_url)
            elif item_type in {"input_image", "image"}:
                image_url = item.get("url") or item.get("data")
                if isinstance(image_url, str) and image_url:
                    result["images"].append(image_url)
            elif item_type == "pdf_file":
                result["pdf"] = {"filename": item.get("filename") or "Attached PDF"}
    elif isinstance(content, dict):
        result["text"] = str(content.get("text") or "")
        result["generatedImage"] = content.get("generatedImage") or content.get("image")
        result["imageSource"] = content.get("imageSource")
        result["imageSourceUrl"] = content.get("imageSourceUrl")
        result["provider"] = content.get("provider")
        result["model"] = content.get("model")
        result["service"] = content.get("service")
        # Preserve image URLs embedded in any supported structured assistant payload.
        for key in ("images", "image_urls"):
            values = content.get(key)
            if isinstance(values, list):
                result["images"].extend(v for v in values if isinstance(v, str) and v)
    else:
        result["text"] = str(content or "")

    return result


@app.route("/share/<token>", methods=["GET"])
def view_shared_conversation(token):
    share = ShareLink.query.filter_by(token=token, is_active=True).first()
    if not share:
        return render_template("shared_not_found.html"), 404

    conversation = db.session.get(Conversation, share.conversation_id)
    if not conversation:
        return render_template("shared_not_found.html"), 404

    messages = [_serialize_shared_message(message) for message in conversation.messages]
    response = render_template(
        "shared_chat.html",
        title=conversation.title,
        messages=messages,
        created_at=share.created_at
    )
    # A public link should not be indexed or cached by shared browser sessions.
    from flask import make_response
    result = make_response(response)
    result.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    result.headers["Cache-Control"] = "no-store"
    return result


# ==========================================
# DELETE CONVERSATION
# ==========================================

@app.route("/api/conversations/<int:conversation_id>", methods=["DELETE"])
@login_required
def delete_conversation(conversation_id):
    conversation = Conversation.query.filter_by(
        id=conversation_id,
        user_id=current_user.id
    ).first()

    if not conversation:
        return jsonify({"error": "Conversation not found."}), 404

    db.session.delete(conversation)
    db.session.commit()

    return jsonify({"success": True})


@app.route("/api/conversations/<int:conversation_id>/rename", methods=["PATCH"])
@login_required
def rename_conversation(conversation_id):
    data = request.get_json(silent=True) or {}
    title = data.get("title")
    if not isinstance(title, str):
        return jsonify({"error": "Enter a valid conversation title."}), 400
    title = " ".join(title.split())
    if not 1 <= len(title) <= 120:
        return jsonify({"error": "Title must be between 1 and 120 characters."}), 400
    conversation = Conversation.query.filter_by(id=conversation_id, user_id=current_user.id).first()
    if not conversation:
        return jsonify({"error": "Conversation not found."}), 404
    conversation.title = title
    db.session.commit()
    return jsonify({"success": True, "title": conversation.title})


# ==========================================
# ACCOUNT SYNC (PROFILE + APPEARANCE PREFERENCES)
# ==========================================

@app.route("/api/account/me", methods=["GET"])
@login_required
def get_account_data():
    """Return account-owned profile and preferences from the shared database."""
    try:
        preferences = json.loads(current_user.preferences_json or "{}")
        if not isinstance(preferences, dict):
            preferences = {}
    except (ValueError, TypeError):
        preferences = {}
    return jsonify({
        "account": {
            "pearl_id": current_user.pearl_id,
            "name": current_user.name,
            "email": current_user.email
        },
        "profile_photo": current_user.profile_photo_data,
        "preferences": preferences
    })


@app.route("/api/account/profile-photo", methods=["PUT", "DELETE"])
@login_required
@rate_limit(12, 60, key_builder=lambda: current_user.id)
def update_account_profile_photo():
    if request.method == "DELETE":
        current_user.profile_photo_data = None
        db.session.commit()
        return jsonify({"success": True, "profile_photo": None})

    data = request.get_json(silent=True) or {}
    image_data = data.get("image")
    if not isinstance(image_data, str) or len(image_data) > 3_000_000:
        return jsonify({"error": "Choose a PNG, JPG or WEBP image smaller than 2 MB."}), 400
    match = re.fullmatch(r"data:(image/(?:png|jpeg|webp));base64,([A-Za-z0-9+/=\s]+)", image_data)
    if not match:
        return jsonify({"error": "Only PNG, JPG and WEBP profile photos are supported."}), 400
    try:
        image_bytes = base64.b64decode("".join(match.group(2).split()), validate=True)
    except (ValueError, TypeError):
        return jsonify({"error": "The selected profile photo is invalid."}), 400
    if not image_bytes or len(image_bytes) > 2 * 1024 * 1024:
        return jsonify({"error": "Profile photo must be smaller than 2 MB."}), 400
    mime = match.group(1)
    valid_signature = (
        (mime == "image/png" and image_bytes.startswith(b"\x89PNG\r\n\x1a\n")) or
        (mime == "image/jpeg" and image_bytes.startswith(b"\xff\xd8\xff")) or
        (mime == "image/webp" and image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP")
    )
    if not valid_signature:
        return jsonify({"error": "The file content does not match its image type."}), 400
    current_user.profile_photo_data = image_data
    db.session.commit()
    return jsonify({"success": True, "profile_photo": current_user.profile_photo_data})


@app.route("/api/account/preferences", methods=["PUT"])
@login_required
@rate_limit(60, 60, key_builder=lambda: current_user.id)
def save_account_preferences():
    data = request.get_json(silent=True) or {}
    allowed = {
        "theme": {"dark", "light"},
        "accent": {"#8b5cf6", "#3b82f6", "#06b6d4"},
        "chatBg": {"#17212d", "#202638"},
        "fontSize": {"medium", "large"},
        "fontStyle": {"hunter", "grayson"},
        "animations": {"on", "off"}
    }
    clean = {}
    for key, choices in allowed.items():
        value = data.get(key)
        if value is not None:
            if key == "accent" or key == "chatBg":
                value = str(value).lower()
            if value not in choices:
                return jsonify({"error": f"Invalid preference: {key}."}), 400
            clean[key] = value
    try:
        existing = json.loads(current_user.preferences_json or "{}")
        if not isinstance(existing, dict):
            existing = {}
    except (ValueError, TypeError):
        existing = {}
    existing.update(clean)
    current_user.preferences_json = json.dumps(existing, ensure_ascii=False)
    db.session.commit()
    return jsonify({"success": True, "preferences": existing})


# ==========================================
# ACCOUNT SETTINGS
# ==========================================

@app.route("/api/settings/profile", methods=["PATCH"])
@login_required
def update_profile_settings():
    data = request.get_json(silent=True) or {}
    name = data.get("name", "")
    if not isinstance(name, str):
        return jsonify({"error": "Enter a valid full name."}), 400
    name = " ".join(name.split())
    if not 2 <= len(name) <= 100:
        return jsonify({"error": "Full name must be between 2 and 100 characters."}), 400
    current_user.name = name
    db.session.commit()
    return jsonify({"success": True, "name": current_user.name})


@app.route("/api/settings/password", methods=["POST"])
@login_required
def change_account_password():
    data = request.get_json(silent=True) or {}
    current_password = data.get("current_password", "")
    new_password = data.get("new_password", "")
    confirm_password = data.get("confirm_password", "")
    if not current_user.check_password(current_password):
        return jsonify({"error": "Current password is incorrect."}), 400
    if not valid_password(new_password):
        return jsonify({"error": "New password must be at least 8 characters and include uppercase, lowercase, number and symbol."}), 400
    if new_password != confirm_password:
        return jsonify({"error": "New passwords do not match."}), 400
    current_user.set_password(new_password)
    db.session.commit()
    return jsonify({"success": True, "message": "Password changed successfully."})


@app.route("/api/settings/delete-account", methods=["POST"])
@login_required
def delete_account():
    data = request.get_json(silent=True) or {}
    password = data.get("current_password", "")
    confirmation = data.get("confirmation", "")
    if not current_user.check_password(password):
        return jsonify({"error": "Current password is incorrect."}), 400
    if confirmation != "DELETE":
        return jsonify({"error": "Type DELETE exactly to confirm account deletion."}), 400

    user_id = current_user.id
    # Remove dependent quota rows explicitly; conversations/messages are
    # removed by the User relationship's delete-orphan cascade.
    ImageGenerationQuota.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    db.session.delete(current_user._get_current_object())
    db.session.commit()
    logout_user()
    session.clear()
    return jsonify({"success": True, "redirect": url_for("login")})


@app.route("/api/conversations", methods=["DELETE"])
@login_required
def delete_all_conversations():
    conversations = Conversation.query.filter_by(user_id=current_user.id).all()
    for conversation in conversations:
        db.session.delete(conversation)
    db.session.commit()
    return jsonify({"success": True, "deleted": len(conversations)})


# ==========================================
# PIN / UNPIN CONVERSATION
# ==========================================

@app.route("/api/conversations/<int:conversation_id>/pin", methods=["PATCH"])
@login_required
def toggle_conversation_pin(conversation_id):
    data = request.get_json(silent=True) or {}
    pinned = data.get("is_pinned")
    if not isinstance(pinned, bool):
        return jsonify({"error": "is_pinned must be true or false."}), 400

    conversation = Conversation.query.filter_by(
        id=conversation_id,
        user_id=current_user.id
    ).first()
    if not conversation:
        return jsonify({"error": "Conversation not found."}), 404

    conversation.is_pinned = pinned
    db.session.commit()
    return jsonify({"success": True, "is_pinned": bool(conversation.is_pinned)})


# ==========================================
# AI IMAGE INTENT DETECTION
# ==========================================

@app.route("/detect-intent", methods=["POST"])
@login_required
@rate_limit(
    30,
    60,
    key_builder=lambda: f"{current_user.get_id()}:{request.remote_addr}"
)
def detect_image_intent():
    data = request.get_json(silent=True) or {}

    message = data.get("message", "")
    has_uploaded_image = data.get("has_uploaded_image", False)

    if not isinstance(message, str):
        return jsonify({"intent": "chat", "prompt": ""}), 400

    if len(message) > 2000:
        return jsonify({
            "intent": "chat",
            "prompt": message[:2000]
        }), 400

    if not isinstance(has_uploaded_image, bool):
        has_uploaded_image = False

    try:
        result = detect_intent(message, has_uploaded_image)

        if not isinstance(result, dict):
            raise ValueError("Invalid intent response.")

        intent = result.get("intent", "chat")
        prompt = result.get("prompt", message)

        if intent not in ("chat", "generate", "edit"):
            intent = "chat"

        if not isinstance(prompt, str) or not prompt.strip():
            prompt = message

        if intent == "edit" and not has_uploaded_image:
            intent = "chat"

        return jsonify({
            "intent": intent,
            "prompt": prompt[:2000]
        })

    except Exception:
        app.logger.exception("AI intent detection failed")
        return jsonify({
            "intent": "chat",
            "prompt": message
        })


# ==========================================
# CHAT API
# ==========================================

@app.route("/chat", methods=["POST"])
@login_required
@rate_limit(30, 60, key_builder=lambda: f"{current_user.get_id()}:{request.remote_addr}")
def chat():
    try:
        data = request.get_json(silent=True) or {}
        messages = data.get("messages", [])
        conversation_id = data.get("conversation_id")

        if not isinstance(messages, list) or not messages:
            return jsonify({"reply": "Please enter a message."}), 400

        prepared_messages = prepare_messages(messages)
        conversation = None

        if conversation_id is not None:
            try:
                conversation_id = int(conversation_id)
            except (TypeError, ValueError):
                return jsonify({"reply": "Invalid conversation ID."}), 400

            conversation = Conversation.query.filter_by(
                id=conversation_id,
                user_id=current_user.id
            ).first()

            if not conversation:
                return jsonify({"reply": "Conversation not found."}), 404

        title = None
        if conversation is None:
            first_message = extract_first_user_message(prepared_messages)
            try:
                title = make_conversation_title(first_message)
            except Exception as title_error:
                app.logger.exception("AI conversation title generation failed")
                return jsonify({
                    "reply": str(title_error) or "Pearl AI could not generate a conversation title. Please retry."
                }), 503

        reply, provider_info = get_response_with_metadata(prepared_messages)

        if not isinstance(reply, str):
            reply = str(reply)

        if not reply.strip():
            raise ValueError("AI returned an empty response.")

        if conversation is None:
            conversation = Conversation(
                user_id=current_user.id,
                title=title
            )
            db.session.add(conversation)
            db.session.flush()

        # The browser sends the full context window. For a retry, the context
        # intentionally ends at the original user question; replace only the
        # later stored messages after verifying that the supplied prefix matches.
        stored_messages = Message.query.filter_by(
            conversation_id=conversation.id
        ).order_by(Message.id.asc()).all()
        existing_count = len(stored_messages)
        is_retry = bool(data.get("retry"))
        replace_from_index = data.get("replace_from_index")

        if replace_from_index is not None:
            try:
                replace_from_index = int(replace_from_index)
            except (TypeError, ValueError):
                raise ValueError("Invalid edit position. Please refresh this chat.")
            if not is_retry or replace_from_index < 0 or replace_from_index > len(prepared_messages):
                raise ValueError("Invalid edit request. Please try again.")
            if existing_count < replace_from_index:
                raise ValueError("Conversation history is out of sync. Refresh this chat and try again.")
            for index, expected in enumerate(prepared_messages[:replace_from_index]):
                stored = stored_messages[index]
                try:
                    stored_content = json.loads(stored.content)
                except (TypeError, ValueError):
                    stored_content = stored.content
                if stored.role == "assistant" and isinstance(stored_content, dict):
                    stored_content = stored_content.get("text", stored_content)
                if stored.role != expected["role"] or stored_content != expected.get("content", ""):
                    raise ValueError("Conversation history is out of sync. Refresh this chat and try again.")
            for stale_message in stored_messages[replace_from_index:]:
                db.session.delete(stale_message)
            existing_count = replace_from_index

        elif is_retry and existing_count >= len(prepared_messages):
            for index, expected in enumerate(prepared_messages):
                stored = stored_messages[index]
                try:
                    stored_content = json.loads(stored.content)
                except (TypeError, ValueError):
                    stored_content = stored.content

                if stored.role == "assistant" and isinstance(stored_content, dict):
                    stored_content = stored_content.get("text", stored_content)

                if stored.role != expected["role"] or stored_content != expected.get("content", ""):
                    raise ValueError(
                        "Conversation history is out of sync. Refresh this chat and try again."
                    )

            # The matching prefix is intact. Remove only the old answer and any
            # later turns so the regenerated answer replaces the old one.
            for stale_message in stored_messages[len(prepared_messages):]:
                db.session.delete(stale_message)
            existing_count = len(prepared_messages)

        elif existing_count > len(prepared_messages):
            raise ValueError(
                "Conversation history is out of sync. Refresh this chat and try again."
            )

        new_messages = prepared_messages[existing_count:]
        for message in new_messages:
            db.session.add(
                Message(
                    conversation_id=conversation.id,
                    role=message["role"],
                    content=json.dumps(
                        message.get("content", ""),
                        ensure_ascii=False
                    )
                )
            )

        db.session.add(
            Message(
                conversation_id=conversation.id,
                role="assistant",
                content=json.dumps({
                    "text": reply,
                    "provider": provider_info.get("provider"),
                    "model": provider_info.get("model"),
                    "service": "chat"
                }, ensure_ascii=False)
            )
        )

        db.session.commit()

        return jsonify({
            "reply": reply,
            "provider": provider_info.get("provider"),
            "model": provider_info.get("model"),
            "service": "chat",
            "conversation_id": conversation.id,
            "title": conversation.title
        })

    except ValueError as error:
        db.session.rollback()
        return jsonify({"reply": str(error)}), 400

    except Exception:
        db.session.rollback()
        app.logger.exception("Chat API error")
        return jsonify({
            "reply": "Pearl AI encountered an error. Please try again."
        }), 500


# ==========================================
# PER-USER CLOUDFLARE DAILY IMAGE QUOTA
# ==========================================

CLOUDFLARE_IMAGES_PER_USER_PER_DAY = 3
IST = ZoneInfo("Asia/Kolkata")

def reserve_cloudflare_image_slot(user_id):
    """Reserve a slot atomically; failed provider calls release the reservation."""
    from sqlalchemy import select
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    quota_date = datetime.now(IST).date()
    values = {"user_id": user_id, "quota_date": quota_date, "successful_count": 0, "pending_count": 0}
    dialect = db.engine.dialect.name
    if dialect == "postgresql":
        stmt = pg_insert(ImageGenerationQuota).values(**values).on_conflict_do_nothing(
            index_elements=["user_id", "quota_date"]
        )
    elif dialect == "sqlite":
        stmt = sqlite_insert(ImageGenerationQuota).values(**values).on_conflict_do_nothing(
            index_elements=["user_id", "quota_date"]
        )
    else:
        row = ImageGenerationQuota.query.filter_by(user_id=user_id, quota_date=quota_date).with_for_update().first()
        if row is None:
            row = ImageGenerationQuota(**values)
            db.session.add(row)
            db.session.flush()
        if row.successful_count + row.pending_count >= CLOUDFLARE_IMAGES_PER_USER_PER_DAY:
            used = row.successful_count
            db.session.rollback()
            return False, used
        row.pending_count += 1
        used = row.successful_count
        db.session.commit()
        return True, used

    db.session.execute(stmt)
    row = db.session.execute(
        select(ImageGenerationQuota)
        .where(ImageGenerationQuota.user_id == user_id, ImageGenerationQuota.quota_date == quota_date)
        .with_for_update()
    ).scalar_one()
    if row.successful_count + row.pending_count >= CLOUDFLARE_IMAGES_PER_USER_PER_DAY:
        used = row.successful_count
        db.session.rollback()
        return False, used
    row.pending_count += 1
    used = row.successful_count
    db.session.commit()
    return True, used

def finish_cloudflare_image_slot(user_id, *, succeeded):
    quota_date = datetime.now(IST).date()
    row = ImageGenerationQuota.query.filter_by(user_id=user_id, quota_date=quota_date).with_for_update().first()
    if row is None:
        db.session.rollback()
        return
    row.pending_count = max(0, row.pending_count - 1)
    if succeeded:
        row.successful_count += 1
    db.session.commit()


# ==========================================
# CLOUDFLARE FLUX.2 KLEIN 9B
# IMAGE GENERATION AND EDITING
# ==========================================

CLOUDFLARE_MODEL = "@cf/black-forest-labs/flux-2-klein-9b"


def prepare_cloudflare_image(image_data):
    """Validate, decode and resize an uploaded image for FLUX.2."""
    if not validate_image(image_data):
        raise ValueError(
            "Invalid image. Upload JPG, PNG or WEBP under 5 MB."
        )

    encoded = image_data.split(",", 1)[1]
    raw_image = base64.b64decode(encoded)

    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw_image)) as img:
            img.load()
            img.thumbnail((511, 511))

            output = io.BytesIO()
            img.convert("RGB").save(output, format="PNG")

            return output.getvalue()

    except ImportError:
        raise ValueError(
            "Image editing requires Pillow. Install it using: pip install Pillow"
        )

    except Exception:
        raise ValueError(
            "Unable to process this image. Please upload another image."
        )


@app.route("/generate-image", methods=["POST"])
@login_required
@rate_limit(
    5,
    60,
    key_builder=lambda: f"{current_user.get_id()}:{request.remote_addr}"
)
def generate_image():
    data = request.get_json(silent=True) or {}
    prompt = data.get("prompt", "")

    if not isinstance(prompt, str) or not prompt.strip():
        return jsonify({
            "error": "Enter a description for the image."
        }), 400

    prompt = prompt.strip()[:2000]

    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
    api_token = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()

    if not account_id or not api_token:
        return jsonify({
            "error": (
                "Cloudflare settings are missing. Add "
                "CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN "
                "to your .env file."
            )
        }), 500

    uploaded_image = data.get("image") or data.get("image_url")

    endpoint = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{account_id}/ai/run/{CLOUDFLARE_MODEL}"
    )

    fields = {
        "prompt": (None, prompt),
        "width": (None, "1024"),
        "height": (None, "1024"),
    }

    if uploaded_image:
        try:
            image_bytes = prepare_cloudflare_image(uploaded_image)
            fields["input_image_0"] = (
                "reference.png",
                image_bytes,
                "image/png"
            )
        except ValueError as error:
            return jsonify({"error": str(error)}), 400

    response = None
    quota_reserved = False

    try:
        allowed, used = reserve_cloudflare_image_slot(current_user.id)
        if not allowed:
            return jsonify({
                "error": "You have reached your daily limit of 3 image generations. Your limit resets at midnight India time (IST).",
                "quota_limit": CLOUDFLARE_IMAGES_PER_USER_PER_DAY,
                "quota_used": used,
                "quota_remaining": 0
            }), 429
        quota_reserved = True

        # FLUX.2 Klein expects multipart/form-data (requests' ``files`` argument
        # supplies the required boundary automatically). Its documented output
        # is a Base64 image in the JSON response, but handle image/* responses too
        # so a proxy/API response-format change is diagnosed rather than misread.
        response = requests.post(
            endpoint,
            headers={"Authorization": f"Bearer {api_token}"},
            files=fields,
            timeout=180
        )

        content_type = (response.headers.get("Content-Type") or "").lower()
        response.raise_for_status()

        if content_type.startswith("image/"):
            image_bytes = response.content
            image_mime = content_type.split(";", 1)[0].strip()
        else:
            try:
                payload = response.json()
            except ValueError as parse_error:
                preview = (response.text or "")[:240].replace("\n", " ")
                app.logger.error(
                    "Cloudflare returned non-JSON response: status=%s content_type=%s body=%r",
                    response.status_code, content_type, preview
                )
                raise ValueError(
                    "Cloudflare did not return JSON image data. Check the API response and model access."
                ) from parse_error

            if not isinstance(payload, dict):
                raise ValueError("Cloudflare returned an unexpected response structure.")

            if payload.get("success") is False:
                errors = payload.get("errors", [])
                message = (
                    errors[0].get("message", "Cloudflare request failed.")
                    if errors and isinstance(errors[0], dict)
                    else "Cloudflare request failed."
                )
                app.logger.error("Cloudflare API reported an error: %s", str(message)[:300])
                finish_cloudflare_image_slot(current_user.id, succeeded=False)
                quota_reserved = False
                return jsonify({"error": str(message)[:300]}), 502

            result = payload.get("result", payload)
            image_base64 = result.get("image") if isinstance(result, dict) else None
            if not isinstance(image_base64, str) or not image_base64.strip():
                app.logger.error(
                    "Cloudflare response missing result.image: status=%s content_type=%s keys=%s",
                    response.status_code, content_type,
                    list(result.keys()) if isinstance(result, dict) else type(result).__name__
                )
                raise ValueError("Cloudflare response did not contain the expected Base64 image field.")

            # Accept both plain Base64 and data:image/...;base64,... responses.
            encoded_image = image_base64.strip()
            if encoded_image.startswith("data:"):
                header, separator, encoded_image = encoded_image.partition(",")
                if not separator or ";base64" not in header.lower():
                    raise ValueError("Cloudflare returned an invalid image data URL.")
                image_mime = header[5:].split(";", 1)[0].lower()
            else:
                image_mime = "image/png"
            try:
                image_bytes = base64.b64decode("".join(encoded_image.split()), validate=True)
            except (ValueError, TypeError) as decode_error:
                raise ValueError("Cloudflare returned malformed Base64 image data.") from decode_error

        # Validate the actual bytes and derive the MIME type from the file header.
        if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            image_mime = "image/png"
        elif image_bytes.startswith(b"\xff\xd8\xff"):
            image_mime = "image/jpeg"
        elif image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP":
            image_mime = "image/webp"
        else:
            app.logger.error(
                "Cloudflare response was not a supported image: status=%s content_type=%s bytes=%s prefix=%r",
                response.status_code, content_type, len(image_bytes), image_bytes[:24]
            )
            raise ValueError("Cloudflare returned data that is not a valid PNG, JPEG or WEBP image.")

        image_data_url = f"data:{image_mime};base64,{base64.b64encode(image_bytes).decode('ascii')}"
        conversation_id = data.get("conversation_id")
        user_message = str(data.get("user_message") or prompt).strip()[:4000]
        conversation = None

        if conversation_id:
            try:
                conversation = Conversation.query.filter_by(
                    id=int(conversation_id),
                    user_id=current_user.id
                ).first()
            except (TypeError, ValueError):
                return jsonify({"error": "Invalid conversation ID."}), 400
            if not conversation:
                return jsonify({"error": "Conversation not found."}), 404

        if conversation is None:
            title = make_conversation_title(user_message)
            conversation = Conversation(
                user_id=current_user.id,
                title=title
            )
            db.session.add(conversation)
            db.session.flush()

        existing_count = Message.query.filter_by(
            conversation_id=conversation.id
        ).count()
        db.session.add(Message(
            conversation_id=conversation.id,
            role="user",
            content=json.dumps(user_message, ensure_ascii=False)
        ))
        db.session.add(Message(
            conversation_id=conversation.id,
            role="assistant",
            content=json.dumps({
                "text": "Here is your generated image.",
                "generatedImage": image_data_url,
                "provider": "cloudflare",
                "model": CLOUDFLARE_MODEL,
                "service": "image_generation"
            }, ensure_ascii=False)
        ))
        db.session.commit()
        finish_cloudflare_image_slot(current_user.id, succeeded=True)
        quota_reserved = False

        return jsonify({
            "image": image_data_url,
            "edited": bool(uploaded_image),
            "conversation_id": conversation.id,
            "title": conversation.title,
            "provider": "cloudflare",
            "model": CLOUDFLARE_MODEL,
            "service": "image_generation"
        })

    except RuntimeError as error:
        if quota_reserved:
            finish_cloudflare_image_slot(current_user.id, succeeded=False)
            quota_reserved = False
        db.session.rollback()
        app.logger.warning("AI title generation failed for image conversation: %s", str(error)[:300])
        return jsonify({"error": str(error) or "Pearl AI could not generate a conversation title. Please retry."}), 503

    except requests.Timeout:
        if quota_reserved:
            finish_cloudflare_image_slot(current_user.id, succeeded=False)
            quota_reserved = False
        app.logger.warning("Cloudflare image request timed out")
        return jsonify({
            "error": "Image generation timed out. Please try again."
        }), 504

    except requests.RequestException as error:
        if quota_reserved:
            finish_cloudflare_image_slot(current_user.id, succeeded=False)
            quota_reserved = False
        app.logger.error(
            "Cloudflare image API request failed: %s",
            error
        )

        detail = (
            "Cloudflare image generation failed. "
            "Check your API token, account and model access."
        )

        try:
            payload = response.json() if response is not None else {}
            errors = payload.get("errors", [])
            if errors and isinstance(errors, list):
                detail = str(errors[0].get("message", detail))[:300]
        except Exception:
            pass

        return jsonify({"error": detail}), 502

    except (ValueError, TypeError) as error:
        if quota_reserved:
            finish_cloudflare_image_slot(current_user.id, succeeded=False)
            quota_reserved = False
        app.logger.error("Invalid Cloudflare image response: %s", error)
        return jsonify({
            "error": str(error)[:300] or "Cloudflare returned an invalid image response."
        }), 502
    except Exception:
        if quota_reserved:
            finish_cloudflare_image_slot(current_user.id, succeeded=False)
        db.session.rollback()
        app.logger.exception("Unexpected Cloudflare image generation error")
        return jsonify({"error": "Image generation failed unexpectedly. Please try again."}), 500


@app.route("/image-proxy", methods=["GET"])
@login_required
def image_proxy():
    """Fetch a validated public image and serve it from this app for the image card."""
    target = request.args.get("url", "").strip()
    try:
        parsed = urlparse(target)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            return jsonify({"error": "Invalid image URL."}), 400

        # Validate every host, including redirect targets, to prevent SSRF.
        upstream = None
        for _ in range(4):
            parsed = urlparse(target)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                return jsonify({"error": "Invalid image URL."}), 400
            addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
            if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
                return jsonify({"error": "Image host is not publicly reachable."}), 400
            upstream = requests.get(
                target,
                headers={"User-Agent": "PearlAI/1.0", "Accept": "image/avif,image/webp,image/png,image/jpeg,image/gif"},
                timeout=15,
                stream=True,
                allow_redirects=False
            )
            if upstream.is_redirect:
                next_url = upstream.headers.get("Location")
                upstream.close()
                if not next_url:
                    return jsonify({"error": "Invalid image redirect."}), 502
                from urllib.parse import urljoin
                target = urljoin(target, next_url)
                continue
            break
        else:
            return jsonify({"error": "Too many image redirects."}), 502
        upstream.raise_for_status()
        content_type = upstream.headers.get("Content-Type", "").split(";", 1)[0].lower()
        if content_type not in {"image/jpeg", "image/png", "image/webp", "image/gif", "image/avif"}:
            upstream.close()
            return jsonify({"error": "The source did not return a supported image."}), 415

        payload = bytearray()
        for chunk in upstream.iter_content(chunk_size=64 * 1024):
            if chunk:
                payload.extend(chunk)
                if len(payload) > 12 * 1024 * 1024:
                    upstream.close()
                    return jsonify({"error": "Image is too large."}), 413
        upstream.close()
        if not payload:
            return jsonify({"error": "The source returned an empty image."}), 502

        from flask import Response
        return Response(bytes(payload), mimetype=content_type, headers={
            "Cache-Control": "public, max-age=3600",
            "X-Content-Type-Options": "nosniff"
        })
    except (requests.RequestException, socket.gaierror, ValueError):
        app.logger.warning("Image proxy could not retrieve source image", exc_info=True)
        return jsonify({"error": "This source image is temporarily unavailable."}), 502


@app.route("/image-search-fallback", methods=["POST"])
@login_required
@rate_limit(10, 60, key_builder=lambda: f"{current_user.get_id()}:{request.remote_addr}")
def image_search_fallback():
    """Find a reusable web image only when AI image generation has failed."""
    data = request.get_json(silent=True) or {}
    prompt = data.get("prompt", "")
    if not isinstance(prompt, str) or not prompt.strip():
        return jsonify({"error": "Enter an image description to search."}), 400

    prompt = prompt.strip()[:2000]
    # Extract the requested subject from natural-language image prompts.
    # Handles forms such as "Create a fan-art portrait of Levi Ackerman
    # from Attack on Titan" without accidentally treating style instructions
    # as part of the character name.
    subject_match = re.search(
        r"\b(?:portrait|image|picture|artwork|photo|illustration|drawing)\s+of\s+(.+?)"
        r"(?=\s+from\s+|[,.!?]|\s+(?:wearing|with|standing|holding|against|in)\b|$)",
        prompt, re.IGNORECASE
    )
    if subject_match:
        subject = subject_match.group(1).strip()
    else:
        subject = re.sub(
            r"^\s*(?:please\s+)?(?:create|generate|draw|show|find)\s+", "", prompt,
            flags=re.IGNORECASE
        ).strip()

    character_match = re.search(r"^(.+?)\s+from\s+(.+)$", subject, re.IGNORECASE)
    if character_match:
        character_name = character_match.group(1).strip()
        series_name = character_match.group(2).strip()
    else:
        character_name = subject
        series_name = ""

    # Remove trailing visual/style clauses if the prompt did not use "portrait of".
    character_name = re.split(
        r"\s+(?:wearing|with|standing|holding|against|in|showing)\b|[,.!?]",
        character_name, maxsplit=1, flags=re.IGNORECASE
    )[0].strip()
    query = character_name[:180]
    required_name_tokens = [
        token.lower() for token in re.findall(r"[a-z0-9]+", character_name)
        if len(token) > 1 and token.lower() not in {"the", "and"}
    ]
    strict_character_match = len(required_name_tokens) >= 2

    try:
        openverse_error = None
        try:
            search_response = requests.get(
                "https://api.openverse.org/v1/images/",
                params={"q": f'"{query}"', "page_size": 50},
                headers={"Accept": "application/json", "User-Agent": "PearlAI/1.0 (image search fallback)"},
                timeout=12
            )
            search_response.raise_for_status()
            search_payload = search_response.json()
            results = search_payload.get("results", []) if isinstance(search_payload, dict) else []
            if not isinstance(results, list):
                results = []
        except (requests.RequestException, ValueError) as search_error:
            openverse_error = search_error
            results = []

        # Prefer the original image URL. Openverse thumbnail proxy URLs can
        # return 424 for some providers, even when the original image is live.
        # Check several candidates so one unavailable image does not break fallback.
        result = None
        image_url = None
        source_url = None
        for candidate in results:
            if not isinstance(candidate, dict):
                continue
            if strict_character_match:
                title_text = str(candidate.get("title") or "").lower()
                tag_values = candidate.get("tags") or []
                tag_text = " ".join(
                    str(tag.get("name") or "") if isinstance(tag, dict) else str(tag)
                    for tag in tag_values
                ).lower()
                indexed_text = f"{title_text} {tag_text}"
                indexed_tokens = set(re.findall(r"[a-z0-9]+", indexed_text))
                # Only accept results whose indexed title/tags explicitly name
                # every part of the requested character. Never fall back to a
                # vaguely related image when exact metadata is unavailable.
                if not all(token in indexed_tokens for token in required_name_tokens):
                    continue
            candidate_url = candidate.get("url")
            candidate_source = candidate.get("foreign_landing_url")
            if (not isinstance(candidate_url, str) or not candidate_url.startswith("https://")
                    or not isinstance(candidate_source, str) or not candidate_source.startswith("https://")):
                continue
            try:
                with requests.get(
                    candidate_url,
                    headers={"User-Agent": "PearlAI/1.0 (image fallback validation)", "Accept": "image/*"},
                    timeout=8,
                    stream=True,
                    allow_redirects=True
                ) as image_response:
                    image_response.raise_for_status()
                    content_type = image_response.headers.get("Content-Type", "").lower()
                    if not content_type.startswith("image/"):
                        continue
                result = candidate
                image_url = candidate_url
                source_url = candidate_source
                break
            except requests.RequestException:
                continue

        # Openverse can temporarily return 429/5xx or have no exact match.
        # Retry with Wikimedia Commons, but still require every character-name
        # token in the file title so an unrelated image is never substituted.
        commons_error = None
        if not result:
            try:
                commons_response = requests.get(
                    "https://commons.wikimedia.org/w/api.php",
                    params={
                        "action": "query",
                        "generator": "search",
                        "gsrsearch": f'intitle:"{query}" filetype:bitmap',
                        "gsrlimit": 40,
                        "gsrnamespace": 6,
                        "prop": "imageinfo",
                        "iiprop": "url",
                        "iiurlwidth": 1400,
                        "format": "json"
                    },
                    headers={"Accept": "application/json", "User-Agent": "PearlAI/1.0 (image search fallback)"},
                    timeout=12
                )
                commons_response.raise_for_status()
                commons_payload = commons_response.json()
                pages = ((commons_payload.get("query") or {}).get("pages") or {})
                for page in pages.values():
                    if not isinstance(page, dict):
                        continue
                    title_text = str(page.get("title") or "").lower()
                    title_tokens = set(re.findall(r"[a-z0-9]+", title_text))
                    if strict_character_match and not all(token in title_tokens for token in required_name_tokens):
                        continue
                    image_info = (page.get("imageinfo") or [{}])[0]
                    candidate_url = image_info.get("thumburl") or image_info.get("url")
                    if not isinstance(candidate_url, str) or not candidate_url.startswith("https://"):
                        continue
                    try:
                        with requests.get(
                            candidate_url,
                            headers={"User-Agent": "PearlAI/1.0 (image fallback validation)", "Accept": "image/*"},
                            timeout=8,
                            stream=True,
                            allow_redirects=True
                        ) as image_response:
                            image_response.raise_for_status()
                            if not image_response.headers.get("Content-Type", "").lower().startswith("image/"):
                                continue
                        result = {
                            "title": page.get("title", ""),
                            "url": candidate_url,
                            "foreign_landing_url": "https://commons.wikimedia.org/wiki/" + quote(str(page.get("title", "")).replace(" ", "_"), safe=""),
                            "provider": "Wikimedia Commons"
                        }
                        image_url = candidate_url
                        source_url = result["foreign_landing_url"]
                        break
                    except requests.RequestException:
                        continue
            except (requests.RequestException, ValueError) as commons_exception:
                commons_error = commons_exception

        if not result:
            if openverse_error and commons_error:
                app.logger.warning("Both Openverse and Wikimedia fallback searches failed: %s / %s",
                                   str(openverse_error)[:180], str(commons_error)[:180])
                return jsonify({"error": "Image search providers are temporarily unavailable. Please try again later."}), 502
            message = (
                f'No image explicitly matching {character_name} was found. '
                'A different or unrelated image was not displayed.'
                if strict_character_match else
                "No currently reachable reusable image matching this request was found."
            )
            return jsonify({"error": message}), 404

        source_name = str(result.get("provider") or result.get("source") or "Openverse").replace("_", " ").strip().title()

        conversation_id = data.get("conversation_id")
        conversation = None
        if conversation_id:
            try:
                conversation = Conversation.query.filter_by(
                    id=int(conversation_id), user_id=current_user.id
                ).first()
            except (TypeError, ValueError):
                return jsonify({"error": "Invalid conversation ID."}), 400
            if not conversation:
                return jsonify({"error": "Conversation not found."}), 404

        user_message = str(data.get("user_message") or prompt).strip()[:4000]
        if conversation is None:
            conversation = Conversation(user_id=current_user.id, title=make_conversation_title(user_message))
            db.session.add(conversation)
            db.session.flush()

        db.session.add(Message(
            conversation_id=conversation.id, role="user",
            content=json.dumps(user_message, ensure_ascii=False)
        ))
        # Serve the remote image through PEARL AI so browser hotlink/CORS
        # restrictions do not prevent it from appearing inside the existing card.
        card_image_url = "/image-proxy?url=" + quote(image_url, safe="")
        db.session.add(Message(
            conversation_id=conversation.id, role="assistant",
            content=json.dumps({
                "text": "Here is an image result.",
                "generatedImage": card_image_url,
                "imageSource": source_name,
                "imageSourceUrl": source_url,
                "service": "image_search_fallback"
            }, ensure_ascii=False)
        ))
        db.session.commit()
        return jsonify({
            "image": card_image_url,
            "image_source": source_name,
            "image_source_url": source_url,
            "conversation_id": conversation.id,
            "title": conversation.title,
            "service": "image_search_fallback"
        })
    except requests.RequestException as error:
        app.logger.warning("Openverse image fallback search failed: %s", str(error)[:250])
        return jsonify({"error": "Image search is temporarily unavailable."}), 502
    except (ValueError, TypeError) as error:
        app.logger.warning("Invalid Openverse fallback response: %s", str(error)[:250])
        return jsonify({"error": "Image search returned an invalid result."}), 502
    except Exception:
        db.session.rollback()
        app.logger.exception("Unexpected image-search fallback error")
        return jsonify({"error": "Image search failed unexpectedly."}), 500


# ==========================================
# PHOTOROOM SANDBOX IMAGE EDITING
# ==========================================

@app.route("/edit-image", methods=["POST"])
@login_required
@rate_limit(
    10,
    60,
    key_builder=lambda: f"{current_user.get_id()}:{request.remote_addr}"
)
def edit_image_photoroom():
    data = request.get_json(silent=True) or {}
    image_data = data.get("image")
    prompt = str(data.get("prompt") or "").strip()[:2000]
    operation = str(data.get("operation") or "describe_change").strip().lower()

    if not validate_image(image_data):
        return jsonify({"error": "Upload a valid JPG, PNG or WEBP image under 5 MB."}), 400

    api_key = os.getenv("PHOTOROOM_API_KEY", "").strip()
    if not api_key:
        return jsonify({
            "error": "Photoroom Sandbox key is missing. Add PHOTOROOM_API_KEY to your .env file."
        }), 503
    if not api_key.startswith("sandbox_"):
        return jsonify({
            "error": "Only a Photoroom Sandbox key is allowed here. Live keys are blocked to prevent paid API usage."
        }), 403

    if operation not in ("remove_background", "describe_change"):
        operation = "describe_change"
    if operation == "describe_change" and not prompt:
        return jsonify({"error": "Describe how you want to edit the uploaded image."}), 400

    try:
        header, encoded = image_data.split(",", 1)
        raw = base64.b64decode(encoded, validate=True)
        mime = header[5:].split(";", 1)[0].lower()
        extension = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}.get(mime)
        if not extension:
            return jsonify({"error": "Unsupported image format."}), 400

        files = {
            "imageFile": (f"upload.{extension}", raw, mime)
        }
        form_data = {}
        if operation == "remove_background":
            form_data["removeBackground"] = "true"
        else:
            form_data["describeAnyChange.mode"] = "ai.auto"
            form_data["describeAnyChange.prompt"] = prompt
            # Preserve the source image layout unless the requested change requires otherwise.
            form_data["removeBackground"] = "false"

        response = requests.post(
            "https://image-api.photoroom.com/v2/edit",
            headers={
                "x-api-key": api_key,
                "Accept": "image/png, image/jpeg, image/webp, application/json"
            },
            files=files,
            data=form_data,
            timeout=180
        )

        if response.status_code == 429:
            return jsonify({"error": "Photoroom Sandbox rate limit reached. Try again later."}), 429
        if response.status_code == 402:
            return jsonify({"error": "Photoroom Sandbox allowance may be exhausted. No paid request was made."}), 402
        if not response.ok:
            detail = response.text[:400] if response.text else "Photoroom editing failed."
            return jsonify({"error": f"Photoroom error ({response.status_code}): {detail}"}), 502

        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
        if content_type not in ("image/png", "image/jpeg", "image/webp") or not response.content:
            return jsonify({"error": "Photoroom returned an unsupported or empty image."}), 502

        output_b64 = base64.b64encode(response.content).decode("ascii")
        output_data_url = f"data:{content_type};base64,{output_b64}"

        conversation_id = data.get("conversation_id")
        user_message = str(data.get("user_message") or prompt or "Remove image background").strip()[:4000]
        conversation = None
        if conversation_id:
            try:
                conversation = Conversation.query.filter_by(
                    id=int(conversation_id),
                    user_id=current_user.id
                ).first()
            except (TypeError, ValueError):
                return jsonify({"error": "Invalid conversation ID."}), 400
            if not conversation:
                return jsonify({"error": "Conversation not found."}), 404

        if conversation is None:
            title = make_conversation_title(user_message)
            conversation = Conversation(
                user_id=current_user.id,
                title=title
            )
            db.session.add(conversation)
            db.session.flush()

        # Store the source image and edited result in the same database conversation.
        db.session.add(Message(
            conversation_id=conversation.id,
            role="user",
            content=json.dumps([
                {"type": "text", "text": user_message},
                {"type": "image_url", "image_url": {"url": image_data}}
            ], ensure_ascii=False)
        ))
        assistant_text = (
            "Here is your image with the background removed."
            if operation == "remove_background"
            else "Here is your edited image."
        )
        db.session.add(Message(
            conversation_id=conversation.id,
            role="assistant",
            content=json.dumps({
                "text": assistant_text,
                "generatedImage": output_data_url,
                "provider": "photoroom_sandbox",
                "model": "Photoroom Image Editing API",
                "service": "image_editing"
            }, ensure_ascii=False)
        ))
        db.session.commit()

        return jsonify({
            "image": output_data_url,
            "conversation_id": conversation.id,
            "title": conversation.title,
            "operation": operation,
            "provider": "photoroom_sandbox",
            "model": "Photoroom Image Editing API",
            "service": "image_editing"
        })

    except RuntimeError as error:
        db.session.rollback()
        app.logger.warning("AI title generation failed for edited-image conversation: %s", str(error)[:300])
        return jsonify({"error": str(error) or "Pearl AI could not generate a conversation title. Please retry."}), 503
    except requests.Timeout:
        return jsonify({"error": "Photoroom request timed out. Please try again."}), 504
    except requests.RequestException:
        app.logger.exception("Photoroom API request failed")
        return jsonify({"error": "Could not connect to Photoroom Sandbox."}), 502
    except (ValueError, TypeError) as error:
        db.session.rollback()
        return jsonify({"error": str(error)}), 400
    except Exception:
        db.session.rollback()
        app.logger.exception("Photoroom editing failed")
        return jsonify({"error": "Image editing failed. Please try again."}), 500


# ==========================================
# REQUEST TOO LARGE
# ==========================================

@app.errorhandler(413)
def too_large(error):
    return jsonify({
        "reply": "The uploaded request is too large."
    }), 413


# ==========================================
# RUN APPLICATION
# ==========================================

if __name__ == "__main__":
    initialize_database()

    app.run(
        debug=os.getenv("FLASK_DEBUG", "0").lower() in ("1", "true", "yes"),
        host=os.getenv("HOST", "127.0.0.1"),
        port=5000
    )
