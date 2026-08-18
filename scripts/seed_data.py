# scripts/seed_data.py
# 执行：python scripts/seed_data.py
# 用途：灌入 FinAgent 本地开发测试账号

import asyncio
import uuid
import os
# from dotenv import load_dotenv      # python-dotenv：从 .env 文件加载环境变量
import asyncpg                       # PostgreSQL 异步驱动（脚本直接用它，简单直接）
from passlib.context import CryptContext
from backend.config import get_settings
# 兼容性补丁：同 auth.py，让 passlib 能读到 bcrypt 版本
import bcrypt as _b, types as _t
if not hasattr(_b, "__about__"):
    _b.__about__ = _t.SimpleNamespace(__version__=getattr(_b, "__version__", "4.x"))

# load_dotenv(".env.local")            # 从项目根目录的 .env.local 读配置（在根目录运行本脚本）
settings = get_settings()
# 用环境变量拼出 asyncpg 的连接串（注意 asyncpg 用的是 postgresql:// 而非 +asyncpg）
DB_DSN = (
    f"postgresql://{settings.db_user}:{settings.db_password}"
    f"@{settings.db_host}:{settings.db_port}"
    f"/{settings.db_name}"
)
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
TENANT_ID = "tenant_default"


async def seed_users():
    """灌入 4 个测试账号（已存在则跳过）。"""
    conn = await asyncpg.connect(DB_DSN)             # 连接数据库
    print("✅ 数据库连接成功，开始灌入测试账号...")
    try:
        users = [
            {"username": "admin",     "email": "admin@finagent.local",     "pwd": "Admin@123456",   "role": "admin"},
            {"username": "auditor01", "email": "auditor01@finagent.local", "pwd": "Auditor@123456", "role": "teacher"},
            {"username": "analyst01", "email": "analyst01@finagent.local", "pwd": "Analyst@123456", "role": "student"},
            {"username": "analyst02", "email": "analyst02@finagent.local", "pwd": "Analyst@123456", "role": "student"},
        ]
        for u in users:
            await conn.execute(
                """
                INSERT INTO users (id, tenant_id, username, email, password_hash, role)
                VALUES ($1, $2, $3, $4, $5, $6)
                ON CONFLICT (tenant_id, email) DO NOTHING
                """,
                str(uuid.uuid4()), TENANT_ID, u["username"], u["email"],
                pwd_context.hash(u["pwd"]),          # 存哈希，绝不存明文
                u["role"],
            )
        print(f"✅ 测试账号灌入完成（{len(users)} 个，已存在则跳过）：")
        print("   admin@finagent.local      / Admin@123456")
        print("   auditor01@finagent.local  / Auditor@123456（复核人）")
        print("   analyst01@finagent.local  / Analyst@123456（财务人员）")
        print("   analyst02@finagent.local  / Analyst@123456（财务人员）")
    finally:
        await conn.close()                           # 无论成败都关闭连接


if __name__ == "__main__":
    asyncio.run(seed_users())
