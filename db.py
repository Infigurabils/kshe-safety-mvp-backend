"""
SQLite 데이터베이스 관리 (로컬 개발용)
PostgreSQL (Railway) / SQLAlchemy 사용
"""
import os
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, Boolean, ForeignKey
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from datetime import datetime, timezone
from typing import Optional

# Railway PostgreSQL 우선, 없으면 로컬 SQLite
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'safety_mvp.db')}")

# SQLite일 경우 check_same_thread 해제
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()


# ---------- 모델 -------------

class Workplace(Base):
    __tablename__ = "workplaces"
    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)       # 사업장명
    industry = Column(String(100))                    # 업종 (예: 금속가공, 식품제조)
    employee_count = Column(Integer)                  # 상시 근로자 수
    manager_id = Column(String(200))                  # 겸직 안전관리자 식별
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class HazardReport(Base):
    __tablename__ = "hazard_reports"
    id = Column(Integer, primary_key=True)
    workplace_id = Column(Integer, ForeignKey("workplaces.id"), nullable=False)
    reporter_type = Column(String(50))                # "현장직원" 또는 "관리자"
    reporter_name = Column(String(200))               # 신고자명 (익명 가능)
    content = Column(Text, nullable=False)             # 신고 텍스트
    machine_type = Column(String(200))                # 관련 기계설비 (예: 프레스, 컨베이어)
    ai_analysis = Column(Text)                        # AI 분석 결과 JSON 문자열
    status = Column(String(50), default="신고됨")     # 신고됨 / 검토중 / 확정 / 조치중 / 완료 / 확인필요
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    reviewed_at = Column(DateTime)                     # 관리자 검토 시점
    decided_at = Column(DateTime)                      # 위험 정도 결정 시점
    closed_at = Column(DateTime)                       # 조치 완료 시점

    workplace = relationship("Workplace", backref="reports")


class TBMSchedule(Base):
    __tablename__ = "tbm_schedules"
    id = Column(Integer, primary_key=True)
    workplace_id = Column(Integer, ForeignKey("workplaces.id"), nullable=False)
    date = Column(DateTime, nullable=False)           # TBM 예정 일시
    content = Column(Text)                            # TBM 안건 내용
    from_report_id = Column(Integer, ForeignKey("hazard_reports.id"))  # 어떤 신고에서 파생됐는지
    status = Column(String(50), default="예정")       # 예정 / 진행 / 완료
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class ActionItem(Base):
    __tablename__ = "action_items"
    id = Column(Integer, primary_key=True)
    report_id = Column(Integer, ForeignKey("hazard_reports.id"), nullable=False)
    assigned_to = Column(String(200))                 # 담당자
    task_description = Column(Text)                   # 조치 내용
    due_date = Column(DateTime)                       # 기한
    status = Column(String(50), default="미조치")     # 미조치 / 진행중 / 완료
    completed_at = Column(DateTime)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


# ---------- 도우미 -------------

def get_session():
    """의존성 주입용 세션"""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def init_db():
    """테이블 생성 (처음 실행 시)"""
    Base.metadata.create_all(engine)
    db_info = os.getenv("DATABASE_URL", "로컬 SQLite")
    print(f"DB 초기화 완료: {db_info}")


if __name__ == "__main__":
    init_db()
