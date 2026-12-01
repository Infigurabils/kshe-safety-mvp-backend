#!/bin/bash
# Railway 백엔드 시작 스크립트
# PORT는 Railway가 자동으로 설정
uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}
