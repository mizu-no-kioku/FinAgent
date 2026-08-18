# backend/agents/diligence/nodes.py

import asyncio
import json
import uuid

from langchain_core.messages import HumanMessage, AIMessage, SystemMessage, BaseMessage
from sqlalchemy import text

from backend.agents.diligence.state import (
    DiligenceState,
    DiligenceStage,
    AnswerQuality,
    DiligenceReport,
)
from backend.agents.diligence.prompts import (
    SYSTEM_PROMPT,
    OPENING_PROMPT,
    INTRO_EVAL_FIRST_PROMPT,
    CHECKPOINT_PROMPT,
    TOPIC_PROMPT,
    CLOSING_PROMPT,
    STAGE_TRANSITION_PROMPTS,
    EVALUATE_ANSWER_PROMPT,
    EVALUATE_THINK_PROMPT,
    GENERATE_REPORT_PROMPT,
    CHECKPOINT_GENERATE_PROMPT,
)
from backend.core.llm_factory import get_llm, get_structured_llm
from backend.core.memory import (
    build_thread_id, should_trigger_summary,
    compress_to_summary, trim_messages_to_window,
)
from backend.core.logger import get_logger
from backend.dependencies import AsyncSessionLocal

logger = get_logger(__name__)

DEFAULT_MAX_TURNS = 30
MAX_FOLLOWUP_PER_CHECKPOINT = 2

STAGE_MIN_TURNS = {
    DiligenceStage.DATA_COLLECTION.value: 1,
    DiligenceStage.INDICATOR_CHECK.value: 4,
    DiligenceStage.RISK_SCAN.value:       2,
    DiligenceStage.EXTERNAL_CHECK.value:  2,
}
STAGE_MAX_TURNS = {
    DiligenceStage.DATA_COLLECTION.value: 4,
    DiligenceStage.INDICATOR_CHECK.value: 10,
    DiligenceStage.RISK_SCAN.value:       10,
    DiligenceStage.EXTERNAL_CHECK.value:  6,
}


def _msg_text(msg: BaseMessage) -> str:
    content = msg.content
    if isinstance(content, list):
        return "".join(
            p.get("text", "") if isinstance(p, dict) else str(p)
            for p in content
        )
    return str(content)


async def _generate_checkpoints_by_llm(scope: str, count: int = 8) -> list:
    try:
        llm = get_llm("diligence", temperature=0.3)
        prompt = CHECKPOINT_GENERATE_PROMPT.format(position=scope, count=count)
        response = await llm.ainvoke([HumanMessage(content=prompt)])
        text = _msg_text(response).strip()
        if "```" in text:
            parts = text.split("```")
            for part in parts:
                stripped = part.strip()
                if stripped.startswith("json"):
                    stripped = stripped[4:].strip()
                if stripped.startswith("["):
                    text = stripped
                    break
        questions_raw = json.loads(text)
        result = []
        for i, q in enumerate(questions_raw):
            if not isinstance(q, dict) or not q.get("content"):
                continue
            result.append({
                "id":         f"llm_{i}",
                "content":    q["content"],
                "difficulty": q.get("difficulty", "medium"),
                "tags":       q.get("tags", [scope]),
                "asked":      False,
            })
        return result
    except Exception as e:
        logger.warning("generate_checkpoints_llm.failed", error=str(e))
        return []


async def load_context_node(state: DiligenceState) -> dict:
    student_id = state.get("student_id") or ""
    session_id = state.get("session_id") or ""
    if not student_id or not session_id:
        return {}
    thread_id = build_thread_id(student_id, session_id)
    is_first_turn = state.get("total_turn_count", 0) == 0
    updates: dict = {}

    async def _fetch_compliance(review_id: str) -> dict:
        try:
            async with AsyncSessionLocal() as s:
                result = await s.execute(
                    text("SELECT structured_data, summary FROM compliance_reviews WHERE id = :id"),
                    {"id": review_id},
                )
                row = result.mappings().fetchone()
            if row and row["structured_data"]:
                structured = (
                    row["structured_data"]
                    if isinstance(row["structured_data"], dict)
                    else json.loads(row["structured_data"])
                )
                parties = structured.get("parties", [])
                clauses = structured.get("clauses", [])
                amounts = structured.get("amount_items", [])
                topics = [
                    {"name": "当事方", "description": "；".join(
                        f"{p.get('role', '')}：{p.get('name', '')}" for p in parties[:5])},
                    {"name": "金额信息", "description": "；".join(
                        f"{a.get('item', '')}={a.get('amount', '')}" for a in amounts[:5])},
                    {"name": "关键条款", "description": "；".join(
                        f"{c.get('name', '')}：{c.get('content', '')[:50]}" for c in clauses[:5])},
                ]
                topics = [t for t in topics if t["description"]]
                return {
                    "source_topics": topics,
                    "source_summary": (row["summary"] if isinstance(row["summary"], str)
                                       else json.dumps(row["summary"], ensure_ascii=False)
                                       if row["summary"] else ""),
                }
        except Exception as e:
            logger.warning("load_context.compliance_load_failed", error=str(e))
        return {}

    async def _fetch_checkpoints(scope: str) -> list:
        try:
            async with AsyncSessionLocal() as s:
                result = await s.execute(
                    text("""
                        SELECT id, content, difficulty, tags
                        FROM diligence_questions
                        WHERE (target_scope = :scope OR target_scope = 'general')
                          AND is_active = TRUE
                        ORDER BY
                            CASE difficulty
                                WHEN 'medium' THEN 1
                                WHEN 'easy'   THEN 2
                                ELSE 3
                            END,
                            RANDOM()
                        LIMIT 20
                    """),
                    {"scope": scope},
                )
                rows = result.mappings().all()
            return [
                {
                    "id":         str(r["id"]),
                    "content":    r["content"],
                    "difficulty": r["difficulty"],
                    "tags":       r["tags"] if isinstance(r["tags"], list) else (r["tags"] or []),
                    "asked":      False,
                }
                for r in rows
            ]
        except Exception as e:
            logger.warning("load_context.checkpoint_bank_failed", error=str(e))
            return []

    async def _fetch_summary() -> str | None:
        try:
            async with AsyncSessionLocal() as s:
                result = await s.execute(
                    text("SELECT summary FROM diligence_sessions WHERE thread_id = :tid"),
                    {"tid": thread_id},
                )
                row = result.mappings().fetchone()
            return row["summary"] if row else None
        except Exception as e:
            logger.warning("load_context.summary_load_failed", error=str(e))
            return None

    if is_first_turn:
        updates.update({
            "current_stage":       DiligenceStage.DATA_COLLECTION.value,
            "stage_turn_count":    0,
            "total_turn_count":    0,
            "followup_count":      0,
            "topics_asked":        [],
            "last_answer_quality": AnswerQuality.ADEQUATE.value,
            "max_turns":           DEFAULT_MAX_TURNS,
            "report":              None,
            "should_summarize":    False,
            "source_topics":       state.get("source_topics") or [],
            "source_summary":      state.get("source_summary") or "",
        })

        compliance_review_id = state.get("compliance_review_id")
        scope = state.get("target_scope", "")

        async def _noop():
            return {}

        compliance_coro = _fetch_compliance(compliance_review_id) if compliance_review_id else _noop()
        db_coro         = _fetch_checkpoints(scope)
        llm_coro        = _generate_checkpoints_by_llm(scope)
        summary_coro    = _fetch_summary()

        compliance_data, db_checkpoints, llm_checkpoints, existing_summary = await asyncio.gather(
            compliance_coro, db_coro, llm_coro, summary_coro
        )

        if llm_checkpoints:
            checkpoint_bank = llm_checkpoints + db_checkpoints
        else:
            checkpoint_bank = db_checkpoints

        if compliance_data:
            updates["source_topics"] = compliance_data.get("source_topics", [])
            updates["source_summary"] = compliance_data.get("source_summary", "")
            logger.info("load_context.compliance_loaded",
                        topics=len(updates["source_topics"]))

        updates["checkpoint_bank"] = checkpoint_bank
        updates["existing_summary"] = existing_summary
        logger.info("load_context.checkpoint_bank_loaded", count=len(checkpoint_bank))
    else:
        updates["existing_summary"] = await _fetch_summary()

    return updates


async def check_stage_node(state: DiligenceState) -> dict:
    current_stage = state.get("current_stage", DiligenceStage.DATA_COLLECTION.value)
    stage_turns   = state.get("stage_turn_count", 0)
    total_turns   = state.get("total_turn_count", 0)
    max_turns     = state.get("max_turns", DEFAULT_MAX_TURNS)
    messages      = state.get("messages", [])

    if current_stage == DiligenceStage.REPORT_READY.value:
        return {}

    latest_student_msg = ""
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            latest_student_msg = _msg_text(msg)
            break

    force_end_keywords = ["结束尽调", "尽调结束", "到此为止", "不想继续"]
    is_forced_end = (
        total_turns >= max_turns - 2
        or any(kw in latest_student_msg for kw in force_end_keywords)
    )
    if is_forced_end:
        return {"current_stage": DiligenceStage.REPORT_READY.value}

    if current_stage == DiligenceStage.EXTERNAL_CHECK.value:
        if stage_turns >= STAGE_MIN_TURNS[DiligenceStage.EXTERNAL_CHECK.value]:
            return {"current_stage": DiligenceStage.REPORT_READY.value}
        return {}

    stage_min = STAGE_MIN_TURNS.get(current_stage, 2)
    stage_max = STAGE_MAX_TURNS.get(current_stage, 10)
    should_advance = False
    if stage_turns >= stage_max:
        should_advance = True
    elif stage_turns >= stage_min:
        should_advance = _check_advance_condition(current_stage, state)

    if should_advance:
        next_stage = _next_stage(current_stage)
        logger.info("check_stage.advance", from_stage=current_stage, to_stage=next_stage)
        return {
            "current_stage":    next_stage,
            "stage_turn_count": 0,
            "followup_count":   0,
            "current_checkpoint": None,
        }
    return {}


def _check_advance_condition(stage: str, state: DiligenceState) -> bool:
    if stage == DiligenceStage.DATA_COLLECTION.value:
        return True
    if stage == DiligenceStage.INDICATOR_CHECK.value:
        bank = state.get("checkpoint_bank", [])
        asked_count = sum(1 for q in bank if q.get("asked", False))
        return asked_count >= min(5, len(bank))
    if stage == DiligenceStage.RISK_SCAN.value:
        topics = state.get("source_topics", [])
        topics_asked = state.get("topics_asked", [])
        if not topics:
            return True
        return len(topics_asked) >= len(topics)
    return False


def _next_stage(current: str) -> str:
    order = [
        DiligenceStage.DATA_COLLECTION.value,
        DiligenceStage.INDICATOR_CHECK.value,
        DiligenceStage.RISK_SCAN.value,
        DiligenceStage.EXTERNAL_CHECK.value,
        DiligenceStage.REPORT_READY.value,
    ]
    try:
        idx = order.index(current)
        return order[idx + 1] if idx + 1 < len(order) else DiligenceStage.REPORT_READY.value
    except ValueError:
        return DiligenceStage.EXTERNAL_CHECK.value


def _get_last_analyst_answer(messages: list) -> str:
    for msg in reversed(messages):
        if isinstance(msg, HumanMessage):
            return _msg_text(msg)
    return ""


def _build_system_with_summary(state: DiligenceState) -> str:
    system = SYSTEM_PROMPT.format(position=state.get("target_scope", "财务尽调"))
    summary = state.get("existing_summary")
    if summary:
        system += f"\n\n【前期对话摘要】\n{summary}"
    return system


def _build_messages(
    system: str,
    messages: list,
    prompt: str,
    window: int = 8,
) -> list:
    result = [SystemMessage(content=system)]
    trimmed = trim_messages_to_window(messages, window_size=window)
    for msg in trimmed:
        if not isinstance(msg, SystemMessage):
            result.append(msg)
    result.append(HumanMessage(content=prompt))
    return result


async def evaluate_answer_node(state: DiligenceState) -> dict:
    current_q = state.get("current_checkpoint")
    if not current_q:
        return {"last_answer_quality": AnswerQuality.ADEQUATE.value}
    answer = _get_last_analyst_answer(state.get("messages", []))
    if not answer.strip():
        return {"last_answer_quality": AnswerQuality.NO_ANSWER.value}

    try:
        think_prompt = EVALUATE_THINK_PROMPT.format(
            question=current_q.get("content", ""),
            answer=answer[:600],
        )
        think_llm = get_llm("diligence", temperature=0)
        await think_llm.ainvoke([HumanMessage(content=think_prompt)])
    except Exception as e:
        logger.warning("evaluate_think.failed", error=str(e))

    try:
        eval_prompt = EVALUATE_ANSWER_PROMPT.format(
            question=current_q.get("content", ""),
            answer=answer[:600],
        )
        llm = get_llm("diligence", temperature=0)
        resp = await llm.ainvoke([HumanMessage(content=eval_prompt)])
        label = _msg_text(resp).strip().lower()
        if label not in {q.value for q in AnswerQuality}:
            label = AnswerQuality.ADEQUATE.value
    except Exception as e:
        logger.warning("evaluate_answer.failed", error=str(e))
        label = AnswerQuality.ADEQUATE.value

    return {"last_answer_quality": label}


async def _respond_indicator(state: DiligenceState) -> tuple[str, dict]:
    messages       = state.get("messages", [])
    quality        = state.get("last_answer_quality", AnswerQuality.ADEQUATE.value)
    followup_count = state.get("followup_count", 0)
    current_q      = state.get("current_checkpoint")
    bank           = state.get("checkpoint_bank", [])
    stage_turns    = state.get("stage_turn_count", 0)
    scope          = state.get("target_scope", "财务尽调")
    system         = _build_system_with_summary(state)
    updates: dict  = {}

    if current_q is None:
        unasked = [q for q in bank if not q.get("asked", False)]
        if not unasked:
            return ("感谢你提供的基础信息！接下来我们开始财务指标核验。", {})
        first_q = unasked[0]
        new_bank = [
            {**q, "asked": True} if q["id"] == first_q["id"] else q for q in bank
        ]
        updates["checkpoint_bank"]    = new_bank
        updates["current_checkpoint"] = first_q
        updates["followup_count"]     = 0
        intro_text = _get_last_analyst_answer(messages)
        prompt = INTRO_EVAL_FIRST_PROMPT.format(
            intro=intro_text[:500],
            position=scope,
            first_question=first_q["content"],
        )
        llm = get_llm("diligence", temperature=0.5)
        response = await llm.ainvoke(_build_messages(system, messages, prompt, window=4))
        return _msg_text(response).strip(), updates

    should_followup = (
        current_q is not None
        and followup_count < MAX_FOLLOWUP_PER_CHECKPOINT
        and quality == AnswerQuality.EXCELLENT.value
    )
    if should_followup:
        tags = ", ".join(current_q.get("tags", []))
        prompt = CHECKPOINT_PROMPT["followup"].format(
            question=current_q["content"],
            answer=_get_last_analyst_answer(messages)[:600],
            quality=quality,
            tech_stack=tags,
        )
        updates["followup_count"] = followup_count + 1
    else:
        unasked = [q for q in bank if not q.get("asked", False)]
        if not unasked:
            return (
                "好的，财务指标核验就到这里，接下来进入风险扫描环节。",
                {"current_checkpoint": None},
            )
        next_q = unasked[0]
        new_bank = [
            {**q, "asked": True} if q["id"] == next_q["id"] else q for q in bank
        ]
        updates["checkpoint_bank"]    = new_bank
        updates["current_checkpoint"] = next_q
        updates["followup_count"]     = 0
        prev_question = current_q["content"] if current_q else ""
        prev_answer   = _get_last_analyst_answer(messages)[:600]
        prompt = CHECKPOINT_PROMPT["ask_with_feedback"].format(
            question=prev_question,
            answer=prev_answer,
            quality=quality,
            next_question=next_q["content"],
        )

    llm = get_llm("diligence", temperature=0.4)
    response = await llm.ainvoke(_build_messages(system, messages, prompt, window=8))
    return _msg_text(response).strip(), updates


async def _respond_risk_scan(state: DiligenceState) -> tuple[str, dict]:
    messages       = state.get("messages", [])
    quality        = state.get("last_answer_quality", AnswerQuality.ADEQUATE.value)
    followup_count = state.get("followup_count", 0)
    current_q      = state.get("current_checkpoint")
    topics         = state.get("source_topics", [])
    topics_asked   = state.get("topics_asked", [])
    scope          = state.get("target_scope", "财务尽调")
    system         = _build_system_with_summary(state)
    updates: dict  = {}

    if topics:
        next_topic = None
        for t in topics:
            if t.get("name") not in topics_asked:
                next_topic = t
                break
        should_followup = (
            current_q is not None
            and followup_count < MAX_FOLLOWUP_PER_CHECKPOINT
            and quality in (AnswerQuality.EXCELLENT.value, AnswerQuality.ADEQUATE.value)
        )
        if should_followup:
            prompt = TOPIC_PROMPT["followup_with_feedback"].format(
                topic_name=current_q.get("topic_name", ""),
                question=current_q.get("content", ""),
            answer=_get_last_analyst_answer(messages)[:600],
                quality=quality,
                tech_stack=scope,
                question_num=followup_count + 1,
            )
            updates["followup_count"] = followup_count + 1
        elif next_topic:
            prompt = TOPIC_PROMPT["new_topic"].format(
                topic_name=next_topic["name"],
                description=next_topic.get("description", "")[:200],
            )
            updates["current_checkpoint"] = {
                "content":    f"风险扫描：{next_topic['name']}",
                "topic_name": next_topic["name"],
                "tags":       [scope],
            }
            updates["topics_asked"] = topics_asked + [next_topic["name"]]
            updates["followup_count"] = 0
        else:
            prompt = TOPIC_PROMPT["synthesis"].format(position=scope)
    else:
        prompt = TOPIC_PROMPT["no_topic"].format(
            position=scope,
            answer=_get_last_analyst_answer(messages)[:400],
        )

    llm = get_llm("diligence", temperature=0.5)
    response = await llm.ainvoke(_build_messages(system, messages, prompt, window=10))
    return _msg_text(response).strip(), updates


async def _respond_external(state: DiligenceState) -> tuple[str, dict]:
    messages    = state.get("messages", [])
    stage_turns = state.get("stage_turn_count", 0)
    scope       = state.get("target_scope", "财务尽调")
    system      = _build_system_with_summary(state)

    if stage_turns == 0:
        prompt = CLOSING_PROMPT["opening"]
    else:
        last_answer = _get_last_analyst_answer(messages)
        prompt = CLOSING_PROMPT["respond_question"].format(
            question=last_answer[:300],
            position=scope,
        )

    llm = get_llm("diligence", temperature=0.6)
    response = await llm.ainvoke(_build_messages(system, messages, prompt, window=4))
    return _msg_text(response).strip(), {}


async def generate_response_node(state: DiligenceState) -> dict:
    stage = state.get("current_stage", DiligenceStage.DATA_COLLECTION.value)
    system = _build_system_with_summary(state)

    if stage == DiligenceStage.DATA_COLLECTION.value:
        prompt = OPENING_PROMPT["opening"].format(
            position=state.get("target_scope", "财务尽调")
        )
        llm = get_llm("diligence", temperature=0.6)
        response = await llm.ainvoke(
            _build_messages(system, state.get("messages", []), prompt, window=4)
        )
        return {"messages": [AIMessage(content=_msg_text(response).strip())]}

    if stage == DiligenceStage.INDICATOR_CHECK.value:
        reply, updates = await _respond_indicator(state)
    elif stage == DiligenceStage.RISK_SCAN.value:
        reply, updates = await _respond_risk_scan(state)
    else:
        reply, updates = await _respond_external(state)

    return {
        "messages": [AIMessage(content=reply)],
        **updates,
    }


async def generate_report_node(state: DiligenceState) -> dict:
    messages = state.get("messages", [])
    summary  = state.get("existing_summary", "")
    scope    = state.get("target_scope", "财务尽调")

    recent_messages = [
        msg for msg in messages[-40:]
        if isinstance(msg, (HumanMessage, AIMessage))
    ]
    conversation_text = "\n".join([
        f"{'尽调专家' if isinstance(m, AIMessage) else '财务人员'}：{_msg_text(m)}"
        for m in recent_messages
    ])
    prompt = GENERATE_REPORT_PROMPT.format(
        position=scope,
        history_summary=summary or "（无历史摘要）",
        conversation=conversation_text[:4000],
        total_turns=state.get("total_turn_count", 0),
    )

    structured_llm = get_structured_llm("diligence", DiligenceReport)
    report_dict = None
    for attempt in range(2):
        try:
            result: DiligenceReport = await structured_llm.ainvoke([
                SystemMessage(content=SYSTEM_PROMPT.format(position=scope)),
                HumanMessage(content=prompt),
            ])
            if result is None:
                raise ValueError("structured output returned None")
            report_dict = result.model_dump()
            break
        except Exception as e:
            if attempt == 0:
                logger.warning("generate_report.retry", error=str(e))
                await asyncio.sleep(1)
            else:
                logger.warning("generate_report.failed", error=str(e))

    if report_dict is None:
        report_dict = {
            "dimensions": [],
            "financial_health_score": 60,
            "strengths": ["已完成智能尽调流程"],
            "risk_points": ["建议补充财务指标与外部核验信息"],
            "overall_comment": "感谢参与本次尽调，请参考建议完善后续核验。",
            "recommended_actions": ["补充最近一期审计报告", "核验外部工商/司法信息"],
            "conclusion": "建议补充资料后再次评估。",
        }

    overall_score = report_dict.get("financial_health_score", 0)
    closing_message = (
        f"好的，本次智能尽调到这里就结束了，感谢你的配合！\n\n"
        f"**财务健康综合评分：{overall_score} / 100**\n\n"
        f"详细的风险点与后续建议可以在尽调记录中查看。"
    )

    return {
        "report":   report_dict,
        "messages": [AIMessage(content=closing_message)],
        "structured_output": {
            "session_id":  state["session_id"],
            "report":      report_dict,
            "total_turns": state.get("total_turn_count", 0),
        },
    }


async def save_report_node(state: DiligenceState) -> dict:
    thread_id = build_thread_id(state["student_id"], state["session_id"])
    report    = state.get("report", {})
    async with AsyncSessionLocal() as session:
        try:
            await session.execute(
                text("""
                    UPDATE diligence_sessions
                    SET report        = :report,
                        overall_score = :overall_score,
                        status        = 'finished',
                        finished_at   = NOW(),
                        updated_at    = NOW()
                    WHERE thread_id = :thread_id
                """),
                {
                    "report":        json.dumps(report, ensure_ascii=False),
                    "overall_score": report.get("financial_health_score", 0),
                    "thread_id":     thread_id,
                },
            )
            await session.commit()
        except Exception as e:
            await session.rollback()
            logger.error("save_report.db_failed", error=str(e))
    return {}


async def save_memory_node(state: DiligenceState) -> dict:
    messages   = state.get("messages", [])
    student_id = state["student_id"]
    session_id = state["session_id"]
    tenant_id  = state["tenant_id"]
    thread_id  = build_thread_id(student_id, session_id)
    summary    = state.get("existing_summary")

    if state.get("should_summarize", False):
        try:
            msgs_to_compress = trim_messages_to_window(messages, window_size=10)
            summary = await compress_to_summary(msgs_to_compress, summary)
        except Exception as e:
            logger.warning("save_memory.compress_failed", error=str(e))

    async with AsyncSessionLocal() as session:
        try:
            await session.execute(
                text("""
                    INSERT INTO diligence_sessions
                        (id, tenant_id, student_id, session_id, thread_id,
                         target_scope, compliance_review_id, summary, status)
                    VALUES
                        (:id, :tenant_id, :student_id, :session_id, :thread_id,
                         :target_scope, :compliance_review_id, :summary, 'in_progress')
                    ON CONFLICT (thread_id) DO UPDATE
                        SET summary    = EXCLUDED.summary,
                            updated_at = NOW()
                """),
                {
                    "id":                   str(uuid.uuid4()),
                    "tenant_id":            tenant_id,
                    "student_id":           student_id,
                    "session_id":           session_id,
                    "thread_id":            thread_id,
                    "target_scope":         state.get("target_scope", ""),
                    "compliance_review_id": state.get("compliance_review_id"),
                    "summary":              summary,
                },
            )
            await session.commit()
        except Exception as e:
            await session.rollback()
            logger.warning("save_memory.db_failed", error=str(e))
    # 每完成一轮 AI 回应就推进轮次计数，驱动 check_stage 的阶段流转
    return {
        "stage_turn_count": state.get("stage_turn_count", 0) + 1,
        "total_turn_count": state.get("total_turn_count", 0) + 1,
    }
