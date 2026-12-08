"""
FastAPI 메인 앱 — 세이프원 MVP
"""
import os
import json
from datetime import datetime, timezone
from typing import Optional
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse
from sqlalchemy.orm import Session

from db import engine, SessionLocal, init_db, Workplace, HazardReport, ActionItem
from schemas import (
    HazardReportRequest,
    ManagerReviewRequest,
    ActionCompleteRequest,
    HazardReportResponse,
    ManagerReviewResponse,
    ActionCompleteResponse,
)
from solar import analyze_hazard_report, get_client
from rag import search_rules, ALL_RULES
from db import TBMSchedule
from telegram import router as telegram_router, notify_report_submitted, notify_review_decided, notify_action_completed
import db as db_module

# ---------- 앱 설정 ----------

app = FastAPI(title="세이프원 MVP", version="0.1.0")

# 텔레그램 웹훅 라우터 마운트
app.include_router(telegram_router, prefix="/api/telegram")

# CORS — 개발 중 프론트엔드 연동용 (배포 시 제한)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 배포 시 특정 도메인으로 제한
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 정적 파일 (프론트엔드 — 배포 시)
static_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.isdir(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


# ---------- DB 의존성 ----------

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------- 초기화 ----------

@app.on_event("startup")
def startup():
    init_db()
    # 테스트용 사업장 1개 생성 (없으면)
    db = SessionLocal()
    try:
        if not db.query(Workplace).first():
            wp = Workplace(
                name="시범 금속가공 사업장 (22인)",
                industry="금속가공",
                employee_count=22,
                manager_id="manager_001",
            )
            db.add(wp)
            db.commit()
            print(f"테스트 사업장 생성: {wp.name}")
    finally:
        db.close()
    # 텔레그램 웹훅 등록 (환경변수 설정 시)
    from telegram import setup_webhook
    webhook_url = os.getenv("TELEGRAM_WEBHOOK_URL", "")
    if webhook_url:
        result = setup_webhook()
        print(f"[Telegram] 웹훅 등록: {result}")


# ---------- API 엔드포인트 ----------

@app.get("/health")
def health():
    return {"status": "ok", "service": "세이프원 MVP"}


@app.post("/api/telegram/send-test")
def telegram_send_test():
    """텔레그램 알림 전송 테스트 엔드포인트"""
    from telegram import send_notification, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
    test_msg = "🔔 세이프원 백엔드→텔레그램 연동 테스트 (API 직접 호출)"
    debug_info = {
        "token_set": bool(TELEGRAM_BOT_TOKEN),
        "token_preview": (TELEGRAM_BOT_TOKEN[:10] + "...") if TELEGRAM_BOT_TOKEN else None,
        "chat_id_set": bool(TELEGRAM_CHAT_ID),
        "chat_id": TELEGRAM_CHAT_ID if TELEGRAM_CHAT_ID else None,
    }
    result = send_notification(test_msg)
    if result:
        return {"status": "sent", "message": test_msg, "debug": debug_info}
    else:
        return {"status": "failed", "message": test_msg, "debug": debug_info, "error": "전송 실패"}


@app.get("/api/telegram/network-test")
def telegram_network_test():
    """네트워크 연결 테스트 (외부 API 접근 확인)"""
    import requests as req_lib
    results = {}
    
    # 1. 구글 접속 테스트
    try:
        resp = req_lib.get("https://www.google.com", timeout=10)
        results["google"] = {"status": resp.status_code, "ok": resp.status_code == 200}
    except Exception as e:
        results["google"] = {"status": "error", "error": str(e)}
    
    # 2. 텔레그램 API 접속 테스트 (getMe) - 상세 URL 포함
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if token:
        url = f"https://api.telegram.org/bot{token}/getMe"
        results["telegram_api_url"] = url  # 호출한 정확한 URL
        try:
            resp = req_lib.get(url, timeout=10)
            data = resp.json()
            results["telegram_api"] = {
                "ok": data.get("ok"), 
                "status_code": resp.status_code,
                "data": data,
                "final_url": resp.url if hasattr(resp, 'url') else url
            }
        except Exception as e:
            results["telegram_api"] = {"status": "error", "error": str(e)}
    else:
        results["telegram_api"] = {"status": "no_token"}
    
    return results
def list_workplaces(db: Session = Depends(get_db)):
    """사업장 목록"""
    workplaces = db.query(Workplace).all()
    return [{"id": w.id, "name": w.name, "industry": w.industry, "employee_count": w.employee_count} for w in workplaces]


@app.post("/api/report", response_model=HazardReportResponse)
def create_hazard_report(req: HazardReportRequest, db: Session = Depends(get_db)):
    """
    현장 직원이 위험 신고를 접수하고 AI 분석을 수행한다.
    """
    # 사업장 존재 확인
    workplace = db.query(Workplace).get(req.workplace_id)
    if not workplace:
        raise HTTPException(404, f"사업장 ID {req.workplace_id} 없음")

    # RAG 검색 (신고 내용 관련 규칙 찾기)
    relevant_rules = search_rules(req.content, top_k=3)

    # Solar Pro 4 호출 — 위험성평가 초안 생성
    try:
        ai_result = analyze_hazard_report(req.content, relevant_rules)
    except Exception as e:
        # AI 호출 실패해도 신고는 저장 (나중에 재시도 가능)
        print(f"AI 분석 실패: {e}")
        ai_result = json.dumps({"error": str(e), "risk_items": [], "needs_manager_review": True})

    # 저장
    report = HazardReport(
        workplace_id=req.workplace_id,
        reporter_type="현장직원",
        reporter_name=req.reporter_name or "현장 직원",
        content=req.content,
        machine_type=req.machine_type,
        ai_analysis=ai_result,
        status="신고됨",
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    # 텔레그램 알림 발송 (설정 시)
    try:
        ai_analysis = json.loads(report.ai_analysis) if report.ai_analysis else {}
        hazard_type = ai_analysis.get("hazard_type", "")
        notify_report_submitted(report.id, report.content, hazard_type)
    except Exception as e:
        print(f"[Telegram] 신고 알림 실패: {e}")

    return HazardReportResponse(
        id=report.id,
        workplace_id=report.workplace_id,
        content=report.content,
        machine_type=report.machine_type,
        reporter_name=report.reporter_name,
        ai_analysis=report.ai_analysis,
        status=report.status,
        created_at=report.created_at,
    )


@app.get("/api/reports")
def list_reports(
    workplace_id: int,
    status: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """사업장별 위험 신고 목록"""
    query = db.query(HazardReport).filter(HazardReport.workplace_id == workplace_id)
    if status:
        query = query.filter(HazardReport.status == status)
    reports = query.order_by(HazardReport.created_at.desc()).all()
    return [
        {
            "id": r.id,
            "content": r.content,
            "machine_type": r.machine_type,
            "status": r.status,
            "ai_analysis": r.ai_analysis,
            "created_at": r.created_at.isoformat(),
        }
        for r in reports
    ]


@app.post("/api/reviews", response_model=ManagerReviewResponse)
def review_and_decide(req: ManagerReviewRequest, db: Session = Depends(get_db)):
    """
    관리자가 위험 정도를 결정하고 감소대책을 확정한다.
    """
    report = db.query(HazardReport).get(req.report_id)
    if not report:
        raise HTTPException(404, f"신고 ID {req.report_id} 없음")

    if report.status not in ("신고됨", "검토중", "확인필요"):
        raise HTTPException(400, f"상태 {report.status}에서는 검토 불가")

    # 작용 항목(ActionItem)도 함께 생성
    due_date_dt = None
    if req.due_date:
        try:
            due_date_dt = datetime.fromisoformat(req.due_date)
        except:
            pass

    action = ActionItem(
        report_id=report.id,
        assigned_to=req.assigned_to or "미지정",
        task_description=req.reduction_measures,
        due_date=due_date_dt,
        status="미조치",
    )
    db.add(action)

    # 신고 상태 업데이트
    report.status = "확정"
    report.reviewed_at = datetime.now(timezone.utc)
    report.decided_at = datetime.now(timezone.utc)

    db.commit()

    # 텔레그램 알림 발송 (설정 시)
    try:
        notify_review_decided(
            report.id,
            req.risk_level,
            req.reduction_measures,
            req.assigned_to,
            req.due_date,
        )
    except Exception as e:
        print(f"[Telegram] 검토 알림 실패: {e}")

    return ManagerReviewResponse(
        report_id=report.id,
        risk_level=req.risk_level,
        reduction_measures=req.reduction_measures,
        assigned_to=req.assigned_to,
        due_date=req.due_date,
        status=report.status,
        reviewed_at=report.reviewed_at,
        decided_at=report.decided_at,
    )


@app.post("/api/actions/complete", response_model=ActionCompleteResponse)
def complete_action(req: ActionCompleteRequest, db: Session = Depends(get_db)):
    """
    조치 완료 처리. Telegram 알림 발송(설정 시).
    """
    report = db.query(HazardReport).get(req.report_id)
    if not report:
        raise HTTPException(404, f"신고 ID {req.report_id} 없음")

    # 해당 신고의 미조치 액션 항목 찾기
    actions = db.query(ActionItem).filter(
        ActionItem.report_id == req.report_id,
        ActionItem.status == "미조치",
    ).all()

    for action in actions:
        action.status = "완료"
        action.completed_at = datetime.now(timezone.utc)

    report.status = "완료"
    report.closed_at = datetime.now(timezone.utc)

    db.commit()

    # 텔레그램 알림 발송 (설정 시)
    try:
        notify_action_completed(report.id)
    except Exception as e:
        print(f"[Telegram] 조치완료 알림 실패: {e}")

    return ActionCompleteResponse(
        report_id=report.id,
        status=report.status,
        completed_at=report.closed_at,
    )


@app.get("/api/undecided")
def list_undecided(db: Session = Depends(get_db)):
    """미조치 항목 목록 → TBM 안건 자동 등록용"""
    reports = db.query(HazardReport).filter(
        HazardReport.status.in_(["신고됨", "검토중", "확인필요", "확정"])
    ).all()
    return [
        {
            "id": r.id,
            "content": r.content,
            "machine_type": r.machine_type,
            "status": r.status,
            "risk_level": None,  # 결정 전이면 없음
        }
        for r in reports
    ]


# ---------- TBM 안건 자동 등록 ----------

@app.post("/api/tbm/schedule")
def schedule_tbm_today(db: Session = Depends(get_db)):
    """
    오늘 TBM 안건을 자동 등록한다.
    미조치 항목(신고됨·검토중·확인필요·확정)을 오늘 날짜의 TBM 안건으로 저장.
    외부 스케줄러(cron)에서 매일 호출하는 용도.
    """
    from datetime import datetime, timezone, timedelta

    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)

    # 미조치 항목 조회
    reports = db.query(HazardReport).filter(
        HazardReport.status.in_(["신고됨", "검토중", "확인필요", "확정"])
    ).all()

    if not reports:
        return {"message": "등록할 미조치 항목이 없습니다.", "count": 0}

    created = []
    for r in reports:
        # 이미 오늘 TBM 안건이 등록된 신고면 중복 방지
        existing = db.query(TBMSchedule).filter(
            TBMSchedule.from_report_id == r.id,
            TBMSchedule.date >= today,
            TBMSchedule.date < tomorrow,
        ).first()
        if existing:
            continue

        tbm = TBMSchedule(
            workplace_id=r.workplace_id,
            date=today,
            content=f"[{r.status}] {r.content[:100]}{'…' if len(r.content) > 100 else ''}",
            from_report_id=r.id,
            status="예정",
        )
        db.add(tbm)
        created.append({"id": tbm.id, "report_id": r.id, "content": tbm.content})

    db.commit()
    return {
        "message": f"오늘 TBM 안건 {len(created)}건 등록 완료",
        "count": len(created),
        "items": created,
    }


@app.get("/api/tbm/today")
def get_tbm_today(db: Session = Depends(get_db)):
    """오늘 예정된 TBM 안건 목록"""
    from datetime import datetime, timezone, timedelta

    now = datetime.now(timezone.utc)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)

    schedules = db.query(TBMSchedule).filter(
        TBMSchedule.date >= today,
        TBMSchedule.date < tomorrow,
    ).order_by(TBMSchedule.date).all()

    return [
        {
            "id": s.id,
            "workplace_id": s.workplace_id,
            "date": s.date.isoformat(),
            "content": s.content,
            "from_report_id": s.from_report_id,
            "status": s.status,
        }
        for s in schedules
    ]



# ---------- 관리자 대시보드 ----------

@app.get("/api/dashboard")
def get_dashboard(db: Session = Depends(get_db)):
    """
    관리자 대시보드 요약 정보.
    - 전체 신고 건수
    - 미조치(검토 필요) 건수
    - 확정됐으나 조치 미완료 건수
    - 조치 완료 건수
    - 오늘 TBM 안건 수
    - 최근 신고 목록
    - 이번 주 통계
    """
    from datetime import datetime, timezone, timedelta

    now = datetime.now(timezone.utc)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = today_start - timedelta(days=now.weekday())

    total = db.query(HazardReport).count()
    undecided = db.query(HazardReport).filter(
        HazardReport.status.in_(["신고됨", "검토중", "확인필요"])
    ).count()
    pending_actions = db.query(ActionItem).filter(ActionItem.status == "미조치").count()
    completed = db.query(HazardReport).filter(HazardReport.status == "완료").count()

    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)
    today_tbm = db.query(TBMSchedule).filter(
        TBMSchedule.date >= today,
        TBMSchedule.date < tomorrow,
    ).count()

    recent = db.query(HazardReport).order_by(
        HazardReport.created_at.desc()
    ).limit(8).all()
    recent_reports = [
        {
            "id": r.id,
            "content": r.content[:80],
            "machine_type": r.machine_type,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in recent
    ]

    week_reports = db.query(HazardReport).filter(
        HazardReport.created_at >= week_start
    ).all()
    week_new = len(week_reports)
    week_decided = sum(1 for r in week_reports if r.status == "확정")
    week_completed = sum(1 for r in week_reports if r.status == "완료")

    return {
        "total_reports": total,
        "undecided_count": undecided,
        "pending_count": pending_actions,
        "completed_count": completed,
        "today_tbm_count": today_tbm,
        "recent_reports": recent_reports,
        "week_stats": {
            "new_this_week": week_new,
            "decided_this_week": week_decided,
            "completed_this_week": week_completed,
        },
    }



# ---------- 임시: 상태 변경 (테스트용) ----------

@app.post("/api/admin/set-status")
def set_report_status(req: dict, db: Session = Depends(get_db)):
    """
    관리자의 검토중/확인필요 상태 설정을 위한 임시 엔드포인트.
    실제 서비스에서는 검토 API를 통해 상태 변경.
    테스트용으로만 사용.
    """
    report_id = req.get("report_id")
    new_status = req.get("status")
    
    if not report_id or not new_status:
        raise HTTPException(400, "report_id와 status 필요")
    
    valid_statuses = ["신고됨", "검토중", "확인필요", "확정", "완료"]
    if new_status not in valid_statuses:
        raise HTTPException(400, f"유효하지 않은 상태: {new_status}")
    
    report = db.query(HazardReport).get(report_id)
    if not report:
        raise HTTPException(404, f"신고 ID {report_id} 없음")
    
    report.status = new_status
    db.commit()
    
    return {"id": report.id, "status": report.status, "message": f"상태 변경 완료: {new_status}"}

@app.post("/api/telegram/setup-webhook")
def setup_telegram_webhook_manual():
    """텔레그램 웹훅 URL 수동 등록 엔드포인트"""
    from telegram import setup_webhook
    result = setup_webhook()
    if not result.get("ok"):
        raise HTTPException(400, result.get("error", "웹훅 등록 실패"))
    return result


# ---------- 임시: 데이터 전체 삭제 (테스트용) ----------

@app.post("/api/admin/clear-all")
def clear_all_data(db: Session = Depends(get_db)):
    """
    테스트용: 모든 신고, 액션 아이템, TBM 스케줄을 삭제한다.
    주의: 실제 서비스에서는 사용 금지.
    """
    from telegram import router as _telegram_router  # noqa: F401

    # ActionItem 먼저 삭제 (FK 제약)
    db.query(ActionItem).delete()
    # TBM 스케줄 삭제
    db.query(TBMSchedule).delete()
    # 신고 삭제
    db.query(HazardReport).delete()
    db.commit()
    return {"message": "모든 데이터 삭제 완료", "deleted": True}


@app.get("/api/telegram/test")
def telegram_test():
    """Telegram 봇 연동 테스트"""
    if os.getenv("TELEGRAM_BOT_TOKEN"):
        return {"message": "Telegram 봇 토큰 설정됨", "chat_id": os.getenv("TELEGRAM_CHAT_ID", "미설정")}
    return {"message": "Telegram 봇 토큰이 설정되지 않았습니다."}


# ---------- 프론트엔드 서빙 (간편 시작용) ----------

@app.get("/", response_class=HTMLResponse)
def index():
    """간단한 진입 페이지 — 프론트 파일이 없으면 안내"""
    frontend_index = os.path.join(static_dir, "index.html")
    if os.path.isfile(frontend_index):
        return FileResponse(frontend_index)
    return HTMLResponse("""
    <!DOCTYPE html>
    <html lang="ko">
    <head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>세이프원 MVP</title>
    <style>
      body { font-family: sans-serif; max-width: 600px; margin: 40px auto; padding: 0 20px; }
    </style>
    </head>
    <body>
      <h1>세이프원 MVP</h1>
      <p>백엔드 정상 동작 중. 프론트엔드 파일을 <code>frontend/index.html</code>에 배치하세요.</p>
      <h2>빠른 테스트</h2>
      <form action="/api/report" method="post">
        <label>사업장 ID: <input name="workplace_id" value="1"></label><br><br>
        <label>신고 내용: <textarea name="content" required style="min-height:80px">컨베이어 덮개가 빠져서 끼임 위험이 있습니다.</textarea></label><br><br>
        <label>기계 유형: <input name="machine_type" value="컨베이어"></label><br><br>
        <button type="submit">신고 제출</button>
      </form>
      <p><a href="/api/reports?workplace_id=1">신고 목록 보기 (JSON)</a></p>
    </body>
    </html>
    """)



# ---------- ActionItem 조회 (테스트용) ----------

@app.get("/api/admin/action-items")
def list_action_items(workplace_id: int, report_id: Optional[int] = None, db: Session = Depends(get_db)):
    """
    ActionItem 목록 조회.
    workplace_id 필수, report_id 선택 (특정 신고만).
    """
    query = db.query(ActionItem).join(HazardReport).filter(
        HazardReport.workplace_id == workplace_id
    )
    if report_id:
        query = query.filter(ActionItem.report_id == report_id)
    items = query.all()
    return [
        {
            "id": a.id,
            "report_id": a.report_id,
            "task_description": a.task_description,
            "assigned_to": a.assigned_to,
            "due_date": a.due_date.isoformat() if a.due_date else None,
            "status": a.status,
            "completed_at": a.completed_at.isoformat() if a.completed_at else None,
        }
        for a in items
    ]


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)


# ---------- TBM 대본 생성 ----------
@app.get("/api/tbm/script")
def generate_tbm_script(db: Session = Depends(get_db)):
    """오늘 TBM 대본을 생성한다."""
    from datetime import datetime, timezone, timedelta
    
    now = datetime.now(timezone.utc)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = today + timedelta(days=1)
    
    # 오늘 TBM 안건 가져오기
    tbm_schedules = db.query(TBMSchedule).filter(
        TBMSchedule.date >= today,
        TBMSchedule.date < tomorrow,
    ).order_by(TBMSchedule.date).all()
    
    # 미조치 신고 (위험성평가용)
    open_reports = db.query(HazardReport).filter(
        HazardReport.status.in_(['신고됨', '검토중', '확인필요', '확정'])
    ).all()
    
    # 대본 생성용 컨텍스트 구성
    tbm_context = []
    for s in tbm_schedules:
        tbm_context.append(f"- {s.content}")
    
    report_context = []
    for r in open_reports[:5]:  # 최대 5건
        report_context.append(f"- [{r.status}] {r.content}")
    
    # Solar에 대본 생성 요청
    try:
        from solar import get_client
        client = get_client()
        
        prompt = f"""당신은 50인 미만 제조업 사업장의 안전관리자입니다.
오늘 아침 작업 전 TBM(Tool Box Meeting) 대본을 작성해주세요.

[오늘 TBM 안건]
{chr(10).join(tbm_context) if tbm_context else '- 오늘 특별히 보고할 아차사고는 없습니다.'}

[미조치 위험 신고 (검토 필요)]
{chr(10).join(report_context) if report_context else '- 현재 미조치 위험이 없습니다.'}

다음 형식으로 대본을 작성해주세요:
1. 인사 및 오늘 작업 개요 (1분)
2. 오늘 TBM 안건 설명 (1~2분)
3. 미조치 위험 안내 (1분)
4. 안전 수칙 강조 (1분)
5. 마무리 (30초)

전체 3~5분 분량, 구어체로, 관리자가 읽기 쉽게 작성해주세요.
"""
        
        script = client.chat_completion(
            messages=[{"role": "user", "content": prompt}],
            max_tokens=2000,
            temperature=0.7,
        )
        
        return {
            "script": script,
            "generated_at": now.isoformat(),
            "tbm_count": len(tbm_schedules),
            "open_report_count": len(open_reports),
        }
    except Exception as e:
        return {
            "script": f"[TBM 대본 생성 실패] {str(e)}",
            "generated_at": now.isoformat(),
            "error": str(e),
        }
