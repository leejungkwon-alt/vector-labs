# app/api/v1/endpoints/app_config.py
"""
네이티브 앱 설정 (공개, 인증 불필요).

프론트가 앱 시작 시(계정 발급보다 먼저) 호출해 최소 버전을 확인한다.
응답에 사용자 정보는 포함하지 않는다.
"""
from fastapi import APIRouter
from fastapi.responses import Response

from app.ops.app_version import android_policy

router = APIRouter()


@router.get("/app-config")
def get_app_config():
    # 기능 off(최소 버전 미설정)면 android 키를 null 로 내려 프론트가 그대로 진행하게 한다.
    return {"android": android_policy()}
