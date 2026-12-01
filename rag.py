"""
RAG 지식 베이스 — 공식 문서 기반
- 산업안전보건기준에 관한 규칙 (고용노동부령 제00450호, 2026.3.2)
- 사업장 위험성평가에 관한 지침 (고용노동부고시 제2026-73호, 2026.11.4)
- 보도자료: 위험성평가 고시 발령 및 제도 개편 사항 안내 (2026.11.4)
"""
import os
import re

# official 문서 경로
RAG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rag", "official")
RULES_FILE = os.path.join(RAG_DIR, "규칙.txt")
GOSI_FILE = os.path.join(RAG_DIR, "고시.txt")
BOREPORT_FILE = os.path.join(RAG_DIR, "보도자료.txt")


def _load_file(path: str) -> str:
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return ""


def _extract_rules_sections(text: str) -> str:
    """산업안전보건기준에 관한 규칙에서 기계·기구 안전 관련 핵심 섹션 추출"""
    sections = []
    
    # 제1장 기계·기구 및 그 밖의 설비에 의한 위험예방 (제816조 부근)
    idx_start = text.find("제1장 기계ㆍ기구 및 그 밖의 설비에 의한 위험예방")
    if idx_start >= 0:
        sections.append(text[idx_start:idx_start + 12000])
    
    # 제42조~제48조 — 추락 방지, 개구부 방호, 울타리
    for keyword in ["제42조(추락의 방지)", "제43조(개구부 등의 방호 조치)", "제44조(안전대의 부착설비)", "제45조(지붕 위에서의 위험 방지)", "제48조(울타리의 설치)"]:
        idx = text.find(keyword)
        if idx >= 0:
            sections.append(text[idx:idx + 1500])
    
    # 제20조 — 출입 금지, 울타리
    idx = text.find("제20조(출입의 금지 등)")
    if idx >= 0:
        sections.append(text[idx:idx + 800])
    
    # 제276조~제287조 — 보호구
    for keyword in ["제276조(보호구의 지급 등)", "물체에의 끼임", "물체의 낙하"]:
        idx = text.find(keyword)
        if idx >= 0:
            section = text[max(0, idx-200):idx+800]
            sections.append(section)
    
    # 제872조~제886조 — 분쇄기, 압력용기 등 방호장치
    for keyword in ["제872조(분쇄기등의 위험 방지)", "제885조(압력용기등의 위험 방지)"]:
        idx = text.find(keyword)
        if idx >= 0:
            sections.append(text[idx:idx + 1200])
    
    return "\n\n".join(sections)


def _extract_gosi_sections(text: str) -> str:
    """사업장 위험성평가에 관한 지침에서 핵심 섹션 추출"""
    sections = []
    
    for keyword, limit in [
        ("제1조(목적)", 600),
        ("제2조(정의)", 800),
        ("제5조(실시 주체)", 600),
        ("제6조(근로자 참여)", 800),
        ("제7조(근로자대표 참여)", 800),
    ]:
        idx = text.find(keyword)
        if idx >= 0:
            sections.append(text[idx:idx + limit])
    
    # 실시 시기 관련
    for keyword in ["최초평가", "수시평가", "정기평가"]:
        idx = text.find(keyword)
        if idx >= 0:
            sections.append(text[max(0, idx-100):idx+400])
    
    # 위험성평가 방법
    idx = text.find("위험성평가의 방법")
    if idx >= 0:
        sections.append(text[max(0, idx-200):idx+600])
    
    return "\n\n".join(sections)


def _extract_boreport_sections(text: str) -> str:
    """보도자료에서 핵심 내용 추출"""
    sections = []
    
    # 과태료
    idx = text.find("과태료")
    if idx >= 0:
        sections.append(text[max(0, idx-300):idx+1200])
    
    # 노동자대표 참여
    idx = text.find("노동자대표 참여")
    if idx >= 0:
        sections.append(text[max(0, idx-200):idx+600])
    
    # 실시 시기 개편
    idx = text.find("최초 작업 시작 전")
    if idx >= 0:
        sections.append(text[max(0, idx-200):idx+600])
    
    # 노동자 사전 공유
    idx = text.find("사전")
    if idx >= 0:
        sections.append(text[max(0, idx-200):idx+500])
    
    # 모바일 지원
    idx = text.find("모바일")
    if idx >= 0:
        sections.append(text[max(0, idx-200):idx+400])
    
    return "\n\n".join(sections)


# ---------- 공식 문서 로드 ----------

_rules_raw = _load_file(RULES_FILE)
_gosi_raw = _load_file(GOSI_FILE)
_boreport_raw = _load_file(BOREPORT_FILE)

RULES_SECTIONS = _extract_rules_sections(_rules_raw) if _rules_raw else ""
GOSI_SECTIONS = _extract_gosi_sections(_gosi_raw) if _gosi_raw else ""
BOREPORT_SECTIONS = _extract_boreport_sections(_boreport_raw) if _boreport_raw else ""

ALL_RULES = f"""[산업안전보건기준에 관한 규칙 (고용노동부령 제00450호, 2026.3.2)]

{RULES_SECTIONS}

---

[사업장 위험성평가에 관한 지침 (고용노동부고시 제2026-73호, 2026.11.4) — 전부개정]

{GOSI_SECTIONS}

---

[보도자료: 위험성평가 고시 발령 및 제도 개편 사항 안내 (2026.11.4)]

{BOREPORT_SECTIONS}
"""


def search_rules(query: str, top_k: int = 3) -> list[str]:
    """
    키워드 기반 RAG 검색 (공식 문서에서 관련 섹션 찾기)
    query와 관련된 규칙·지침·보도자료 조각을 반환한다.
    """
    query_lower = query.lower()
    results = []
    
    # 문장을 단위로 분할
    sentences = re.split(r'(?<=[.!?]\s)\s+', ALL_RULES)
    
    for sent in sentences:
        if not sent.strip():
            continue
        sent_lower = sent.lower()
        query_words = re.findall(r'\w+', query_lower)
        matched = False
        for w in query_words:
            if len(w) >= 2 and w in sent_lower:
                matched = True
                break
        if matched:
            results.append(sent.strip())
    
    if results:
        return results[:top_k]
    
    # 매칭 없으면 전체 중 초반부 일부를 반환
    return [ALL_RULES[:2000]]


if __name__ == "__main__":
    print("=== RAG 검색 테스트 (공식 문서 기반) ===")
    print(f"규칙 글자 수: {len(_rules_raw):,}")
    print(f"고시 글자 수: {len(_gosi_raw):,}")
    print(f"보도자료 글자 수: {len(_boreport_raw):,}")
    print(f"전체 RAG 컨텍스트 글자 수: {len(ALL_RULES):,}")
    print()
    for q in ["프레스 안전장치", "컨베이어 끼임", "추락 방지", "지게차 안전", "근로자 참여", "과태료"]:
        print(f"\n쿼리: {q}")
        for r in search_rules(q, top_k=2):
            print(f"  - {r[:150]}...")
        print()
