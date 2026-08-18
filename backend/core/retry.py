# backend/core/retry.py
# 三层兜底机制：自动重试 → Agent 级降级 → 系统级兜底

import asyncio                                   # 异步：用于超时控制和等待
from functools import wraps                      # @wraps：装饰器里保留原函数的名字/文档
from typing import Callable, Any, Optional       # 类型注解：可调用对象 / 任意 / 可选

from backend.core.exceptions import (            # 引入 3.3 定义的异常（已去掉 Judge0 的 Sandbox 异常）
    LLMAPIError,
    MilvusConnectionError,
    InvalidInputError,
    AuthenticationError,
)
from backend.core.logger import get_logger
logger = get_logger(__name__)


# ── 异常分类 ───────────────────────────────────────────────
# 可重试：多半是短暂故障（网络抖动、超时），重试一下可能就好
RETRYABLE_ERRORS = (
    LLMAPIError,
    MilvusConnectionError,
    TimeoutError,
    ConnectionError,
)
# 不可重试：重试也没用（输入非法、认证失败），应立即抛出
NON_RETRYABLE_ERRORS = (
    InvalidInputError,
    AuthenticationError,
)

MAX_RETRIES = 2                  # 最多重试 2 次（加上首次 = 共 3 次尝试）
RETRY_DELAYS = [1.0, 3.0]        # 第 1 次重试前等 1 秒，第 2 次前等 3 秒
TIMEOUT_PER_ATTEMPT = 30.0       # 单次调用最多等 30 秒，超时算失败


def with_retry(agent_type: str = ""):
    """三层兜底装饰器工厂。给异步函数套上「重试 → 降级 → 系统兜底」三层保护。

    用法：
        @with_retry(agent_type="fin_qa")
        async def _invoke():
            return await graph.ainvoke(state, config=config)
    """
    def decorator(func: Callable) -> Callable:       # 中间层：接收被装饰的函数
        @wraps(func)                                 # 保留原函数的元信息（名字、docstring）
        async def wrapper(*args, **kwargs) -> Any:   # 最内层：真正的执行逻辑

            # ── 第一层：自动重试 ──────────────────────────
            last_error: Optional[Exception] = None   # 记录最后一次的错误，留给后面降级用

            for attempt in range(MAX_RETRIES + 1):   # 循环 3 次：attempt = 0, 1, 2
                try:
                    # 给单次调用套一个超时；超过 30 秒就抛 TimeoutError
                    result = await asyncio.wait_for(
                        func(*args, **kwargs),
                        timeout=TIMEOUT_PER_ATTEMPT,
                    )
                    if attempt > 0:                  # 如果是重试后成功的，记一条日志
                        logger.info("retry.succeeded", agent_type=agent_type, attempt=attempt + 1)
                    return result                    # 成功，直接返回，结束

                except NON_RETRYABLE_ERRORS as e:    # 不可重试异常：立即抛出，不再重试
                    logger.warning("retry.non_retryable_error", agent_type=agent_type, error=str(e))
                    raise                            # 原样抛出，交给上层处理

                except Exception as e:               # 其它（可重试）异常
                    last_error = e                   # 记下来
                    if attempt < MAX_RETRIES:        # 还没到上限：等待后重试
                        delay = RETRY_DELAYS[attempt]
                        logger.warning(
                            "retry.attempt_failed", agent_type=agent_type,
                            attempt=attempt + 1, max_retries=MAX_RETRIES, delay=delay, error=str(e),
                        )
                        await asyncio.sleep(delay)   # 等 1s 或 3s 再重试
                    else:                            # 到上限了：记录失败，跳出循环去降级
                        logger.error("retry.all_attempts_failed", agent_type=agent_type, error=str(e))

            # ── 第二层：Agent 级降级 ──────────────────────
            try:
                fallback_result = await AgentFallbackHandler.handle(  # 按 agent_type 找降级策略
                    agent_type=agent_type, original_error=last_error,
                )
                logger.info("retry.fallback_succeeded", agent_type=agent_type)
                return fallback_result               # 降级成功，返回降级结果
            except Exception as fallback_error:      # 连降级都失败
                logger.error("retry.fallback_failed", agent_type=agent_type, error=str(fallback_error))

            # ── 第三层：系统级兜底 ────────────────────────
            logger.error("retry.system_fallback", agent_type=agent_type, original_error=str(last_error))
            return _system_fallback_response(agent_type)  # 最后的保底，永远不会再失败

        return wrapper
    return decorator


class AgentFallbackHandler:
    """第二层降级：各 Agent 的专项降级策略（尽量保留核心功能，退化为更简单的实现）。"""

    @classmethod
    async def handle(cls, agent_type: str, original_error: Exception) -> Any:
        """根据 agent_type 选择对应的降级策略。"""
        fallback_map = {                              # 类型 → 降级方法 的映射表
            "fin_qa":               cls._qa_fallback,
            "verification_anomaly": cls._anomaly_fallback,
            "verification_llm":     cls._verification_fallback,
            "compliance":           cls._compliance_fallback,
            "diligence":            cls._diligence_fallback,
        }
        handler = fallback_map.get(agent_type)        # 查表
        if handler:
            return await handler()
        raise original_error                          # 没有对应降级策略，原样抛出（交给系统兜底）

    @classmethod
    async def _qa_fallback(cls) -> dict:
        """问答降级：知识库或模型不可用，返回提示语。"""
        logger.info("fallback.qa_service_unavailable")
        return {
            "fallback_used": True,
            "content": "⚠️ 制度库检索暂时不可用，请稍后重试或直接联系制度管理员。",
            "structured_output": None,
        }

    @classmethod
    async def _anomaly_fallback(cls) -> dict:
        """异常波动识别降级：模型不可用，标记需复核人确认。"""
        logger.info("fallback.anomaly_basic")
        return {
            "fallback_used": True,
            "needs_review": True,
            "fallback_note": "异常识别服务暂时不可用，已标记为需复核人确认。",
        }

    @classmethod
    async def _verification_fallback(cls) -> dict:
        """数据核验降级：标记需复核人确认。"""
        logger.info("fallback.verification_basic")
        return {
            "fallback_used": True,
            "needs_review": True,
            "fallback_note": "AI 核验服务暂时不可用，已标记为需复核人人工核验。",
        }

    @classmethod
    async def _compliance_fallback(cls) -> dict:
        """合规审查降级：提示服务不可用 / 检查文件。"""
        logger.info("fallback.compliance_service_unavailable")
        return {
            "fallback_used": True,
            "content": "合规审查服务暂时不可用，请稍后重试。如持续失败，请检查上传的 PDF/Word 文件是否完整。",
            "structured_output": None,
        }

    @classmethod
    async def _diligence_fallback(cls) -> dict:
        """尽调降级：跳过深度分析，返回基础反馈。"""
        logger.info("fallback.diligence_basic_feedback")
        return {
            "fallback_used": True,
            "content": "尽调评估服务暂时不可用，已记录本次尽调对话，请稍后查看报告。",
            "structured_output": None,
        }


def _system_fallback_response(agent_type: str) -> dict:
    """第三层：系统级兜底。所有降级都失败后返回它，保证用户始终能收到响应。"""
    messages = {                                      # 按 agent_type 给不同的友好提示
        "fin_qa":               "非常抱歉，财务制度问答服务暂时不可用，请稍后再试，或直接联系制度管理员。",
        "verification":         "非常抱歉，财务数据核验服务暂时不可用，您的提交已保存，待服务恢复后将自动处理。",
        "compliance":           "非常抱歉，合规风险审查服务暂时不可用，请稍后重新上传。",
        "diligence":            "非常抱歉，智能尽调服务暂时不可用，请稍后重新开始。",
    }
    content = messages.get(agent_type, "服务暂时不可用，请稍后再试。")  # 找不到就用通用提示
    return {
        "messages": [],
        "content": content,
        "fallback_used": True,
        "system_fallback": True,                      # 标记：走到了最后一层系统兜底
        "structured_output": None,
    }



if __name__ == '__main__':
    import asyncio
    import backend.core.retry as retry
    from backend.core.retry import with_retry
    from backend.core.exceptions import LLMAPIError, InvalidInputError

    retry.RETRY_DELAYS = [0.0, 0.0]  # 测试时把等待时间清零，不用真等 1s/3s

    calls = {"n": 0}


    # ── ① 正常成功 ──────────────────────────────────────────────
    @with_retry(agent_type="qa")
    async def ok():
        return "success"


    # ── ② 重试后成功 ────────────────────────────────────────────
    @with_retry(agent_type="qa")
    async def fail_twice_then_ok():
        calls["n"] += 1
        if calls["n"] < 3:
            raise LLMAPIError("网络抖动")
        return "recovered"


    # ── ③ 不可重试异常立即抛出 ──────────────────────────────────
    @with_retry(agent_type="qa")
    async def non_retryable():
        raise InvalidInputError("输入非法")


    # ── ④ 三次全败 + 无降级策略 → 第三层系统兜底 ────────────────
    @with_retry(agent_type="")  # 空 agent_type → fallback_map 里找不到 → 直接系统兜底
    async def always_fail():
        raise LLMAPIError("一直失败")


    # ── ⑤ 三次全败 + 有降级策略 → 第二层 Agent 降级 ─────────────
    # 以 qa 为代表；resume / interview / exam_code / exam_subjective 结构完全相同
    @with_retry(agent_type="qa")
    async def qa_node_always_fail():
        raise LLMAPIError("Milvus 连接超时")


    async def main():
        # ①
        print("① 一次成功:", await ok())

        # ②
        print("② 失败2次后第3次成功:", await fail_twice_then_ok(), "| 总调用次数:", calls["n"])

        # ③
        try:
            await non_retryable()
        except InvalidInputError as e:
            print("③ 不可重试异常立即抛出:", e)

        # ④
        r = await always_fail()
        print("④ 全失败→系统兜底: system_fallback =", r.get("system_fallback"),
              "| content =", r["content"][:14], "...")

        # ⑤ 第二层降级（qa 为代表）：三次失败 → _qa_fallback → 返回静态提示
        r2 = await qa_node_always_fail()
        print("\n⑤ 第二层降级（qa）:")
        print("   fallback_used =", r2["fallback_used"])
        print("   content       =", r2["content"])


    asyncio.run(main())
