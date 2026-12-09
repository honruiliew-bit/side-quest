"""Sign-in. People create an account with name, email and password, and sign back in with email and
password. Each email is one account.

Switching between the sample people only works in admin mode: a hidden toggle asks the server for an
admin key, which it hands out whenever DEMO_MODE is on, and every persona switch or demo control
must carry it.

Tokens are HS256 JWTs signed with APP_SECRET.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import User

PERSONAS = [
    # persona, name, email, color
    # The persona keys are internal and stable (user ids, saved sessions, tests). Only names change.
    ("hon", "Honrui", "honrui@sidequest.demo", "#FFC93C"),
    ("maya", "Jessie", "jessie@sidequest.demo", "#9FD3FF"),
    ("dev", "Jerome", "jerome@sidequest.demo", "#B9E5A1"),
    ("priya", "Xiaoyu", "xiaoyu@sidequest.demo", "#FFB3A7"),
    ("leo", "Glenn", "glenn@sidequest.demo", "#D7C4FF"),
    ("ana", "Ashley", "ashley@sidequest.demo", "#FFD58A"),
    ("theo", "Karthik", "karthik@sidequest.demo", "#A8E6DA"),
    ("sam", "Sam", "sam@sidequest.demo", "#F7B6D2"),
    ("jules", "Jaden", "jaden@sidequest.demo", "#C9D7A4"),
    ("noor", "Noor", "noor@sidequest.demo", "#B8C7FF"),
]

# Sidequest staff. Kept apart from PERSONAS so the demo crowd never adds an admin to a quest.
# Profile pictures for some of the sample people. The rest show their initials, as most people do.
AVATARS = {
    "dev": "/avatars/jerome-coffee.jpg",
    "priya": "/avatars/xiaoyu-waterfall.jpg",
    "theo": "/avatars/karthik-snowcamp.jpg",
    "sam": "/avatars/sam-pug.jpg",
}

ADMINS = [("kai", "Kai", "kai@sidequest.demo", "#FF8A5B")]

COLORS = [p[3] for p in PERSONAS]


def ensure_personas(db: Session) -> dict[str, User]:
    out = {}
    for persona, name, email, color in PERSONAS + ADMINS:
        # Stable ids, so a saved session still works after the demo data is reset or a rename.
        u = db.get(User, f"usr_{persona}") or db.scalar(select(User).where(User.email == email))
        if not u:
            u = User(id=f"usr_{persona}", name=name, email=email, color=color, is_demo=True, persona=persona)
            db.add(u)
        u.name, u.email = name, email
        u.avatar_url = AVATARS.get(persona)
        u.is_admin = any(a[0] == persona for a in ADMINS)
        out[persona] = u
    db.flush()
    return out


def issue_token(user: User) -> str:
    payload = {"sub": user.id, "name": user.name, "exp": datetime.now(timezone.utc) + timedelta(days=30)}
    return jwt.encode(payload, settings.app_secret, algorithm="HS256")


def _user_from_header(authorization: str | None, db: Session) -> User | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = jwt.decode(token, settings.app_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return db.get(User, payload.get("sub"))


def optional_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User | None:
    return _user_from_header(authorization, db)


def require_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    user = _user_from_header(authorization, db)
    if not user:
        raise HTTPException(status_code=401, detail="Sign in to do that.")
    return user


GUEST_NAME = "Adventurer"


def create_guest(db: Session) -> User:
    """A first-time visitor. Real enough to chat and draft quests, not enough to pay or host."""
    count = db.query(User).count()
    u = User(name=GUEST_NAME, email="", color=COLORS[count % len(COLORS)], is_guest=True)
    db.add(u)
    db.flush()
    u.email = f"{u.id}@guest.sidequest"  # unique placeholder until they create an account
    db.flush()
    return u


def get_or_create_user(db: Session, name: str, email: str, guest: User | None = None) -> User:
    """By email alone. Only for AI agents holding a spot over MCP: the person still approves on PayPal,
    and can set a password later by creating an account with the same email."""
    email = email.strip().lower()
    u = db.scalar(select(User).where(User.email == email))
    if u and u.is_demo:
        # Sample people (Kai the admin among them) are only reachable through admin mode.
        raise HTTPException(403, "That email belongs to a sample account. Use your own email.")
    if u:
        return u
    clean = name.strip()[:80] or email.split("@")[0]
    if guest is not None and guest.is_guest:
        guest.name, guest.email, guest.is_guest = clean, email, False
        db.flush()
        return guest
    count = db.query(User).count()
    u = User(name=clean, email=email, color=COLORS[count % len(COLORS)])
    db.add(u)
    db.flush()
    return u


# --- Passwords --------------------------------------------------------------------------

PASSWORD_MIN = 8
_ITERATIONS = 240_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _ITERATIONS).hex()
    return f"pbkdf2_sha256${_ITERATIONS}${salt}${digest}"


def check_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        algo, iterations, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        mine = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations)).hex()
    except ValueError:
        return False
    return hmac.compare_digest(mine, digest)


def _clean_email(email: str) -> str:
    email = email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(422, "Enter a valid email address.")
    if email.endswith("@guest.sidequest"):
        raise HTTPException(422, "Enter your own email address.")
    return email


def register(db: Session, name: str, email: str, password: str, guest: User | None = None) -> User:
    """A new account. One per email. A guest keeps their id, so their chats come along."""
    email = _clean_email(email)
    if len(password) < PASSWORD_MIN:
        raise HTTPException(422, f"Use a password of at least {PASSWORD_MIN} characters.")
    clean = name.strip()[:80]
    if not clean:
        raise HTTPException(422, "Enter your name.")
    u = db.scalar(select(User).where(User.email == email))
    if u and u.is_demo:
        raise HTTPException(403, "That email belongs to a sample account. Use your own email.")
    if u and u.password_hash:
        raise HTTPException(409, "There's already an account with that email. Sign in instead.")
    if u:
        # Signed up by an AI agent with just an email: this is them setting a password.
        u.name, u.password_hash = clean, hash_password(password)
        db.flush()
        return u
    if guest is not None and guest.is_guest:
        guest.name, guest.email, guest.is_guest = clean, email, False
        guest.password_hash = hash_password(password)
        db.flush()
        return guest
    count = db.query(User).count()
    u = User(name=clean, email=email, color=COLORS[count % len(COLORS)], password_hash=hash_password(password))
    db.add(u)
    db.flush()
    return u


# Wrong passwords per email in the last 15 minutes. In memory: one server, and a restart only resets the count.
_FAILS: defaultdict[str, deque] = defaultdict(deque)
FAIL_LIMIT, FAIL_WINDOW = 8, 15 * 60


def login(db: Session, email: str, password: str) -> User:
    email = email.strip().lower()
    now = time.monotonic()
    fails = _FAILS[email]
    while fails and now - fails[0] > FAIL_WINDOW:
        fails.popleft()
    if len(fails) >= FAIL_LIMIT:
        raise HTTPException(429, "Too many tries. Wait 15 minutes and try again.")
    u = db.scalar(select(User).where(User.email == email))
    if not u or u.is_demo or not check_password(password, u.password_hash):
        fails.append(now)
        raise HTTPException(401, "That email and password don't match an account.")
    fails.clear()
    return u


def require_account(user: User = Depends(require_user)) -> User:
    """For anything that moves money or is shown to other people."""
    if user.is_guest:
        raise HTTPException(403, "Create an account first. It only takes a minute.")
    return user


# --- Admin mode -------------------------------------------------------------------------

ADMIN_KEY_HOURS = 12


def admin_mode_available() -> bool:
    # No server setting: the hidden footer toggle is the only gate. DEMO_MODE=0 turns it all off.
    return settings.demo_mode


def issue_admin_key() -> str:
    if not admin_mode_available():
        raise HTTPException(403, "Admin mode is turned off on this server.")
    payload = {"adm": True, "exp": datetime.now(timezone.utc) + timedelta(hours=ADMIN_KEY_HOURS)}
    return jwt.encode(payload, settings.app_secret, algorithm="HS256")


def require_admin_mode(x_admin_key: str | None = Header(default=None)) -> None:
    """Persona switching and the demo controls. Off for everyone without a valid admin key."""
    if not admin_mode_available():
        raise HTTPException(403, "Admin mode is turned off on this server.")
    try:
        payload = jwt.decode(x_admin_key or "", settings.app_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(403, "Turn on admin mode to do that.")
    if payload.get("adm") is not True:
        raise HTTPException(403, "Turn on admin mode to do that.")
