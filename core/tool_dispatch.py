"""Safe, ordered dispatch for model-requested desktop actions."""
from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from typing import TypeVar

CallT = TypeVar("CallT")
ResponseT = TypeVar("ResponseT")


async def dispatch_function_calls(
    function_calls: Iterable[CallT] | None,
    execute: Callable[[CallT], Awaitable[ResponseT]],
    *,
    is_interrupted: Callable[[], bool],
    response_factory: Callable[..., ResponseT],
) -> list[ResponseT]:
    """Run a tool batch in order, never starting actions after an interrupt.

    Passing the interruption gate admits a call for execution. Once admitted,
    it is allowed to finish: cancelling arbitrary desktop side effects would
    be unsafe and unreliable. If interruption wins before a later call passes
    the gate, that call receives an explicit not-executed response so the
    provider's tool-response protocol can still be completed.
    """
    responses: list[ResponseT] = []
    failed_call = False
    for call in function_calls or ():
        call_id = str(getattr(call, "id", "") or "")
        name = str(getattr(call, "name", "") or "")

        if failed_call:
            responses.append(response_factory(
                id=call_id,
                name=name,
                response={
                    "error": (
                        "Not executed: an earlier action in this batch failed. "
                        "Check that action's outcome before deciding what to do next."
                    )
                },
            ))
            continue

        if is_interrupted():
            responses.append(response_factory(
                id=call_id,
                name=name,
                response={
                    "error": (
                        "Not executed: the user interrupted the current turn "
                        "before this action started."
                    )
                },
            ))
            continue

        try:
            response = await execute(call)
        except Exception as exc:
            # An exception can happen after an external side effect has partly
            # completed. Do not label the operation as safely failed and do not
            # launch later actions whose assumptions may no longer hold.
            failed_call = True
            responses.append(response_factory(
                id=call_id,
                name=name,
                response={
                    "error": (
                        f"Execution raised {type(exc).__name__}; the final "
                        "side-effect state is unverified. Do not retry this "
                        "action automatically. Later calls in this batch "
                        "were not executed."
                    )
                },
            ))
            continue

        responses.append(response)

    return responses
