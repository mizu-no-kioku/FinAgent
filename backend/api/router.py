
# API 路由总入口

from fastapi import APIRouter
from backend.api.v1 import auth, fin_qa, verification, compliance, diligence, unified_chat

api_router = APIRouter()                              # 总路由

# 把每个子 router 带前缀 + 标签聚合进来
api_router.include_router(auth.router,          prefix="/auth",      tags=["认证"])

api_router.include_router(unified_chat.router,  prefix="/chat",      tags=["AI助手"])   # 统一入口

api_router.include_router(fin_qa.router,        prefix="/fin-qa",    tags=["财务制度问答"])

api_router.include_router(verification.router,  prefix="/verification", tags=["财务数据核验"])

api_router.include_router(compliance.router,    prefix="/compliance", tags=["合规风险审查"])

api_router.include_router(diligence.router,     prefix="/diligence", tags=["智能尽调"])
