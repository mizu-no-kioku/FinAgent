"""
把「标准财务核验项目」（检查项 + 核验规则）灌进数据库
verification_projects / verification_items / verification_point_rules。

用法：
    python scripts/seed_standard_verification.py
"""
import asyncio
import json

from sqlalchemy import text
from backend.dependencies import AsyncSessionLocal

TENANT = "tenant_default"

PROJECT_ID = "e0000001-0000-0000-0000-000000000001"
ITEM = {
    1: "e0000001-0000-0000-0000-0000000000a1",
    2: "e0000001-0000-0000-0000-0000000000a2",
    3: "e0000001-0000-0000-0000-0000000000a3",
    4: "e0000001-0000-0000-0000-0000000000a4",
    5: "e0000001-0000-0000-0000-0000000000a5",
}

# ── 标准核验项目：2026 年 Q2 财务报表核验（5 项，总分 35）────────
ITEMS = [
    # (no, type, content, expected_value, score, risk_tag)
    (1, "rule_check",
     "资产负债表平衡关系：资产总计 = 负债合计 + 所有者权益合计。",
     "资产 = 负债 + 所有者权益", 5, "勾稽一致性"),
    (2, "rule_check",
     "利润表与资产负债表勾稽：期末未分配利润 = 期初未分配利润 + 本期净利润（扣除分配）。",
     "未分配利润勾稽公式", 6, "勾稽一致性"),
    (3, "rule_check",
     "现金流量表净额勾稽：经营/投资/筹资活动现金流量净额之和 = 现金及现金等价物净增加额。",
     "现金流量勾稽公式", 4, "勾稽一致性"),
    (4, "reasoning",
     "收入与成本匹配性：主营业务收入、主营业务成本及毛利率是否符合行业水平，是否存在异常波动。",
     "", 10, "收入确认"),
    (5, "anomaly",
     "异常波动识别：识别应收账款、存货、营业收入等科目的同比/环比异常波动，评估风险程度。",
     json.dumps(["营收同比波动超过30%", "应收账款周转率异常下降"], ensure_ascii=False),
     10, "异常波动"),
]

RULES = [
    (ITEM[1], "资产总计与负债+所有者权益合计差额应为 0（允许 0.01 舍入误差）", 5),
    (ITEM[2], "未分配利润勾稽关系应成立（含本期净利润与股利分配）", 6),
    (ITEM[3], "三类现金流量净额之和应等于现金净增加额", 4),
]


async def main():
    async with AsyncSessionLocal() as session:
        await session.execute(
            text("DELETE FROM verification_projects WHERE id = :id"), {"id": PROJECT_ID}
        )
        await session.execute(
            text("""INSERT INTO verification_projects
                        (id, tenant_id, title, description, category, is_active)
                    VALUES (:id, :tenant, :title, :desc, :category, TRUE)"""),
            {
                "id": PROJECT_ID, "tenant": TENANT,
                "title": "2026 年 Q2 财务报表核验（标准核验项目）",
                "desc": "覆盖勾稽关系、收入成本匹配与异常波动识别，总分 35",
                "category": "financial_statement",
            },
        )

        for no, itype, content, expected, score, tag in ITEMS:
            await session.execute(
                text("""INSERT INTO verification_items
                            (id, tenant_id, project_id, item_no, item_type,
                             content, expected_value, score, risk_tag)
                        VALUES (:id, :tenant, :project_id, :no, :itype,
                                :content, :expected, :score, :tag)"""),
                {
                    "id": ITEM[no], "tenant": TENANT, "project_id": PROJECT_ID,
                    "no": no, "itype": itype, "content": content,
                    "expected": expected, "score": score, "tag": tag,
                },
            )

        for item_id, desc, pts in RULES:
            await session.execute(
                text("""INSERT INTO verification_point_rules
                            (item_id, rule_desc, rule_score, is_active)
                        VALUES (:item_id, :desc, :pts, TRUE)"""),
                {"item_id": item_id, "desc": desc, "pts": pts},
            )

        await session.commit()

        total = (await session.execute(
            text("SELECT SUM(score) FROM verification_items WHERE project_id = :id"),
            {"id": PROJECT_ID})).scalar()
        n_items = (await session.execute(
            text("SELECT COUNT(*) FROM verification_items WHERE project_id = :id"),
            {"id": PROJECT_ID})).scalar()
        n_rules = (await session.execute(
            text("SELECT COUNT(*) FROM verification_point_rules WHERE item_id IN (:i1,:i2,:i3)"),
            {"i1": ITEM[1], "i2": ITEM[2], "i3": ITEM[3]})).scalar()

    print(f"✅ 已写入标准核验项目：project_id={PROJECT_ID}")
    print(f"   检查项 {n_items} 项，总分 {total}；核验规则 {n_rules} 条")
    print("   把测试脚本里的 project_id 设成上面这个，即可提交财务数据核验")


if __name__ == "__main__":
    asyncio.run(main())
