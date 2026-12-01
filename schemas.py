"""
Pydantic 스키마 (API 요청/응답 모델)
"""
from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime


# ---------- 요청 ----------

class HazardReportRequest(BaseModel):
    workplace_id: int = Field(..., description="사업장 ID")
    content: str = Field(..., min_length=3, description="위험 신고 텍스트 (최소 3자)")
    machine_type: Optional[str] = Field(None, description="관련 기계설비 (예: 프레스, 컨베이어, 절곡기)")
    reporter_name: Optional[str] = Field("현장 직원", description="신고자명")


class ManagerReviewRequest(BaseModel):
    report_id: int = Field(..., description="검토할 신고 ID")
    risk_level: str = Field(..., pattern="^(낮음|보통|높음)$", description="위험 정도 결정 (낮음/보통/높음)")
    reduction_measures: str = Field(..., min_length=10, description="확정된 감소대책 (최소 10자)")
    assigned_to: Optional[str] = Field(None, description="조치 담당자")
    due_date: Optional[str] = Field(None, description="조치 기한 (ISO 날짜 문자열)")


class ActionCompleteRequest(BaseModel):
    report_id: int = Field(..., description="조치 완료할 신고 ID")
    action_description: Optional[str] = Field(None, description="완료된 조치 내용")


# ---------- 응답 ----------

class HazardReportResponse(BaseModel):
    id: int
    workplace_id: int
    content: str
    machine_type: Optional[str]
    reporter_name: Optional[str]
    ai_analysis: Optional[str]
    status: str
    created_at: datetime


class ManagerReviewResponse(BaseModel):
    report_id: int
    risk_level: str
    reduction_measures: str
    assigned_to: Optional[str]
    due_date: Optional[str]
    status: str
    reviewed_at: datetime
    decided_at: datetime


class ActionCompleteResponse(BaseModel):
    report_id: int
    status: str
    completed_at: datetime


# ---------- 내부 ----------

class AIBackendResult(BaseModel):
    """AI 응답 파싱 결과 (내부용)"""
    hazard_type: str
    description: str
    risk_items: list[dict]
    needs_manager_review: bool
