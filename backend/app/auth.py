"""Lightweight sign-in. People sign in with name and email and stay that one person.

Switching between the sample people only works in admin mode: the server hands out an admin key
for the passcode in ADMIN_PASSCODE, and every persona switch or demo control must carry it.

Tokens are HS256 JWTs signed with APP_SECRET.
"""

from __future__ import annotations

import hmac
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, Header, HTTPException, Request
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


def get_or_create_user(db: Session, name: str, email: str) -> User:
    email = email.strip().lower()
    u = db.scalar(select(User).where(User.email == email))
    if u and u.is_demo:
        # Sample people (Kai the admin among them) are only reachable through admin mode.
        raise HTTPException(403, "That email belongs to a sample account. Use your own email.")
    if u:
        return u
    count = db.query(User).count()
    u = User(name=name.strip()[:80] or email.split("@")[0], email=email, color=COLORS[count % len(COLORS)])
    db.add(u)
    db.flush()
    return u


# --- Admin mode -------------------------------------------------------------------------

ADMIN_KEY_HOURS = 12
_failures: dict[str, deque] = defaultdict(deque)


def admin_mode_available() -> bool:
    return settings.demo_mode and bool(settings.admin_passcode)


def issue_admin_key(passcode: str, request: Request) -> str:
    if not admin_mode_available():
        raise HTTPException(403, "Admin mode is turned off on this server.")
    ip = request.client.host if request.client else "?"
    now = time.monotonic()
    recent = _failures[ip]
    while recent and now - recent[0] > 600:
        recent.popleft()
    if len(recent) >= 5:
        raise HTTPException(429, "Too many wrong passcodes. Try again in a few minutes.")
    if not hmac.compare_digest(passcode.encode(), settings.admin_passcode.encode()):
        recent.append(now)
        raise HTTPException(403, "Wrong passcode.")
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
