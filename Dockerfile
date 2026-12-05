FROM python:3.12-slim

# 콜드 스타트 개선: PYTHONDONTWRITEBYTECODE 를 켜두면 매 기동마다 60여 개 모듈을
# 바이트코드로 다시 컴파일한다. 빌드 단계에서 .pyc 를 미리 만들어 두고 런타임에는
# 그대로 사용한다(아래 compileall). PYTHONUNBUFFERED 는 로그 즉시 출력을 위해 유지.
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# 비root 사용자로 실행 (컨테이너 탈출/파일 변조 피해 최소화)
RUN groupadd --system --gid 10001 app \
 && useradd  --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app

COPY --chown=app:app . .

# 빌드 시점에 바이트코드(.pyc)를 미리 생성 → 콜드 스타트 시 재컴파일 비용 제거.
# 실패해도 이미지 빌드는 계속한다(최적화 항목이므로 서비스 가용성 우선).
RUN python -m compileall -q app || true

# SQLite 개발/테스트용 쓰기 경로. 운영은 SAJU_DATABASE_URL(PostgreSQL) 사용.
RUN mkdir -p /app/data && chown app:app /app/data

USER app

EXPOSE 8000

# exec 형식: SIGTERM 이 uvicorn 에 직접 전달되어 Cloud Run 에서 정상 종료됨
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
