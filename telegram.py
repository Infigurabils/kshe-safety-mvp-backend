"""
텔레그램 봇 알림 모듈
- send_notification: 채팅 ID로 메시지 전송
- 웹훅 엔드포인트: 텔레그램 업데이트 수신
- 알림 함수들: 신고/검토/조치완료 상황별 메시지
"""
import os
import requests
from typing import Optional
from fastapi import APIRouter, HTTPException, Request

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
TELEGRAM_WEBHOOK_URL = os.getenv("TELEGRAM_WEBHOOK_URL", "")

router = APIRouter()

# ---------- 기본 전송 ----------

def _send_message(chat_id: str, text: str) -> dict:
    """단일 메시지 전송 (Telegram Bot API)"""
    if not TELEGRAM_BOT_TOKEN:
        return {"ok": False, "error": "TELEGRAM_BOT_TOKEN 미설정"}
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {"chat_id": chat_id, "text": text}
    try:
        resp = requests.post(url, json=payload, timeout=10)
        return resp.json()
    except Exception as e:
        return {"ok": False, "error": str(e)}


def send_notification(message: str, chat_id: Optional[str] = None) -> bool:
    """알림 전송 (환경변수 채팅 ID 사용, 필요시 override)"""
    target = chat_id or TELEGRAM_CHAT_ID
    if not target:
        print("[Telegram] 채팅 ID가 없습니다.")
        return False
    if not message:
        return False
    result = _send_message(target, message)
    ok = result.get("ok", False)
    if not ok:
        print(f"[Telegram] 전송 실패: {result.get('error', '알 수 없음')}")
    return ok


# ---------- 상황별 알림 ----------

def notify_report_submitted(report_id: int, content: str, hazard_type: Optional[str] = None):
    """신고 접수 알림"""
    title = "📝 새 위험 신고 접수"
    text = f"{title} (ID: {report_id})\n\n"
    text += f"내용: {content[:200]}{'...' if len(content) > 200 else ''}\n"
    if hazard_type:
        text += f"AI 위험 유형: {hazard_type}\n"
    text += "\n검토 화면에서 확인하세요."
    return send_notification(text)


def notify_review_decided(report_id: int, risk_level: str, measures: str,
                          assigned_to: Optional[str] = None, due_date: Optional[str] = None):
    """검토·확정 알림"""
    title = "✅ 위험 검토·확정 완료"
    text = f"{title} (ID: {report_id})\n\n"
    text += f"위험 정도: {risk_level}\n"
    text += f"감소대책: {measures[:200]}{'...' if len(measures) > 200 else ''}\n"
    if assigned_to:
        text += f"담당자: {assigned_to}\n"
    if due_date:
        text += f"기한: {due_date}\n"
    return send_notification(text)


def notify_action_completed(report_id: int):
    """조치 완료 알림"""
    text = f"🎉 조치 완료 (신고 ID: {report_id})\n\n" \
           "해당 신고의 모든 조치 항목이 완료 처리되었습니다."
    return send_notification(text)


# ---------- 웹훅 ----------

@router.post("/webhook")
async def telegram_webhook(request: Request):
    """텔레그램 웹훅 수신 엔드포인트"""
    body = await request.json()
    # TODO: 수신된 업데이트 처리 (추후 확장)
    print(f"[Telegram] 웹훅 수신: {body}")
    return {"status": "ok"}


def setup_webhook() -> dict:
    """웹훅 URL 등록 (시작 시 또는 수동 호출)"""
    if not TELEGRAM_BOT_TOKEN:
        return {"ok": False, "error": "TELEGRAM_BOT_TOKEN 미설정"}
    if not TELEGRAM_WEBHOOK_URL:
        return {"ok": False, "error": "TELEGRAM_WEBHOOK_URL 미설정"}

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/setWebhook"
    payload = {"url": TELEGRAM_WEBHOOK_URL, "allowed_updates": ["message"]}
    try:
        resp = requests.post(url, json=payload, timeout=10)
        return resp.json()
    except Exception as e:
        return {"ok": False, "error": str(e)}
