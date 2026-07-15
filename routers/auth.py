from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from pydantic import BaseModel, EmailStr
from database.db import get_db
from models.models import User, UserRole
from utils.auth import verify_password, get_password_hash, create_access_token, get_current_user

router = APIRouter()

class RegisterRequest(BaseModel):
    email: EmailStr
    full_name: str
    password: str
    role: UserRole = UserRole.student


def _user_payload(user: User) -> dict:
    """Shared user shape returned nested under 'user' in login/register responses."""
    return {
        "id": user.id,
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "fullName": user.full_name,
        "role": user.role,
        "phone": user.phone,
        "avatar_url": user.avatar_url,
        "avatarUrl": user.avatar_url,
        "is_active": user.is_active,
    }


def _issue_token_response(user: User) -> dict:
    token = create_access_token({"sub": str(user.id), "role": user.role})
    return {
        # Legacy shape (lecturer/admin portals read these top-level fields)
        "access_token": token,
        "token_type": "bearer",
        "role": user.role,
        "user_id": user.id,
        "full_name": user.full_name,
        # New shape (student portal reads data.token / data.user)
        "token": token,
        "user": _user_payload(user),
    }


@router.post("/register", summary="Register a new user")
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(
        email=payload.email,
        full_name=payload.full_name,
        hashed_password=get_password_hash(payload.password),
        role=payload.role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    # Log the new user in immediately — the student portal expects a token back from /register
    return _issue_token_response(user)


@router.post("/login", summary="Login and get access token")
async def login(request: Request, db: Session = Depends(get_db)):
    """
    Accepts EITHER:
      - JSON body: {"email": "...", "password": "..."}   (student portal)
      - x-www-form-urlencoded: username=...&password=...&grant_type=password
        (OAuth2PasswordRequestForm — lecturer/admin portals)
    so every existing frontend keeps working without modification.
    """
    content_type = request.headers.get("content-type", "")
    email = None
    password = None

    if "application/json" in content_type:
        body = await request.json()
        email = body.get("email") or body.get("username")
        password = body.get("password")
    else:
        form = await request.form()
        email = form.get("username") or form.get("email")
        password = form.get("password")

    if not email or not password:
        raise HTTPException(status_code=422, detail="email/username and password are required")

    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    return _issue_token_response(user)


@router.post("/forgot-password", summary="Request a password reset")
def forgot_password(payload: dict, db: Session = Depends(get_db)):
    """
    No email/SMTP integration exists yet, so this can't actually deliver a
    reset link. It intentionally always returns the same generic message
    regardless of whether the email exists, to avoid leaking which emails
    are registered. Wire up real email delivery before relying on this.
    """
    return {"message": "If an account exists for that email, a reset link has been sent."}


@router.post("/logout", summary="Logout current user")
def logout(current_user: User = Depends(get_current_user)):
    # JWT auth is stateless — nothing to invalidate server-side.
    return {"message": "Logged out"}


@router.get("/me", summary="Get current user info")
def me(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "email": current_user.email,
        "full_name": current_user.full_name,
        "role": current_user.role,
        "is_active": current_user.is_active,
        "avatar_url": current_user.avatar_url,
    }
