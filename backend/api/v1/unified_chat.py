# 统一 AI 助手入口：意图识别 → 路由决策可视化 → Agent 执行
#
# SSE 事件类型：
#   routing_decision  路由决策结果（agent_type / confidence / reason / execution_mode）
#   progress          核验流水线进度提示（检索制度库...等）
#   token             FinQA Agent 流式 token
#   guidance          非问答意图的引导消息（含跳转链接）
#   pipeline_plan     多 Agent 协同计划（steps 数组，含各步 label/desc/action_url）
#   meta              FinQA 回答完毕后的元数据（answer_mode / sources 等）
#   done              流结束信号
#   error             异常

import json
import re
from dataclasses import dataclass
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse
from langchain_core.messages import HumanMessage

from backend.core.orchestrator import AgentType, ExecutionMode
from backend.core.memory import build_thread_id
from backend.core.llm_factory import get_llm
from backend.dependencies import get_current_user
from backend.core.logger import get_logger

router = APIRouter()
logger = get_logger(__name__)


_AGENT_DISPLAY = {
    AgentType.FIN_QA:      "财务制度问答",
    AgentType.VERIFY:      "财务数据核验",
    AgentType.COMPLIANCE:  "合规风险审查",
    AgentType.DILIGENCE:   "智能尽调",
}

_GUIDANCE = {
    AgentType.VERIFY: {
        "message": "检测到您需要进行财务数据核验。请前往「财务数据核验」页面上传 Excel/CSV/PDF 财务数据，AI 将自动完成规则校验、勾稽检查、异常波动识别与风险点归纳。",
        "action_label": "前往财务数据核验",
        "action_url": "/verification",
    },
    AgentType.COMPLIANCE: {
        "message": "检测到您需要进行合规风险审查。请前往「合规风险审查」页面上传合同/发票 PDF 或 Word，AI 将从条款完整性、法规符合性、金额一致性等维度评分并给出风险诊断。",
        "action_label": "前往合规风险审查",
        "action_url": "/compliance",
    },
    AgentType.DILIGENCE: {
        "message": "检测到您需要进行智能尽调。请前往「智能尽调」页面设置尽调范围，AI 将按数据采集、财务指标核验、风险扫描、外部核验四阶段推进并生成尽调报告。",
        "action_label": "前往智能尽调",
        "action_url": "/diligence",
    },
}

_PROGRESS_LABELS = {
    "classify_query":        "理解问题中...",
    "load_memory_and_embed": "检索制度库...",
    "retrieve":              "召回相关制度...",
    "rerank":                "精排中...",
    "hyde_generate":         "理解问题中...",
    "multi_query_rewrite":   "改写查询中...",
    "generate_general":      "思考中...",
}
_GENERATE_NODES = {"generate_rag", "generate_direct", "generate_general"}

_STRIP_TAIL_RE = re.compile(r"[\s!！?？。~～,.，。]+$")

_HELLO_KEYWORDS = frozenset([
    "你好", "您好", "hi", "hello", "hey", "哈喽", "嗨",
    "在吗", "在不在", "在线吗", "有人吗",
])

_THANKS_KEYWORDS = frozenset([
    "谢谢", "感谢", "多谢", "谢了", "非常感谢", "万分感谢",
    "辛苦了", "辛苦", "麻烦了", "不好意思",
    "太棒了", "太好了", "厉害", "厉害了", "牛", "牛啊", "牛逼",
    "好的好的", "明白了", "懂了", "知道了", "收到",
])

_BYE_KEYWORDS = frozenset([
    "再见", "拜拜", "拜", "88", "886", "bye", "goodbye", "byebye",
    "下次见", "下次再聊", "先走了", "先撤了", "溜了", "闪了",
])

_IDENTITY_RE = re.compile(
    r"(你|您)(是谁|叫什么|的名字|是什么|是.*AI|是.*机器人|是.*助手)"
    r"|介绍.{0,4}(你自己|自己|一下)"
    r"|你是谁"
    r"|你叫(啥|什么名)",
    re.IGNORECASE,
)

_CAPABILITY_RE = re.compile(
    r"(你|您)(能|可以|会).{0,6}(做|帮|干)"
    r"|(你|您).{0,4}(功能|用途|能力|特点)"
    r"|怎么(用|使用)(你|您|这个)?"
    r"|(使用说明|帮助菜单|help|usage)"
    r"|你能帮(我|忙)吗",
    re.IGNORECASE,
)

_MULTI_AGENT_TIP = (
    "- **多 Agent 协同**：描述综合需求（如「帮我做一次完整审计」），"
    "AI 将自动串联合规风险审查 + 智能尽调两个 Agent 协同为您服务\n"
)

_REPLY_HELLO = (
    "您好！我是 FinAgent 财智协审 AI 助手。\n\n"
    "我可以帮您：\n"
    "- **财务制度问答**：直接输入问题，我会从制度知识库中检索并解答\n"
    "- **财务数据核验**：告诉我「我要核验财务数据」，AI 完成规则校验、勾稽检查与异常识别\n"
    "- **合规风险审查**：告诉我「帮我审查合同/发票」，AI 给出多维度风险评分与整改建议\n"
    "- **智能尽调**：告诉我「开始智能尽调」，按四阶段完成财务核验并生成尽调报告\n"
    + _MULTI_AGENT_TIP
    + "\n请问有什么可以帮到您？"
)

_REPLY_THANKS = (
    "不客气，很高兴能帮到您！\n\n"
    "如果还有其他财务问题，随时告诉我，我随时在线。"
)

_REPLY_BYE = (
    "再见！希望本次工作对您有所帮助，期待下次与您交流。\n\n"
    "祝您工作顺利！"
)

_REPLY_IDENTITY = (
    "我是 **FinAgent 财智协审 AI 助手**，一个面向企业财务与审计场景的智能审核系统。\n\n"
    "我由多个专业 Agent 协同构成：\n"
    "- **财务制度问答 Agent**：基于 RAG 制度库，7x24 即时解答财税问题\n"
    "- **财务数据核验 Agent**：规则校验 + LLM 推理双轨，勾稽/异常/风险一键识别\n"
    "- **合规风险审查 Agent**：多维度风险评分，提供原文定位的整改建议\n"
    "- **智能尽调 Agent**：四阶段尽调流程，生成标准化尽调报告\n"
    + _MULTI_AGENT_TIP
    + "\n有什么可以帮到您吗？"
)

_REPLY_CAPABILITY = (
    "我能为您提供以下功能：\n\n"
    "**单 Agent 直达**\n"
    "- 直接输入财务问题 → 财务制度问答（RAG 制度库检索）\n"
    "- 「核验财务数据」 → 上传 Excel/CSV/PDF，AI 完成勾稽与异常检查\n"
    "- 「审查合同/发票」 → 上传 PDF/Word，多维风险评分 + 整改建议\n"
    "- 「开始智能尽调」 → 设置尽调范围，进入四阶段尽调流程\n\n"
    "**多 Agent 协同**\n"
    + _MULTI_AGENT_TIP
    + "\n直接告诉我您的需求，我会自动路由到最合适的 Agent。"
)


def _pre_filter(text: str) -> str | None:
    """规则前置拦截：五类社交/元场景均为零 Token 消耗（不调 LLM）。"""
    t = text.strip()
    t_lower = _STRIP_TAIL_RE.sub("", t.lower())
    if t_lower in _HELLO_KEYWORDS:
        return _REPLY_HELLO
    if t_lower in _THANKS_KEYWORDS:
        return _REPLY_THANKS
    if t_lower in _BYE_KEYWORDS:
        return _REPLY_BYE
    if _IDENTITY_RE.search(t):
        return _REPLY_IDENTITY
    if _CAPABILITY_RE.search(t):
        return _REPLY_CAPABILITY
    return None


_ROUTE_PROMPT = """判断用户需求应路由到哪个功能。

可选功能：
- fin_qa      : 财务制度/财税法规问答（用户直接提问，不涉及文件上传）
- verify      : 财务数据核验（需上传 Excel/CSV/PDF 财务数据，用户提到"核验""勾稽""报表""流水"等）
- compliance  : 合规风险审查（需上传合同/发票 PDF/Word，用户提到"合同""发票""审查"等）
- diligence   : 智能尽调（用户提到"尽调""尽职调查""财务尽调"等）
- multi_agent : 综合审计（用户同时提到审查 + 尽调，或"全套""一条龙""审计"等）
- clarify     : 意图不明确，无法判断，需要追问

严格按以下 JSON 格式返回，不要有其他内容：
{{"label": "功能名", "reason": "一句话说明判断依据"}}

用户输入：{message}"""

_LABEL_TO_AGENT: dict[str, AgentType] = {
    "fin_qa":      AgentType.FIN_QA,
    "verify":      AgentType.VERIFY,
    "compliance":  AgentType.COMPLIANCE,
    "diligence":   AgentType.DILIGENCE,
    "multi_agent": AgentType.FIN_QA,   # pipeline 入口，以问答 Agent 作占位
    "clarify":     AgentType.FIN_QA,
}

_LABEL_TO_MODE: dict[str, ExecutionMode] = {
    "fin_qa":      ExecutionMode.SINGLE,
    "verify":      ExecutionMode.SINGLE,
    "compliance":  ExecutionMode.SINGLE,
    "diligence":   ExecutionMode.SINGLE,
    "multi_agent": ExecutionMode.PIPELINE,
    "clarify":     ExecutionMode.CLARIFY,
}

_VALID_LABELS = frozenset(_LABEL_TO_AGENT.keys())


@dataclass
class _RouteResult:
    label:          str
    agent_type:     AgentType
    execution_mode: ExecutionMode
    confidence:     float
    reason:         str


async def _llm_route(message: str) -> _RouteResult:
    """调用 LLM 对用户输入做跨 Agent 路由判断。异常时降级到问答路由。"""
    try:
        llm = get_llm("intent", temperature=0)
        resp = await llm.ainvoke([HumanMessage(content=_ROUTE_PROMPT.format(message=message))])
        raw = resp.text.strip()
        parsed = json.loads(raw)
        label = parsed.get("label", "fin_qa").strip().lower()
        reason = parsed.get("reason", "LLM 路由判断")
        if label not in _VALID_LABELS:
            logger.warning("unified_chat.llm_route_unknown_label", label=label, fallback="fin_qa")
            label = "fin_qa"
        logger.info("unified_chat.llm_route_result", label=label, reason=reason)
    except Exception as e:
        logger.warning("unified_chat.llm_route_failed", error=str(e), fallback="fin_qa")
        label = "fin_qa"
        reason = "路由判断异常，默认转入财务制度问答"

    return _RouteResult(
        label=label,
        agent_type=_LABEL_TO_AGENT[label],
        execution_mode=_LABEL_TO_MODE[label],
        confidence=0.85,
        reason=reason,
    )


class UnifiedChatRequest(BaseModel):
    session_id: str = Field(..., description="会话 ID")
    message:    str = Field(..., min_length=1, max_length=2000, description="用户输入")


def _sse(data: dict) -> dict:
    return {"data": json.dumps(data, ensure_ascii=False)}


@router.post("/stream")
async def unified_chat_stream(
    req: UnifiedChatRequest,
    current_user: dict = Depends(get_current_user),
):
    """统一 AI 助手流式接口（SSE）。"""

    async def event_generator():
        pre_reply = _pre_filter(req.message)
        if pre_reply is not None:
            yield _sse({"type": "token", "content": pre_reply})
            yield _sse({"type": "done"})
            return

        decision = await _llm_route(req.message)
        yield _sse({
            "type":           "routing_decision",
            "agent_type":     decision.agent_type.value,
            "agent_display":  _AGENT_DISPLAY.get(decision.agent_type, ""),
            "confidence":     round(decision.confidence, 4),
            "reason":         decision.reason,
            "execution_mode": decision.execution_mode.value,
        })

        label = decision.label
        if label == "fin_qa":
            async for event in _stream_fin_qa_agent(req, current_user):
                yield event
        elif label in ("verify", "compliance", "diligence"):
            guidance = _GUIDANCE.get(decision.agent_type, {})
            yield _sse({
                "type":         "guidance",
                "message":      guidance.get("message", "请前往对应功能页面操作"),
                "action_label": guidance.get("action_label", ""),
                "action_url":   guidance.get("action_url", "/dashboard"),
            })
        elif label == "multi_agent":
            yield _sse({
                "type":     "pipeline_plan",
                "title":    "审计全链路",
                "intro":    "已为您规划「审计全链路」，建议按顺序完成以下两个步骤，"
                            "合规风险审查结果将作为智能尽调的参考依据。",
                "steps": [
                    {
                        "step":         1,
                        "agent_type":   "compliance",
                        "label":        "合规风险审查",
                        "desc":         "上传合同/发票 PDF 或 Word，AI 从多维度评分并给出带原文定位的整改建议",
                        "action_label": "开始合规审查",
                        "action_url":   "/compliance",
                        "tip":          "建议先完成此步骤，审查结论将作为尽调的参考依据",
                    },
                    {
                        "step":         2,
                        "agent_type":   "diligence",
                        "label":        "智能尽调",
                        "desc":         "基于审查结论，按数据采集、指标核验、风险扫描、外部核验四阶段推进，生成尽调报告",
                        "action_label": "开始智能尽调",
                        "action_url":   "/diligence",
                        "tip":          "完成合规审查后进行效果更佳",
                    },
                ],
            })
        else:
            yield _sse({
                "type":    "guidance",
                "message": "您的问题我还不太确定应该用哪个功能来帮您，能否描述得更具体一些？"
                           "例如：您是想提问财税制度、核验财务数据、审查合同/发票，还是进行智能尽调？",
                "action_label": "",
                "action_url":   "",
            })

        yield _sse({"type": "done"})

    return EventSourceResponse(event_generator())


async def _stream_fin_qa_agent(req: UnifiedChatRequest, current_user: dict):
    """在统一入口中流式执行 FinQA Agent，复用 fin_qa.py 的 astream_events 逻辑。"""
    from backend.core.orchestrator import get_orchestrator

    orchestrator = get_orchestrator()
    graph = orchestrator._get_agent_graph(AgentType.FIN_QA)
    thread_id = build_thread_id(current_user["user_id"], req.session_id)
    initial_state = {
        "messages":   [HumanMessage(content=req.message)],
        "student_id": current_user["user_id"],
        "tenant_id":  current_user["tenant_id"],
        "session_id": req.session_id,
        "domain_id":  None,
        "query_type": "PRECISE",
    }
    config = {"configurable": {"thread_id": thread_id}}

    answer_mode = None
    confidence  = 0.0
    sources: list[str] = []

    try:
        async for event in graph.astream_events(initial_state, config=config, version="v2"):
            evt  = event["event"]
            node = event.get("metadata", {}).get("langgraph_node", "")
            if evt == "on_chain_start" and node in _PROGRESS_LABELS:
                yield _sse({"type": "progress", "stage": _PROGRESS_LABELS[node]})
            elif evt == "on_chat_model_stream" and node in _GENERATE_NODES:
                chunk = event["data"].get("chunk")
                if chunk and chunk.content:
                    yield _sse({"type": "token", "content": chunk.content})
            elif evt == "on_chain_end" and node in _GENERATE_NODES:
                output = event["data"].get("output", {})
                if output.get("answer_mode"):
                    answer_mode = output["answer_mode"]
                if output.get("sources"):
                    sources = output["sources"]
                confidence = (output.get("structured_output") or {}).get("confidence", confidence)
    except Exception as e:
        logger.error("unified_chat.fin_qa_stream_error", error=str(e), exc_info=True)
        yield _sse({"type": "error", "message": "问答服务异常，请稍后重试"})
        return

    if answer_mode:
        yield _sse({"type": "meta", "answer_mode": answer_mode, "confidence": confidence, "sources": sources})


if __name__ == '__main__':
    print(_pre_filter(text='你好。'))
