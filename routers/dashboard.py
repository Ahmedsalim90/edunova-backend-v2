from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import text
from datetime import datetime, timedelta
from database.db import get_db
from models.models import Student, Course, ClassSchedule, Assignment, AssignmentSubmission, Notification
from utils.auth import require_student

router = APIRouter()

def _get_student(current_user, db):
    student = db.query(Student).filter(Student.user_id == current_user.id).first()
    if not student:
        raise HTTPException(status_code=404, detail="Student profile not found")
    return student

def _enrolled_course_ids(student_id, db):
    rows = db.execute(
        text("SELECT course_id FROM course_enrollment WHERE student_id=:sid"), {"sid": student_id}
    ).fetchall()
    return [r[0] for r in rows]

@router.get("/summary", summary="Student dashboard summary")
def get_summary(db: Session = Depends(get_db), current_user=Depends(require_student)):
    student = _get_student(current_user, db)
    course_ids = _enrolled_course_ids(student.id, db)
    avg_grade = db.execute(
        text("SELECT AVG(grade) FROM course_enrollment WHERE student_id=:sid AND grade IS NOT NULL"),
        {"sid": student.id}
    ).scalar()
    pending = 0
    if course_ids:
        now = datetime.utcnow()
        submitted_ids = [s.assignment_id for s in db.query(AssignmentSubmission).filter(
            AssignmentSubmission.student_id == student.id).all()]
        due_query = db.query(Assignment).filter(
            Assignment.course_id.in_(course_ids), Assignment.due_date >= now
        )
        if submitted_ids:
            due_query = due_query.filter(~Assignment.id.in_(submitted_ids))
        pending = due_query.count()
    unread_notifications = db.query(Notification).filter(
        Notification.user_id == current_user.id, Notification.is_read == False
    ).count()
    return {
        "total_courses": len(course_ids),
        "avg_grade": round(avg_grade or 0, 2),
        "pending_assignments": pending,
        "unread_notifications": unread_notifications,
        "at_risk": student.at_risk,
    }

@router.get("/stats", summary="Student dashboard stats")
def get_stats(db: Session = Depends(get_db), current_user=Depends(require_student)):
    student = _get_student(current_user, db)
    total_submissions = db.query(AssignmentSubmission).filter(AssignmentSubmission.student_id == student.id).count()
    graded = db.query(AssignmentSubmission).filter(
        AssignmentSubmission.student_id == student.id, AssignmentSubmission.status == "graded"
    ).count()
    attendance = db.execute(
        text("SELECT AVG(attendance_rate) FROM course_enrollment WHERE student_id=:sid"), {"sid": student.id}
    ).scalar()
    completion = db.execute(
        text("SELECT AVG(completion_rate) FROM course_enrollment WHERE student_id=:sid"), {"sid": student.id}
    ).scalar()
    return {
        "total_submissions": total_submissions,
        "graded_submissions": graded,
        "avg_attendance_rate": round(attendance or 0, 2),
        "avg_completion_rate": round(completion or 0, 2),
    }

@router.get("/recent-activity", summary="Recent activity feed for the student")
def get_recent_activity(db: Session = Depends(get_db), current_user=Depends(require_student)):
    student = _get_student(current_user, db)
    recent_grades = db.execute(
        text("""
            SELECT asub.id, a.title, asub.grade, asub.graded_at
            FROM assignment_submissions asub
            JOIN assignments a ON asub.assignment_id = a.id
            WHERE asub.student_id = :sid AND asub.status = 'graded'
            ORDER BY asub.graded_at DESC LIMIT 5
        """), {"sid": student.id}
    ).fetchall()
    recent_quiz_attempts = db.execute(
        text("""
            SELECT qa.id, q.title, qa.score, qa.submitted_at
            FROM quiz_attempts qa
            JOIN quizzes q ON qa.quiz_id = q.id
            WHERE qa.student_id = :sid
            ORDER BY qa.submitted_at DESC LIMIT 5
        """), {"sid": student.id}
    ).fetchall()
    activity = (
        [{"type": "grade", "title": r[1], "grade": r[2], "at": r[3]} for r in recent_grades]
        + [{"type": "quiz", "title": r[1], "score": r[2], "at": r[3]} for r in recent_quiz_attempts]
    )
    activity.sort(key=lambda a: a["at"] or datetime.min, reverse=True)
    return activity[:10]

@router.get("/upcoming", summary="Upcoming classes and assignments for the student")
def get_upcoming(db: Session = Depends(get_db), current_user=Depends(require_student)):
    student = _get_student(current_user, db)
    course_ids = _enrolled_course_ids(student.id, db)
    now = datetime.utcnow()
    upcoming_classes, pending_assignments = [], []
    if course_ids:
        upcoming_classes = db.query(ClassSchedule).filter(
            ClassSchedule.course_id.in_(course_ids),
            ClassSchedule.start_time >= now,
            ClassSchedule.start_time <= now + timedelta(days=7)
        ).order_by(ClassSchedule.start_time).limit(10).all()
        submitted_ids = [s.assignment_id for s in db.query(AssignmentSubmission).filter(
            AssignmentSubmission.student_id == student.id).all()]
        all_due = db.query(Assignment).filter(
            Assignment.course_id.in_(course_ids), Assignment.due_date >= now
        ).all()
        pending_assignments = [a for a in all_due if a.id not in submitted_ids]
    return {
        "upcoming_classes": [
            {"id": s.id, "title": s.title, "course_id": s.course_id,
             "start_time": s.start_time, "end_time": s.end_time, "meeting_link": s.meeting_link}
            for s in upcoming_classes
        ],
        "pending_assignments": [
            {"id": a.id, "title": a.title, "course_id": a.course_id,
             "due_date": a.due_date, "total_marks": a.total_marks}
            for a in pending_assignments
        ],
    }

@router.get("/progress", summary="Per-course progress for the student")
def get_progress(db: Session = Depends(get_db), current_user=Depends(require_student)):
    student = _get_student(current_user, db)
    rows = db.execute(
        text("""
            SELECT c.id, c.title, c.code, ce.grade, ce.completion_rate, ce.attendance_rate
            FROM course_enrollment ce JOIN courses c ON ce.course_id = c.id
            WHERE ce.student_id = :sid
        """), {"sid": student.id}
    ).fetchall()
    return [
        {"course_id": r[0], "title": r[1], "code": r[2], "grade": r[3],
         "completion_rate": r[4], "attendance_rate": r[5]}
        for r in rows
    ]
