"""Bound a structured interpretation call before handing any facts to planning."""

import json
from dataclasses import dataclass
from enum import StrEnum
from time import monotonic
from typing import Annotated, Literal, Protocol

from pydantic import Field

from ..plan import Contract

INPUT_LIMIT = 1984
OUTPUT_LIMIT = 64
REPLY_BYTES = 512
NonNegative = Annotated[int, Field(ge=0)]


class Prediction(Contract):
    action: Literal["remove_line", "missing", "other"]
    outcome: Literal["unchanged", "verify_sum", "missing"]


class Usage(Contract):
    input_tokens: NonNegative
    output_tokens: NonNegative


@dataclass(frozen=True)
class Reply:
    content: bytes
    usage: Usage | None


class Provider(Protocol):
    def complete(self, report: str) -> Reply: ...


class Status(StrEnum):
    RECEIVED = "received"
    BUDGET = "budget_exhausted"
    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"
    INTEGRITY = "weights_mismatch"
    LIMITED = "rate_limited"
    UNKNOWN_USAGE = "usage_unknown"
    OVER_LIMIT = "token_limit"
    INVALID = "invalid_response"
    CONFLICT = "semantic_conflict"


class ProviderError(Exception):
    def __init__(self, status: Status):
        self.status = status
        super().__init__(status.value)


class Tariff(Contract):
    """Integer micro-US dollars per million tokens, supplied by the operator."""

    input_rate: NonNegative
    output_rate: NonNegative

    def cost(self, usage: Usage) -> int:
        total = usage.input_tokens * self.input_rate + usage.output_tokens * self.output_rate
        return (total + 999_999) // 1_000_000


LOCAL_FEE = Tariff(input_rate=0, output_rate=0)
RESERVATION = Usage(input_tokens=INPUT_LIMIT, output_tokens=OUTPUT_LIMIT)


class Limits(Contract):
    calls: NonNegative = 1
    tokens: NonNegative = INPUT_LIMIT + OUTPUT_LIMIT
    micro_usd: NonNegative = 0


class Call(Contract):
    status: Status
    elapsed_ms: NonNegative
    usage: Usage | None = None
    estimated_micro_usd: NonNegative | None = None


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate prediction field.")
    return result


def parse_prediction[T: Contract](content: bytes, schema: type[T]) -> T:
    if type(content) is not bytes or not 0 < len(content) <= REPLY_BYTES:
        raise ValueError("Expected a bounded JSON prediction.")
    data = json.loads(content.decode("utf-8"), object_pairs_hook=_unique)
    return schema.model_validate(data)


DEFAULT_LIMITS = Limits()


class Ledger:
    """Single-owner, sequential budget. Unknown usage retains the full reservation."""

    def __init__(self, limits: Limits = DEFAULT_LIMITS, tariff: Tariff = LOCAL_FEE):
        self.limits = limits
        self.tariff = tariff
        self.calls: list[Call] = []
        self.tokens = 0
        self.micro_usd = 0

    def request(self, provider: Provider, report: str) -> Prediction:
        return self.structured(provider, report, Prediction)

    def structured[T: Contract](self, provider: Provider, payload: str, schema: type[T]) -> T:
        tokens = INPUT_LIMIT + OUTPUT_LIMIT
        maximum = self.tariff.cost(RESERVATION)
        if (
            len(self.calls) >= self.limits.calls
            or self.tokens + tokens > self.limits.tokens
            or self.micro_usd + maximum > self.limits.micro_usd
        ):
            raise ProviderError(Status.BUDGET)
        self.tokens += tokens
        self.micro_usd += maximum
        start = monotonic()
        status = Status.UNAVAILABLE
        usage = cost = None
        try:
            reply = provider.complete(payload)
            if reply.usage is None:
                raise ProviderError(Status.UNKNOWN_USAGE)
            usage = Usage.model_validate(reply.usage)
            cost = self.tariff.cost(usage)
            self.tokens += usage.input_tokens + usage.output_tokens - tokens
            self.micro_usd += cost - maximum
            if usage.input_tokens > INPUT_LIMIT or usage.output_tokens > OUTPUT_LIMIT:
                raise ProviderError(Status.OVER_LIMIT)
            try:
                prediction = parse_prediction(reply.content, schema)
            except (ValueError, RecursionError):
                raise ProviderError(Status.INVALID) from None
            status = Status.RECEIVED
            return prediction
        except ProviderError as exc:
            status = exc.status
            raise
        except TimeoutError:
            status = Status.TIMEOUT
            raise ProviderError(status) from None
        except Exception:
            # Do not propagate provider diagnostics or untrusted response fragments.
            raise ProviderError(status) from None
        finally:
            self.calls.append(
                Call(
                    status=status,
                    usage=usage,
                    estimated_micro_usd=cost,
                    elapsed_ms=round((monotonic() - start) * 1000),
                )
            )
