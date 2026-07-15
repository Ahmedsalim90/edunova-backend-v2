from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from datetime import datetime
from sqlalchemy import text
from database.db import get_db
from models.models import LiveSession, LiveParticipant, LiveChatMessage, Lecturer, Student, Course
from utils.auth import get_current_user, require_lecturer

router = APIRouter()

class CreateSessionRequest(BaseModel):
    course_id: int
    title: str
    meeting_link: Optional[str] = None

class ChatMessageRequest(BaseModel):
    message: str

def _enrolled_course_ids(user_id, db):
    student = db.query(Student).filter(Student.user_id == user_id).first()
    if not student:
        return []
    rows = db.execute(
        text("SELECT course_id FROM course_enrollment WHERE student_id=:sid"), {"sid": student.id}
    ).fetchall()
    return [r[0] for r in rows]

@router.get("/active", summary="Currently active live sessions visible to the current user")
def get_active_sessions(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    query = db.query(LiveSession).filter(LiveSession.is_active == True)
    if current_user.role == "student":
        course_ids = _enrolled_course_ids(current_user.id, db)
        query = query.filter(LiveSession.course_id.in_(course_ids)) if course_ids else query.filter(False)
    elif current_user.role == "lecturer":
        lecturer = db.query(Lecturer).filter(Lecturer.user_id == current_user.id).first()
        query = query.filter(LiveSession.lecturer_id == lecturer.id if lecturer else -1)
    sessions = query.order_by(LiveSession.started_at.desc()).all()
    return [_fmt_session(s) for s in sessions]

@router.post("/sessions", summary="Start a live session (Lecturer)")
def create_session(payload: CreateSessionRequest, db: Session = Depends(get_db), current_user=Depends(require_lecturer)):
    lecturer = db.query(Lecturer).filter(Lecturer.user_id == current_user.id).first()
    course = db.query(Course).filter(Course.id == payload.course_id).first()
    if not course:
        raise HTTPException(status_code=404, detail="Course not found")
    session = LiveSession(
        course_id=payload.course_id, lecturer_id=lecturer.id if lecturer else None,
        title=payload.title, meeting_link=payload.meeting_link, is_active=True
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return {"message": "Live session started", "session_id": session.id}

@router.put("/sessions/{session_id}/end", summary="End a live session (Lecturer)")
def end_session(session_id: int, db: Session = Depends(get_db), current_user=Depends(require_lecturer)):
    session = db.query(LiveSession).filter(LiveSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    session.is_active = False
    session.ended_at = datetime.utcnow()
    db.commit()
    return {"message": "Session ended"}

@router.get("/sessions/{session_id}", summary="Get live session details")
def get_session(session_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    session = db.query(LiveSession).filter(LiveSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return _fmt_session(session)

@router.post("/sessions/{session_id}/join", summary="Join a live session")
def join_session(session_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    session = db.query(LiveSession).filter(LiveSession.id == session_id).first()
    if not session or not session.is_active:
        raise HTTPException(status_code=404, detail="Session not found or has ended")
    existing = db.query(LiveParticipant).filter(
        LiveParticipant.session_id == session_id, LiveParticipant.user_id == current_user.id,
        LiveParticipant.left_at == None
    ).first()
    if existing:
        return {"message": "Already joined", "participant_id": existing.id}
    participant = LiveParticipant(session_id=session_id, user_id=current_user.id)
    db.add(participant)
    db.commit()
    db.refresh(participant)
    return {"message": "Joined session", "participant_id": participant.id, "meeting_link": session.meeting_link}

@router.post("/sessions/{session_id}/leave", summary="Leave a live session")
def leave_session(session_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    participant = db.query(LiveParticipant).filter(
        LiveParticipant.session_id == session_id, LiveParticipant.user_id == current_user.id,
        LiveParticipant.left_at == None
    ).first()
    if participant:
        participant.left_at = datetime.utcnow()
        db.commit()
    return {"message": "Left session"}

@router.get("/sessions/{session_id}/participants", summary="Get participants for a live session")
def get_participants(session_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    participants = db.query(LiveParticipant).filter(LiveParticipant.session_id == session_id).all()
    return [
        {
            "id": p.id, "user_id": p.user_id,
            "full_name": p.user.full_name if p.user else None,
            "joined_at": p.joined_at, "left_at": p.left_at,
            "is_active": p.left_at is None,
        }
        for p in participants
    ]

@router.post("/sessions/{session_id}/chat", summary="Send a chat message in a live session")
def send_chat_message(session_id: int, payload: ChatMessageRequest, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    session = db.query(LiveSession).filter(LiveSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    msg = LiveChatMessage(session_id=session_id, user_id=current_user.id, message=payload.message)
    db.add(msg)
    db.commit()
    db.refresh(msg)
    return {
        "id": msg.id, "user_id": msg.user_id, "full_name": current_user.full_name,
        "message": msg.message, "sent_at": msg.sent_at,
    }

@router.get("/sessions/{session_id}/chat", summary="Get chat history for a live session")
def get_chat_history(session_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    messages = db.query(LiveChatMessage).filter(LiveChatMessage.session_id == session_id).order_by(LiveChatMessage.sent_at).all()
    return [
        {"id": m.id, "user_id": m.user_id, "full_name": m.user.full_name if m.user else None,
         "message": m.message, "sent_at": m.sent_at}
        for m in messages
    ]

def _fmt_session(s: LiveSession):
    return {
        "id": s.id, "course_id": s.course_id, "lecturer_id": s.lecturer_id,
        "title": s.title, "meeting_link": s.meeting_link, "is_active": s.is_active,
        "started_at": s.started_at, "ended_at": s.ended_at,
    }
