from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from database.db import get_db
from models.models import User
from utils.auth import get_current_user, verify_password, get_password_hash
from utils.cloudinary_upload import upload_image

router = APIRouter()

DEFAULT_NOTIFICATION_PREFS = {
    "email": True, "inapp": True, "sms": False,
    "grades": True, "announcements": True, "assignments": True, "messages": True,
}
DEFAULT_PRIVACY_PREFS = {
    "show_email": False, "show_phone": False, "profile_visible_to": "everyone",
}

class ProfileUpdate(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None

class PasswordUpdate(BaseModel):
    current_password: str
    new_password: str

@router.get("/profile", summary="Get current user's profile")
def get_profile(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id, "email": current_user.email, "full_name": current_user.full_name,
        "phone": current_user.phone, "avatar_url": current_user.avatar_url, "role": current_user.role,
    }

@router.put("/profile", summary="Update current user's profile")
def update_profile(payload: ProfileUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if payload.full_name is not None:
        current_user.full_name = payload.full_name
    if payload.phone is not None:
        current_user.phone = payload.phone
    db.commit()
    return {"message": "Profile updated"}

@router.put("/password", summary="Change current user's password")
def update_password(payload: PasswordUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    current_user.hashed_password = get_password_hash(payload.new_password)
    db.commit()
    return {"message": "Password updated"}

@router.get("/notifications", summary="Get notification preferences")
def get_notification_prefs(current_user: User = Depends(get_current_user)):
    prefs = (current_user.preferences or {}).get("notifications", {})
    return {**DEFAULT_NOTIFICATION_PREFS, **prefs}

@router.put("/notifications", summary="Update notification preferences")
def update_notification_prefs(payload: dict, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prefs = dict(current_user.preferences or {})
    prefs["notifications"] = {**DEFAULT_NOTIFICATION_PREFS, **prefs.get("notifications", {}), **payload}
    current_user.preferences = prefs
    db.commit()
    return {**DEFAULT_NOTIFICATION_PREFS, **prefs["notifications"]}

@router.get("/privacy", summary="Get privacy preferences")
def get_privacy_prefs(current_user: User = Depends(get_current_user)):
    prefs = (current_user.preferences or {}).get("privacy", {})
    return {**DEFAULT_PRIVACY_PREFS, **prefs}

@router.put("/privacy", summary="Update privacy preferences")
def update_privacy_prefs(payload: dict, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    prefs = dict(current_user.preferences or {})
    prefs["privacy"] = {**DEFAULT_PRIVACY_PREFS, **prefs.get("privacy", {}), **payload}
    current_user.preferences = prefs
    db.commit()
    return {**DEFAULT_PRIVACY_PREFS, **prefs["privacy"]}

@router.post("/avatar", summary="Upload profile avatar")
async def upload_avatar(file: UploadFile = File(...), db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    url = await upload_image(file, folder="edunova/avatars")
    current_user.avatar_url = url
    db.commit()
    return {"message": "Avatar uploaded", "avatar_url": url}
