from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from database.db import get_db
from models.models import Announcement, Notification, Student, Lecturer, User, AnnouncementTarget, AnnouncementRead
from utils.auth import require_admin, get_current_user

router = APIRouter()

class AnnouncementCreate(BaseModel):
    title: str
    content: str
    target: AnnouncementTarget = AnnouncementTarget.all
    is_pinned: bool = False

@router.post("/", summary="Create announcement (Admin only)")
def create_announcement(payload: AnnouncementCreate, db: Session = Depends(get_db), admin=Depends(require_admin)):
    ann = Announcement(admin_id=admin.id, title=payload.title, content=payload.content, target=payload.target, is_pinned=payload.is_pinned)
    db.add(ann)
    db.commit()
    db.refresh(ann)

    # Determine who gets notified
    recipients = []
    if payload.target == AnnouncementTarget.all:
        recipients = db.query(User).filter(User.is_active == True).all()
    elif payload.target == AnnouncementTarget.students:
        students = db.query(Student).all()
        recipients = [db.query(User).filter(User.id == s.user_id).first() for s in students]
    elif payload.target == AnnouncementTarget.lecturers:
        lecturers = db.query(Lecturer).all()
        recipients = [db.query(User).filter(User.id == l.user_id).first() for l in lecturers]

    for user in recipients:
        if user:
            notif = Notification(
                user_id=user.id, title=f"Announcement: {payload.title}",
                message=payload.content, notification_type="announcement"
            )
            db.add(notif)
    db.commit()
    return {"message": "Announcement sent", "announcement_id": ann.id, "recipients": len(recipients)}

@router.get("/", summary="Get all announcements (history)")
def get_announcements(db: Session = Depends(get_db), _=Depends(get_current_user)):
    announcements = db.query(Announcement).order_by(Announcement.created_at.desc()).all()
    return [
        {
            "id": a.id, "title": a.title, "content": a.content, "target": a.target,
            "admin_name": a.admin.full_name if a.admin else None, "created_at": a.created_at,
        }
        for a in announcements
    ]

@router.get("/my", summary="Get announcements for current user")
def my_announcements(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    role = current_user.role
    if role == "admin":
        announcements = db.query(Announcement).order_by(Announcement.created_at.desc()).all()
    elif role == "lecturer":
        announcements = db.query(Announcement).filter(
            Announcement.target.in_(["all", "lecturers"])
        ).order_by(Announcement.created_at.desc()).all()
    else:
        announcements = db.query(Announcement).filter(
            Announcement.target.in_(["all", "students"])
        ).order_by(Announcement.created_at.desc()).all()
    return [
        {"id": a.id, "title": a.title, "content": a.content, "target": a.target, "created_at": a.created_at}
        for a in announcements
    ]

def _visible_targets(role):
    if role == "admin":
        return None  # sees everything
    if role == "lecturer":
        return ["all", "lecturers"]
    return ["all", "students"]

@router.get("/pinned", summary="Get pinned announcements visible to the current user")
def get_pinned(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    targets = _visible_targets(current_user.role)
    query = db.query(Announcement).filter(Announcement.is_pinned == True)
    if targets is not None:
        query = query.filter(Announcement.target.in_(targets))
    anns = query.order_by(Announcement.created_at.desc()).all()
    return [{"id": a.id, "title": a.title, "content": a.content, "target": a.target, "created_at": a.created_at} for a in anns]

@router.get("/unread-count", summary="Count of unread announcements visible to the current user")
def get_unread_count(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    targets = _visible_targets(current_user.role)
    query = db.query(Announcement)
    if targets is not None:
        query = query.filter(Announcement.target.in_(targets))
    visible_ids = [a.id for a in query.all()]
    if not visible_ids:
        return {"unread_count": 0}
    read_ids = {r.announcement_id for r in db.query(AnnouncementRead).filter(
        AnnouncementRead.user_id == current_user.id, AnnouncementRead.announcement_id.in_(visible_ids)
    ).all()}
    return {"unread_count": len(set(visible_ids) - read_ids)}

@router.post("/mark-all-read", summary="Mark all visible announcements as read")
def mark_all_read(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    targets = _visible_targets(current_user.role)
    query = db.query(Announcement)
    if targets is not None:
        query = query.filter(Announcement.target.in_(targets))
    visible_ids = [a.id for a in query.all()]
    already_read = {r.announcement_id for r in db.query(AnnouncementRead).filter(
        AnnouncementRead.user_id == current_user.id
    ).all()}
    for aid in visible_ids:
        if aid not in already_read:
            db.add(AnnouncementRead(user_id=current_user.id, announcement_id=aid))
    db.commit()
    return {"message": "All announcements marked as read"}

@router.patch("/{announcement_id}/read", summary="Mark one announcement as read")
def mark_read(announcement_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    existing = db.query(AnnouncementRead).filter(
        AnnouncementRead.user_id == current_user.id, AnnouncementRead.announcement_id == announcement_id
    ).first()
    if not existing:
        db.add(AnnouncementRead(user_id=current_user.id, announcement_id=announcement_id))
        db.commit()
    return {"message": "Marked as read"}

@router.get("/{announcement_id}", summary="Get a single announcement")
def get_announcement(announcement_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    ann = db.query(Announcement).filter(Announcement.id == announcement_id).first()
    if not ann:
        raise HTTPException(status_code=404, detail="Announcement not found")
    is_read = db.query(AnnouncementRead).filter(
        AnnouncementRead.user_id == current_user.id, AnnouncementRead.announcement_id == announcement_id
    ).first() is not None
    return {
        "id": ann.id, "title": ann.title, "content": ann.content, "target": ann.target,
        "is_pinned": ann.is_pinned, "is_read": is_read, "created_at": ann.created_at,
    }

@router.delete("/{announcement_id}", summary="Delete announcement (Admin)")
def delete_announcement(announcement_id: int, db: Session = Depends(get_db), _=Depends(require_admin)):
    ann = db.query(Announcement).filter(Announcement.id == announcement_id).first()
    if not ann:
        raise HTTPException(status_code=404, detail="Announcement not found")
    db.delete(ann)
    db.commit()
    return {"message": "Announcement deleted"}
