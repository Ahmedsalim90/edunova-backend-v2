from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime, Text,
    ForeignKey, Table, JSON, UniqueConstraint
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from database.db import Base
import enum

# ─────────────────────────────────────────────
# Enums
# (stored as plain strings on the model columns so sqlite/postgres
#  both work without native ENUM migrations; the enum classes are
#  only used for validation/defaults in Python)
# ─────────────────────────────────────────────
class UserRole(str, enum.Enum):
    admin = "admin"
    lecturer = "lecturer"
    student = "student"

class CourseStatus(str, enum.Enum):
    live = "live"
    scheduled = "scheduled"
    draft = "draft"

class AnnouncementTarget(str, enum.Enum):
    all = "all"
    students = "students"
    lecturers = "lecturers"

class AssignmentStatus(str, enum.Enum):
    pending = "pending"
    submitted = "submitted"
    graded = "graded"

class MessageStatus(str, enum.Enum):
    sent = "sent"
    read = "read"

class ResourceType(str, enum.Enum):
    file = "file"
    link = "link"
    folder = "folder"

# ─────────────────────────────────────────────
# User
# ─────────────────────────────────────────────
class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(200), nullable=False)
    email = Column(String(200), unique=True, index=True, nullable=False)
    hashed_password = Column(String(300), nullable=False)
    role = Column(String(20), default="student")
    phone = Column(String(30), nullable=True)
    avatar_url = Column(String(500), nullable=True)
    is_active = Column(Boolean, default=True)
    preferences = Column(JSON, nullable=True, default=dict)  # notifications/privacy settings blob
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    student_profile = relationship("Student", back_populates="user", uselist=False)
    lecturer_profile = relationship("Lecturer", back_populates="user", uselist=False)
    notifications = relationship("Notification", back_populates="user")
    sent_messages = relationship("Message", back_populates="sender", foreign_keys="Message.sender_id")
    received_messages = relationship("Message", back_populates="receiver", foreign_keys="Message.receiver_id")

# ─────────────────────────────────────────────
# Student
# ─────────────────────────────────────────────
class Student(Base):
    __tablename__ = "students"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True)
    student_id = Column(String(50), unique=True, index=True)
    phone = Column(String(30), nullable=True)
    address = Column(String(300), nullable=True)
    date_of_birth = Column(String(20), nullable=True)
    department = Column(String(100), nullable=True)
    level = Column(String(20), nullable=True)
    gpa = Column(Float, default=0.0)
    at_risk = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="student_profile")
    submissions = relationship("AssignmentSubmission", back_populates="student")
    # alias used by students.py (get_student -> s.assignment_submissions)
    assignment_submissions = relationship("AssignmentSubmission", overlaps="submissions", viewonly=True)
    quiz_attempts = relationship("QuizAttempt", back_populates="student")
    attendances = relationship("AttendanceRecord", back_populates="student")

# ─────────────────────────────────────────────
# Lecturer
# ─────────────────────────────────────────────
class Lecturer(Base):
    __tablename__ = "lecturers"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True)
    lecturer_id = Column(String(50), unique=True, index=True)
    phone = Column(String(30), nullable=True)
    department = Column(String(100), nullable=True)
    specialization = Column(String(200), nullable=True)
    rating = Column(Float, default=0.0)
    total_ratings = Column(Integer, default=0)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="lecturer_profile")
    courses = relationship("Course", back_populates="lecturer")
    reports = relationship("Report", back_populates="lecturer", foreign_keys="Report.lecturer_id")

# ─────────────────────────────────────────────
# Course
# ─────────────────────────────────────────────
class Course(Base):
    __tablename__ = "courses"
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(300), nullable=False)
    description = Column(Text, nullable=True)
    code = Column(String(30), unique=True, index=True)
    lecturer_id = Column(Integer, ForeignKey("lecturers.id"), nullable=True)
    status = Column(String(20), default="draft")
    thumbnail_url = Column(String(500), nullable=True)
    total_students = Column(Integer, default=0)
    completion_rate = Column(Float, default=0.0)
    duration_hours = Column(Float, default=0.0)
    total_weeks = Column(Integer, default=12)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    lecturer = relationship("Lecturer", back_populates="courses")
    assignments = relationship("Assignment", back_populates="course")
    quizzes = relationship("Quiz", back_populates="course")
    schedules = relationship("ClassSchedule", back_populates="course")
    resources = relationship("Resource", back_populates="course")
    attendances = relationship("AttendanceRecord", back_populates="course")

# ─────────────────────────────────────────────
# Course enrollment (plain association table — accessed almost
# entirely through raw SQL in the routers, so it's defined as a
# Core Table rather than a mapped class)
# ─────────────────────────────────────────────
course_enrollment = Table(
    "course_enrollment",
    Base.metadata,
    Column("id", Integer, primary_key=True, index=True),
    Column("student_id", Integer, ForeignKey("students.id"), nullable=False),
    Column("course_id", Integer, ForeignKey("courses.id"), nullable=False),
    Column("enrolled_at", DateTime(timezone=True), server_default=func.now()),
    Column("completion_rate", Float, default=0.0),
    Column("attendance_rate", Float, default=0.0),
    Column("grade", Float, nullable=True),
    Column("is_active", Boolean, default=True),
    UniqueConstraint("student_id", "course_id", name="uq_course_enrollment_student_course"),
)

# ─────────────────────────────────────────────
# Assignment
# ─────────────────────────────────────────────
class Assignment(Base):
    __tablename__ = "assignments"
    id = Column(Integer, primary_key=True, index=True)
    course_id = Column(Integer, ForeignKey("courses.id"))
    lecturer_id = Column(Integer, ForeignKey("lecturers.id"), nullable=True)
    title = Column(String(300), nullable=False)
    description = Column(Text, nullable=True)
    due_date = Column(DateTime(timezone=True), nullable=True)
    total_marks = Column(Float, default=100.0)
    file_url = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    course = relationship("Course", back_populates="assignments")
    lecturer = relationship("Lecturer")
    submissions = relationship("AssignmentSubmission", back_populates="assignment")

class AssignmentSubmission(Base):
    __tablename__ = "assignment_submissions"
    id = Column(Integer, primary_key=True, index=True)
    assignment_id = Column(Integer, ForeignKey("assignments.id"))
    student_id = Column(Integer, ForeignKey("students.id"))
    file_url = Column(String(500), nullable=True)
    text_answer = Column(Text, nullable=True)
    submitted_at = Column(DateTime(timezone=True), server_default=func.now())
    grade = Column(Float, nullable=True)
    feedback = Column(Text, nullable=True)
    status = Column(String(20), default="submitted")
    graded_at = Column(DateTime(timezone=True), nullable=True)

    assignment = relationship("Assignment", back_populates="submissions")
    student = relationship("Student", back_populates="submissions")

# ─────────────────────────────────────────────
# Quiz
# (questions are stored as an embedded JSON list, e.g.
#  [{"question": "...", "options": [...], "answer": "A", "marks": 1}, ...]
#  since quizzes.py reads/writes them as a single JSON blob rather than
#  a separate related table)
# ─────────────────────────────────────────────
class Quiz(Base):
    __tablename__ = "quizzes"
    id = Column(Integer, primary_key=True, index=True)
    course_id = Column(Integer, ForeignKey("courses.id"))
    lecturer_id = Column(Integer, ForeignKey("lecturers.id"), nullable=True)
    title = Column(String(300), nullable=False)
    description = Column(Text, nullable=True)
    duration_minutes = Column(Integer, default=30)
    total_marks = Column(Float, default=100.0)
    questions = Column(JSON, nullable=True, default=list)
    is_active = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    course = relationship("Course", back_populates="quizzes")
    lecturer = relationship("Lecturer")
    attempts = relationship("QuizAttempt", back_populates="quiz")

class QuizAttempt(Base):
    __tablename__ = "quiz_attempts"
    id = Column(Integer, primary_key=True, index=True)
    quiz_id = Column(Integer, ForeignKey("quizzes.id"))
    student_id = Column(Integer, ForeignKey("students.id"))
    score = Column(Float, nullable=True)
    answers = Column(JSON, nullable=True)
    submitted_at = Column(DateTime(timezone=True), server_default=func.now())

    quiz = relationship("Quiz", back_populates="attempts")
    student = relationship("Student", back_populates="quiz_attempts")

# ─────────────────────────────────────────────
# Class Schedule
# ─────────────────────────────────────────────
class ClassSchedule(Base):
    __tablename__ = "schedules"
    id = Column(Integer, primary_key=True, index=True)
    course_id = Column(Integer, ForeignKey("courses.id"))
    lecturer_id = Column(Integer, ForeignKey("lecturers.id"), nullable=True)
    title = Column(String(300), nullable=False)
    description = Column(Text, nullable=True)
    start_time = Column(DateTime(timezone=True), nullable=False)
    end_time = Column(DateTime(timezone=True), nullable=False)
    location = Column(String(200), nullable=True)
    meeting_link = Column(String(500), nullable=True)
    is_recurring = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    course = relationship("Course", back_populates="schedules")
    lecturer = relationship("Lecturer")

# ─────────────────────────────────────────────
# Attendance
# ─────────────────────────────────────────────
class AttendanceRecord(Base):
    __tablename__ = "attendance_records"
    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id"))
    course_id = Column(Integer, ForeignKey("courses.id"))
    schedule_id = Column(Integer, ForeignKey("schedules.id"), nullable=True)
    is_present = Column(Boolean, default=False)
    date = Column(DateTime(timezone=True), server_default=func.now())
    justification_reason = Column(Text, nullable=True)
    justification_status = Column(String(20), default="none")  # none | pending | approved | rejected

    student = relationship("Student", back_populates="attendances")
    course = relationship("Course", back_populates="attendances")

# ─────────────────────────────────────────────
# Announcement
# ─────────────────────────────────────────────
class Announcement(Base):
    __tablename__ = "announcements"
    id = Column(Integer, primary_key=True, index=True)
    admin_id = Column(Integer, ForeignKey("users.id"))
    title = Column(String(300), nullable=False)
    content = Column(Text, nullable=False)
    target = Column(String(20), default="all")  # all | students | lecturers
    is_pinned = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    admin = relationship("User", foreign_keys=[admin_id])

# Tracks per-user read state for announcements (announcements have no
# owner/recipient row otherwise, so "unread" has to be tracked separately)
class AnnouncementRead(Base):
    __tablename__ = "announcement_reads"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    announcement_id = Column(Integer, ForeignKey("announcements.id"))
    read_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("user_id", "announcement_id", name="uq_announcement_read"),)

# ─────────────────────────────────────────────
# Notification
# ─────────────────────────────────────────────
class Notification(Base):
    __tablename__ = "notifications"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    title = Column(String(300), nullable=False)
    message = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False)
    notification_type = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="notifications")

# ─────────────────────────────────────────────
# Message
# ─────────────────────────────────────────────
class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True, index=True)
    sender_id = Column(Integer, ForeignKey("users.id"))
    receiver_id = Column(Integer, ForeignKey("users.id"))
    content = Column(Text, nullable=False)
    file_url = Column(String(500), nullable=True)
    status = Column(String(20), default="sent")  # sent | read
    sent_at = Column(DateTime(timezone=True), server_default=func.now())

    sender = relationship("User", back_populates="sent_messages", foreign_keys=[sender_id])
    receiver = relationship("User", back_populates="received_messages", foreign_keys=[receiver_id])

# ─────────────────────────────────────────────
# Resource
# ─────────────────────────────────────────────
class Resource(Base):
    __tablename__ = "resources"
    id = Column(Integer, primary_key=True, index=True)
    course_id = Column(Integer, ForeignKey("courses.id"), nullable=True)
    uploader_id = Column(Integer, ForeignKey("users.id"))
    title = Column(String(300), nullable=False)
    description = Column(Text, nullable=True)
    resource_type = Column(String(30), default="file")  # file | link | folder
    url = Column(String(500), nullable=True)
    file_name = Column(String(200), nullable=True)
    file_size = Column(Integer, nullable=True)
    is_shared_with_students = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    course = relationship("Course", back_populates="resources")
    uploader = relationship("User", foreign_keys=[uploader_id])

# ─────────────────────────────────────────────
# Report
# ─────────────────────────────────────────────
class Report(Base):
    __tablename__ = "reports"
    id = Column(Integer, primary_key=True, index=True)
    lecturer_id = Column(Integer, ForeignKey("lecturers.id"))
    admin_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    report_type = Column(String(50), nullable=False, default="progress")
    title = Column(String(300), nullable=False)
    content = Column(Text, nullable=False)
    rating = Column(Float, nullable=True)
    admin_feedback = Column(Text, nullable=True)
    status = Column(String(30), default="pending")
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    lecturer = relationship("Lecturer", back_populates="reports", foreign_keys=[lecturer_id])
    admin = relationship("User", foreign_keys=[admin_id])

# ─────────────────────────────────────────────
# Resource bookmarks (student-saved resources)
# ─────────────────────────────────────────────
class ResourceBookmark(Base):
    __tablename__ = "resource_bookmarks"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    resource_id = Column(Integer, ForeignKey("resources.id"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("user_id", "resource_id", name="uq_resource_bookmark"),)

# ─────────────────────────────────────────────
# Lecturer ratings (one per student per lecturer; Lecturer.rating /
# total_ratings are recomputed from these whenever one is added/updated)
# ─────────────────────────────────────────────
class LecturerRating(Base):
    __tablename__ = "lecturer_ratings"
    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id"))
    lecturer_id = Column(Integer, ForeignKey("lecturers.id"))
    rating = Column(Float, nullable=False)
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("student_id", "lecturer_id", name="uq_lecturer_rating"),)

# ─────────────────────────────────────────────
# Live sessions
# ─────────────────────────────────────────────
class LiveSession(Base):
    __tablename__ = "live_sessions"
    id = Column(Integer, primary_key=True, index=True)
    course_id = Column(Integer, ForeignKey("courses.id"))
    lecturer_id = Column(Integer, ForeignKey("lecturers.id"))
    title = Column(String(300), nullable=False)
    meeting_link = Column(String(500), nullable=True)
    is_active = Column(Boolean, default=True)
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    ended_at = Column(DateTime(timezone=True), nullable=True)

    course = relationship("Course")
    lecturer = relationship("Lecturer")
    participants = relationship("LiveParticipant", back_populates="session")
    chat_messages = relationship("LiveChatMessage", back_populates="session")

class LiveParticipant(Base):
    __tablename__ = "live_participants"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("live_sessions.id"))
    user_id = Column(Integer, ForeignKey("users.id"))
    joined_at = Column(DateTime(timezone=True), server_default=func.now())
    left_at = Column(DateTime(timezone=True), nullable=True)

    session = relationship("LiveSession", back_populates="participants")
    user = relationship("User")

class LiveChatMessage(Base):
    __tablename__ = "live_chat_messages"
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("live_sessions.id"))
    user_id = Column(Integer, ForeignKey("users.id"))
    message = Column(Text, nullable=False)
    sent_at = Column(DateTime(timezone=True), server_default=func.now())

    session = relationship("LiveSession", back_populates="chat_messages")
    user = relationship("User")
