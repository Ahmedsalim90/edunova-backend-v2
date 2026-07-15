from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional, List, Any
from database.db import get_db
from models.models import Quiz, QuizAttempt, Lecturer, Student, Course, Notification
from utils.auth import require_lecturer, get_current_user, require_student
from datetime import datetime

router = APIRouter()

class QuizCreate(BaseModel):
    course_id: int
    title: str
    description: Optional[str] = None
    duration_minutes: Optional[int] = 30
    total_marks: Optional[float] = 100.0
    questions: Optional[List[Any]] = []  # [{question, options, answer, marks}]
    is_active: Optional[bool] = False

class QuizUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    duration_minutes: Optional[int] = None
    total_marks: Optional[float] = None
    questions: Optional[List[Any]] = None
    is_active: Optional[bool] = None

class QuizAttemptCreate(BaseModel):
    quiz_id: int
    answers: List[Any]

@router.post("/", summary="Create a quiz (Lecturer)")
def create_quiz(payload: QuizCreate, db: Session = Depends(get_db), current_user=Depends(require_lecturer)):
    lecturer = db.query(Lecturer).filter(Lecturer.user_id == current_user.id).first()
    if not lecturer:
        raise HTTPException(status_code=404, detail="Lecturer not found")
    course = db.query(Course).filter(Course.id == payload.course_id, Course.lecturer_id == lecturer.id).first()
    if not course:
        raise HTTPException(status_code=404, detail="Course not found or not yours")
    quiz = Quiz(lecturer_id=lecturer.id, **payload.dict())
    db.add(quiz)
    db.commit()
    db.refresh(quiz)
    # Notify students if active
    if payload.is_active:
        from sqlalchemy import text
        student_ids = db.execute(
            text("SELECT student_id FROM course_enrollment WHERE course_id=:cid"), {"cid": payload.course_id}
        ).fetchall()
        for (sid,) in student_ids:
            student = db.query(Student).filter(Student.id == sid).first()
            if student:
                notif = Notification(
                    user_id=student.user_id,
                    title="New Quiz Available",
                    message=f"New quiz '{payload.title}' is now available in {course.title}",
                    notification_type="quiz"
                )
                db.add(notif)
        db.commit()
    return {"message": "Quiz created", "quiz_id": quiz.id}

@router.get("/course/{course_id}", summary="Get all quizzes for a course")
def get_course_quizzes(course_id: int, db: Session = Depends(get_db), _=Depends(get_current_user)):
    quizzes = db.query(Quiz).filter(Quiz.course_id == course_id).all()
    return [
        {
            "id": q.id, "title": q.title, "description": q.description,
            "duration_minutes": q.duration_minutes, "total_marks": q.total_marks,
            "is_active": q.is_active, "questions_count": len(q.questions or []),
            "attempts_count": len(q.attempts), "created_at": q.created_at,
        }
        for q in quizzes
    ]

@router.get("/total", summary="Get lecturer's total quiz count")
def total_quizzes(db: Session = Depends(get_db), current_user=Depends(require_lecturer)):
    lecturer = db.query(Lecturer).filter(Lecturer.user_id == current_user.id).first()
    if not lecturer:
        raise HTTPException(status_code=404, detail="Lecturer not found")
    total = db.query(Quiz).filter(Quiz.lecturer_id == lecturer.id).count()
    return {"total_quizzes": total}

@router.get("/", summary="List quizzes (student: across enrolled courses, optional course_id filter)")
def list_quizzes(course_id: Optional[int] = None, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from sqlalchemy import text
    if current_user.role == "student":
        student = db.query(Student).filter(Student.user_id == current_user.id).first()
        if not student:
            return []
        course_ids = [r[0] for r in db.execute(
            text("SELECT course_id FROM course_enrollment WHERE student_id=:sid"), {"sid": student.id}
        ).fetchall()]
        if course_id:
            course_ids = [c for c in course_ids if c == course_id]
        if not course_ids:
            return []
        quizzes = db.query(Quiz).filter(Quiz.course_id.in_(course_ids), Quiz.is_active == True).all()
        attempts = {a.quiz_id: a for a in db.query(QuizAttempt).filter(QuizAttempt.student_id == student.id).all()}
        return [
            {
                "id": q.id, "title": q.title, "description": q.description, "course_id": q.course_id,
                "duration_minutes": q.duration_minutes, "total_marks": q.total_marks,
                "questions_count": len(q.questions or []),
                "attempted": q.id in attempts,
                "score": attempts[q.id].score if q.id in attempts else None,
            }
            for q in quizzes
        ]
    query = db.query(Quiz)
    if course_id:
        query = query.filter(Quiz.course_id == course_id)
    return [
        {"id": q.id, "title": q.title, "course_id": q.course_id, "duration_minutes": q.duration_minutes,
         "total_marks": q.total_marks, "is_active": q.is_active, "questions_count": len(q.questions or []),
         "attempts_count": len(q.attempts), "created_at": q.created_at}
        for q in query.all()
    ]

@router.get("/stats", summary="Student's own quiz stats")
def quiz_stats(db: Session = Depends(get_db), current_user=Depends(require_student)):
    from sqlalchemy import text
    student = db.query(Student).filter(Student.user_id == current_user.id).first()
    if not student:
        raise HTTPException(status_code=404, detail="Student profile not found")
    course_ids = [r[0] for r in db.execute(
        text("SELECT course_id FROM course_enrollment WHERE student_id=:sid"), {"sid": student.id}
    ).fetchall()]
    available = db.query(Quiz).filter(Quiz.course_id.in_(course_ids), Quiz.is_active == True).count() if course_ids else 0
    attempts = db.query(QuizAttempt).filter(QuizAttempt.student_id == student.id).all()
    avg_score = sum(a.score or 0 for a in attempts) / len(attempts) if attempts else 0
    return {"available_quizzes": available, "attempted": len(attempts), "avg_score": round(avg_score, 2)}

@router.post("/{quiz_id}/start", summary="Start a quiz attempt (returns the sanitized quiz — no answer key)")
def start_quiz(quiz_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    quiz = db.query(Quiz).filter(Quiz.id == quiz_id).first()
    if not quiz or not quiz.is_active:
        raise HTTPException(status_code=400, detail="Quiz not available")
    questions = quiz.questions or []
    if current_user.role == "student":
        questions = [{k: v for k, v in q.items() if k != "answer"} for q in questions]
    return {
        "id": quiz.id, "title": quiz.title, "description": quiz.description,
        "duration_minutes": quiz.duration_minutes, "total_marks": quiz.total_marks,
        "questions": questions,
    }

@router.post("/{quiz_id}/submit", summary="Submit a quiz attempt (path-based id)")
def submit_quiz_by_path(quiz_id: int, payload: dict, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    student = db.query(Student).filter(Student.user_id == current_user.id).first()
    if not student:
        raise HTTPException(status_code=403, detail="Only students can attempt quizzes")
    existing = db.query(QuizAttempt).filter(
        QuizAttempt.quiz_id == quiz_id, QuizAttempt.student_id == student.id
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Already attempted this quiz")
    quiz = db.query(Quiz).filter(Quiz.id == quiz_id).first()
    if not quiz or not quiz.is_active:
        raise HTTPException(status_code=400, detail="Quiz not available")
    answers = payload.get("answers", [])
    score = 0.0
    if quiz.questions:
        for i, q in enumerate(quiz.questions):
            if i < len(answers) and answers[i] == q.get("answer"):
                score += q.get("marks", 0)
    attempt = QuizAttempt(quiz_id=quiz_id, student_id=student.id, answers=answers, score=score)
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return {"message": "Quiz submitted", "attempt_id": attempt.id, "score": score, "total_marks": quiz.total_marks}

@router.get("/{quiz_id}/result", summary="Get the current student's own result for a quiz")
def get_quiz_result(quiz_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    student = db.query(Student).filter(Student.user_id == current_user.id).first()
    if not student:
        raise HTTPException(status_code=403, detail="Only students have quiz results")
    attempt = db.query(QuizAttempt).filter(
        QuizAttempt.quiz_id == quiz_id, QuizAttempt.student_id == student.id
    ).first()
    if not attempt:
        raise HTTPException(status_code=404, detail="You have not attempted this quiz")
    quiz = db.query(Quiz).filter(Quiz.id == quiz_id).first()
    return {
        "id": attempt.id, "quiz_id": attempt.quiz_id, "score": attempt.score,
        "total_marks": quiz.total_marks if quiz else None, "answers": attempt.answers,
        "submitted_at": attempt.submitted_at,
    }

@router.get("/{quiz_id}", summary="Get quiz details with questions")
def get_quiz(quiz_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    quiz = db.query(Quiz).filter(Quiz.id == quiz_id).first()
    if not quiz:
        raise HTTPException(status_code=404, detail="Quiz not found")

    questions = quiz.questions or []
    # Students must not receive the answer key before attempting the quiz.
    if current_user.role == "student":
        questions = [
            {k: v for k, v in q.items() if k != "answer"}
            for q in questions
        ]

    return {
        "id": quiz.id, "title": quiz.title, "description": quiz.description,
        "duration_minutes": quiz.duration_minutes, "total_marks": quiz.total_marks,
        "is_active": quiz.is_active, "questions": questions,
        "course_id": quiz.course_id,
    }

@router.put("/{quiz_id}", summary="Update quiz (Lecturer)")
def update_quiz(quiz_id: int, payload: QuizUpdate, db: Session = Depends(get_db), current_user=Depends(require_lecturer)):
    lecturer = db.query(Lecturer).filter(Lecturer.user_id == current_user.id).first()
    quiz = db.query(Quiz).filter(Quiz.id == quiz_id, Quiz.lecturer_id == lecturer.id).first()
    if not quiz:
        raise HTTPException(status_code=404, detail="Quiz not found")
    for k, v in payload.dict(exclude_none=True).items():
        setattr(quiz, k, v)
    db.commit()
    return {"message": "Quiz updated"}

@router.post("/attempt", summary="Student submits quiz attempt")
def attempt_quiz(payload: QuizAttemptCreate, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    student = db.query(Student).filter(Student.user_id == current_user.id).first()
    if not student:
        raise HTTPException(status_code=403, detail="Only students can attempt quizzes")
    existing = db.query(QuizAttempt).filter(
        QuizAttempt.quiz_id == payload.quiz_id, QuizAttempt.student_id == student.id
    ).first()
    if existing:
        raise HTTPException(status_code=400, detail="Already attempted this quiz")
    quiz = db.query(Quiz).filter(Quiz.id == payload.quiz_id).first()
    if not quiz or not quiz.is_active:
        raise HTTPException(status_code=400, detail="Quiz not available")
    # Auto-score: compare answers to quiz.questions answer field
    score = 0.0
    if quiz.questions:
        for i, q in enumerate(quiz.questions):
            if i < len(payload.answers) and payload.answers[i] == q.get("answer"):
                score += q.get("marks", 0)
    attempt = QuizAttempt(quiz_id=payload.quiz_id, student_id=student.id, answers=payload.answers, score=score)
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return {"message": "Quiz submitted", "attempt_id": attempt.id, "score": score, "total_marks": quiz.total_marks}

@router.get("/{quiz_id}/attempts", summary="Get all student attempts for a quiz (Lecturer)")
def get_quiz_attempts(quiz_id: int, db: Session = Depends(get_db), current_user=Depends(require_lecturer)):
    attempts = db.query(QuizAttempt).filter(QuizAttempt.quiz_id == quiz_id).all()
    return [
        {
            "id": a.id,
            "student_id": a.student_id,
            "student_name": a.student.user.full_name if a.student and a.student.user else None,
            "score": a.score,
            "answers": a.answers,
            "submitted_at": a.submitted_at,
        }
        for a in attempts
    ]

@router.get("/{quiz_id}/my-attempt", summary="Get the current student's own attempt/score for a quiz")
def get_my_quiz_attempt(quiz_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    student = db.query(Student).filter(Student.user_id == current_user.id).first()
    if not student:
        raise HTTPException(status_code=403, detail="Only students have quiz attempts")
    attempt = db.query(QuizAttempt).filter(
        QuizAttempt.quiz_id == quiz_id, QuizAttempt.student_id == student.id
    ).first()
    if not attempt:
        raise HTTPException(status_code=404, detail="You have not attempted this quiz")
    quiz = db.query(Quiz).filter(Quiz.id == quiz_id).first()
    return {
        "id": attempt.id,
        "quiz_id": attempt.quiz_id,
        "score": attempt.score,
        "total_marks": quiz.total_marks if quiz else None,
        "answers": attempt.answers,
        "submitted_at": attempt.submitted_at,
    }
