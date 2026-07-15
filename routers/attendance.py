from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import List, Optional
from sqlalchemy import text
from database.db import get_db
from models.models import AttendanceRecord, Student, Course, ClassSchedule, Lecturer
from utils.auth import require_student, require_lecturer, get_current_user

router = APIRouter()

def _get_student(current_user, db):
    student = db.query(Student).filter(Student.user_id == current_user.id).first()
    if not student:
        raise HTTPException(status_code=404, detail="Student profile not found")
    return student

@router.get("/summary", summary="Attendance summary across all the student's courses")
def attendance_summary(db: Session = Depends(get_db), current_user=Depends(require_student)):
    student = _get_student(current_user, db)
    rows = db.execute(
        text("""
            SELECT c.id, c.title, ce.attendance_rate
            FROM course_enrollment ce JOIN courses c ON ce.course_id = c.id
            WHERE ce.student_id = :sid
        """), {"sid": student.id}
    ).fetchall()
    total = db.query(AttendanceRecord).filter(AttendanceRecord.student_id == student.id).count()
    present = db.query(AttendanceRecord).filter(
        AttendanceRecord.student_id == student.id, AttendanceRecord.is_present == True
    ).count()
    return {
        "overall_rate": round((present / total * 100), 2) if total else 0,
        "total_sessions": total,
        "present_sessions": present,
        "by_course": [{"course_id": r[0], "title": r[1], "attendance_rate": r[2]} for r in rows],
    }

@router.get("/overall", summary="Single overall attendance percentage")
def attendance_overall(db: Session = Depends(get_db), current_user=Depends(require_student)):
    student = _get_student(current_user, db)
    total = db.query(AttendanceRecord).filter(AttendanceRecord.student_id == student.id).count()
    present = db.query(AttendanceRecord).filter(
        AttendanceRecord.student_id == student.id, AttendanceRecord.is_present == True
    ).count()
    return {"overall_rate": round((present / total * 100), 2) if total else 0}

@router.get("/course/{course_id}", summary="Attendance records for one course")
def attendance_by_course(course_id: int, db: Session = Depends(get_db), current_user=Depends(require_student)):
    student = _get_student(current_user, db)
    records = db.query(AttendanceRecord).filter(
        AttendanceRecord.student_id == student.id, AttendanceRecord.course_id == course_id
    ).order_by(AttendanceRecord.date.desc()).all()
    return [_fmt(r) for r in records]

@router.get("/history", summary="Paginated attendance history for the student")
def attendance_history(
    limit: int = 20, offset: int = 0,
    db: Session = Depends(get_db), current_user=Depends(require_student)
):
    student = _get_student(current_user, db)
    records = db.query(AttendanceRecord).filter(
        AttendanceRecord.student_id == student.id
    ).order_by(AttendanceRecord.date.desc()).offset(offset).limit(limit).all()
    return [_fmt(r) for r in records]

@router.post("/{record_id}/justify", summary="Submit a justification for an absence")
def justify_absence(record_id: int, payload: dict, db: Session = Depends(get_db), current_user=Depends(require_student)):
    student = _get_student(current_user, db)
    record = db.query(AttendanceRecord).filter(
        AttendanceRecord.id == record_id, AttendanceRecord.student_id == student.id
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="Attendance record not found")
    record.justification_reason = payload.get("reason", "")
    record.justification_status = "pending"
    db.commit()
    return {"message": "Justification submitted"}

# ── Lecturer-side: mark attendance for a class session ─────────────────
class AttendanceEntry(BaseModel):
    student_id: int
    is_present: bool

class MarkAttendanceRequest(BaseModel):
    entries: List[AttendanceEntry]

@router.post("/schedule/{schedule_id}/mark", summary="Lecturer marks attendance for a class session")
def mark_attendance(schedule_id: int, payload: MarkAttendanceRequest, db: Session = Depends(get_db), current_user=Depends(require_lecturer)):
    lecturer = db.query(Lecturer).filter(Lecturer.user_id == current_user.id).first()
    sched = db.query(ClassSchedule).filter(ClassSchedule.id == schedule_id).first()
    if not sched:
        raise HTTPException(status_code=404, detail="Schedule not found")
    if lecturer and sched.lecturer_id and sched.lecturer_id != lecturer.id and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Not your class session")

    for entry in payload.entries:
        existing = db.query(AttendanceRecord).filter(
            AttendanceRecord.schedule_id == schedule_id, AttendanceRecord.student_id == entry.student_id
        ).first()
        if existing:
            existing.is_present = entry.is_present
        else:
            db.add(AttendanceRecord(
                student_id=entry.student_id, course_id=sched.course_id,
                schedule_id=schedule_id, is_present=entry.is_present
            ))
    db.commit()

    # Recompute each affected student's attendance_rate on course_enrollment
    for entry in payload.entries:
        total = db.query(AttendanceRecord).filter(
            AttendanceRecord.student_id == entry.student_id, AttendanceRecord.course_id == sched.course_id
        ).count()
        present = db.query(AttendanceRecord).filter(
            AttendanceRecord.student_id == entry.student_id, AttendanceRecord.course_id == sched.course_id,
            AttendanceRecord.is_present == True
        ).count()
        rate = round((present / total * 100), 2) if total else 0
        db.execute(
            text("UPDATE course_enrollment SET attendance_rate=:rate WHERE student_id=:sid AND course_id=:cid"),
            {"rate": rate, "sid": entry.student_id, "cid": sched.course_id}
        )
    db.commit()
    return {"message": "Attendance recorded"}

def _fmt(r: AttendanceRecord):
    return {
        "id": r.id, "course_id": r.course_id, "schedule_id": r.schedule_id,
        "is_present": r.is_present, "date": r.date,
        "justification_reason": r.justification_reason,
        "justification_status": r.justification_status,
    }
