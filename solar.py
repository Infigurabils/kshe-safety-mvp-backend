"""
Solar Pro 4 API 호출 모듈
Upstage Solar API (OpenAI 호환) 사용
모델: solar-pro4
"""
import os
import time
from typing import Optional
import requests
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    upstage_api_key: str = ""
    base_url: str = "https://api.upstage.ai/v1"
    model: str = "solar-pro4"
    max_tokens: int = 2048
    timeout: float = 60.0

    # env_file 경로를 환경변수(ENV_FILE)로 오버라이드 가능하게 설정
    # 미설정 시 기본값(Hermes .env) 사용 — 로컬 경로 하드코딩 제거 권장:
    #   다른 환경에서 실행 시 ENV_FILE에 .env 경로 지정 또는 UPSTAGE_API_KEY 환경변수 설정
    _env_file_path = os.environ.get("ENV_FILE", "").strip() or "C:/Users/KangChaeUn/AppData/Local/hermes/.env"

    model_config = {
        "env_file": _env_file_path,
        "env_file_encoding": "utf-8",
        "extra": "ignore",
        "env_prefix": "",
        "case_sensitive": False,
    }


settings = Settings()


def get_client():
    """OpenAI 호환 클라이언트 반환 (requests 기반, 가볍게)"""
    return _SolarClient(settings, settings.upstage_api_key)


class _SolarClient:
    def __init__(self, settings: Settings, api_key: str):
        self.settings = settings
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        })

    def chat_completion(self, messages, model=None, max_tokens=None, temperature=0.0, **kwargs):
        """단일 chat completion 호출"""
        model = model or self.settings.model
        max_tokens = max_tokens or self.settings.max_tokens

        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            **kwargs,
        }
        # 'reasoning' 등 추가 파라미터는 kwargs로 전달

        for attempt in range(3):
            try:
                resp = self.session.post(
                    f"{self.settings.base_url}/chat/completions",
                    json=payload,
                    timeout=self.settings.timeout,
                )
                resp.raise_for_status()
                data = resp.json()
                return data["choices"][0]["message"]["content"]
            except requests.RequestException as e:
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)

    def completions_stream(self, messages, **kwargs):
        """스트리밍 (필요 시)"""
        raise NotImplementedError("스트리밍은 추후 구현")


def analyze_hazard_report(
    report_text: str,
    tracked_safety_rules: list[str],
) -> str:
    """
    현장 직원의 위험 신고 텍스트를 받아 AI 분석을 수행한다.
    
    반환:
      - 위험 유형 분류
      - 위험성평가 항목 초안
      - 관련 법령·KOSHA Guide 근거 인용
      - 근거 불충분 시 "확인 필요" 표시
    
    규칙: AI가 위험 정도나 조치 필요성을 단정하지 않는다.
    """
    rules_context = "\n\n".join(tracked_safety_rules)
    
    system_prompt = """당신은 50인 미만 제조업 사업장의 안전관리 보조 AI입니다.

현장 직원이 신고한 위험 내용을 분석하고, 위험성평가 초안을 작성합니다.

출력 형식 (JSON):
{
  "hazard_type": "위험 유형 (예: 끼임, 추락, 감전, 화학물질 등)",
  "description": "신고 내용 요약",
  "risk_items": [
    {
      "item": "위험성평가 항목",
      "current_state": "현재 상태 설명",
      "risk_level_draft": "초안 위험 정도 (manager_decision 필요: 낮음/보통/높음 중 하나로 초안을 제시하되, 최종 결정은 아님을 명시)",
      "evidence": "산업안전보건기준에 관한 규칙 또는 KOSHA Guide 근거 조문 (없으면 '확인 필요')",
      "reduction_measures": ["감소대책 초안"],
      "needs_confirmation": true/false  // 근거가 불충분하면 true
    }
  ],
  "needs_manager_review": true  // 항상 true (관리자 검토 필요)
}

중요 규칙:
- 근거가 불충분하면 "확인 필요"로 표시하고, 위험 정도나 조치 필요성을 단정하지 않는다.
- 위험 정도 최종 결정과 조치 완료 확인은 관리자가 수행한다. AI는 초안만 제공한다.
- 산업안전보건법 및 KOSHA Guide 근거를 가능한 한 제시한다.
- 출력은 항상 위 JSON 형식 하나로만 반환한다. 다른 설명이나 마크다운을 붙이지 않는다.
"""

    user_prompt = f"""다음 현장 직원의 위험 신고를 분석하고 위험성평가 초안을 작성해주세요.

신고 내용:
{report_text}

참고 근거 (산업안전보건기준에 관한 규칙 및 KOSHA Guide 일부):
{rules_context}

위 신고 내용과 참고 근거를 바탕으로 JSON 형식의 위험성평가 초안을 작성하세요."""

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    client = get_client()
    return client.chat_completion(messages, temperature=0.0)


if __name__ == "__main__":
    # 테스트: API 연동 확인
    test_messages = [
        {"role": "system", "content": "간단하게 인사해 주세요."},
        {"role": "user", "content": "안녕하세요, 테스트입니다."},
    ]
    try:
        result = get_client().chat_completion(test_messages, max_tokens=64)
        print("Solar Pro 4 연동 성공!")
        print("응답:", result[:200])
    except Exception as e:
        print("연동 실패:", e)
