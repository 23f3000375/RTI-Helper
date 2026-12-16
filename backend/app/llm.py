"""OpenAI-compatible provider pool with lanes, circuit breaker and failover.

Open-weights models only (via Groq, Cerebras, OpenRouter, Cloudflare Workers AI, Gemini, Ollama).
Reacts to 429/5xx instead of counting quotas, because the server restarts and cold-starts.
"""
from __future__ import annotations
import json, os, random, re, time
from dataclasses import dataclass, field
import httpx
from pydantic import BaseModel, ValidationError


class LLMError(Exception): ...
class RateLimited(LLMError):
    def __init__(self, retry_after: float | None = None):
        self.retry_after = retry_after
class ServerError(LLMError): ...
class Timeout(LLMError): ...
class AuthError(LLMError): ...
class BadJSON(LLMError): ...
class PoolExhausted(LLMError): ...


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j < i:
        raise ValueError("no JSON object found")
    return json.loads(text[i:j + 1])


@dataclass
class Provider:
    name: str
    base_url: str
    api_key: str | None
    model_quality: str | None = None
    model_cheap: str | None = None
    weight: float = 1.0
    json_mode: bool = True
    cooldown_until: float = 0.0

    def model_for(self, lane: str) -> str | None:
        return (self.model_quality if lane == "quality" else self.model_cheap) or self.model_quality or self.model_cheap

    def healthy(self) -> bool:
        return time.time() >= self.cooldown_until

    async def _chat(self, system: str, user: str, lane: str, max_tokens: int, timeout: float):
        body = {"model": self.model_for(lane), "temperature": 0.2, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.post(f"{self.base_url.rstrip('/')}/chat/completions", json=body, headers=headers)
        except httpx.TimeoutException as e:
            raise Timeout(str(e))
        except httpx.HTTPError as e:
            raise ServerError(str(e))
        if r.status_code == 429:
            ra = r.headers.get("retry-after")
            raise RateLimited(float(ra) if ra and ra.replace(".", "").isdigit() else None)
        if r.status_code in (401, 403):
            raise AuthError(r.text[:200])
        if r.status_code == 400 and self.json_mode and "response_format" in r.text:
            self.json_mode = False  # provider/model does not support JSON mode: retry without it
            return await self._chat(system, user, lane, max_tokens, timeout)
        if r.status_code >= 400:
            raise ServerError(f"{r.status_code}: {r.text[:200]}")
        data = r.json()
        return data["choices"][0]["message"]["content"] or ""

    async def generate_json(self, schema: type[BaseModel], system: str, user: str, lane: str,
                            max_tokens: int = 900, timeout: float = 20.0) -> BaseModel:
        sys_prompt = (system + "\nReturn ONLY one JSON object that matches this JSON Schema. "
                      "No prose, no markdown fences.\n" + json.dumps(schema.model_json_schema()))
        msg, last = user, None
        for _ in range(2):  # one JSON-repair retry
            text = await self._chat(sys_prompt, msg, lane, max_tokens, timeout)
            try:
                return schema.model_validate(parse_json(text))
            except (ValueError, ValidationError) as e:
                last = e
                msg = user + f"\n\nYour previous reply was invalid ({str(e)[:250]}). Return valid JSON only."
        raise BadJSON(str(last))


class MockProvider(Provider):
    """Deterministic offline provider for tests and demos (LLM_PROVIDER=mock)."""

    def __init__(self):
        super().__init__("mock", "mock://", None, "mock", "mock")

    async def generate_json(self, schema, system, user, lane, max_tokens=900, timeout=20.0):
        from .schemas import AnalyzeOut, Facts, Reframe, InfoRequest, RerankOut, FixOut
        if schema is AnalyzeOut:
            summary = user.strip().splitlines()[-1][:200]
            return AnalyzeOut(
                facts=Facts(problem_summary=summary, missing=[]),
                reframe=Reframe(topic="Records relating to: " + summary[:60], requests=[
                    InfoRequest(question="Please provide a certified copy of the complaint register entries on this matter since [period].", records_sought="complaint register"),
                    InfoRequest(question="Please provide the file notings and orders passed on this matter.", records_sought="file notings"),
                    InfoRequest(question="Please provide the name and designation of the officer responsible for this matter.", records_sought="officer details")]))
        if schema is RerankOut:
            cand = re.findall(r"id=(\S+)", user)
            return RerankOut(authority_id=cand[0] if cand else "UNSURE", confidence=0.7, why="mock rerank")
        if schema is FixOut:
            return FixOut(questions=re.findall(r"^\d+\. (.+)$", user, flags=re.M))
        raise BadJSON("mock has no handler")


_KNOWN = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", 1.0),
    "cerebras": ("https://api.cerebras.ai/v1", "CEREBRAS_API_KEY", 1.0),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", 0.5),
    "cloudflare": ("https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1", "CLOUDFLARE_API_TOKEN", 0.5),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", 0.3),
}


@dataclass
class Pool:
    providers: list[Provider] = field(default_factory=list)
    case_timeout: float = 40.0

    @classmethod
    def from_env(cls) -> "Pool":
        if os.getenv("LLM_PROVIDER") == "mock":
            return cls([MockProvider()])
        ps: list[Provider] = []
        for name, (url, key_env, w) in _KNOWN.items():
            up = name.upper()
            q, c = os.getenv(f"{up}_MODEL_QUALITY"), os.getenv(f"{up}_MODEL_CHEAP")
            url = url.replace("{CF_ACCOUNT_ID}", os.getenv("CF_ACCOUNT_ID", ""))
            for idx, env_k in enumerate((key_env, f"{key_env}_BACKUP")):
                key = os.getenv(env_k)
                if key and (q or c):
                    weight = float(os.getenv(f"{up}_WEIGHT", w)) * (1.0 if idx == 0 else 0.5)
                    pname = name if idx == 0 else f"{name}-backup"
                    ps.append(Provider(pname, url, key, q, c, weight))
        om = os.getenv("OLLAMA_MODEL")
        if om:
            ps.append(Provider("ollama", os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"), None, om, om, 0.2, json_mode=False))
        return cls(ps)

    def available(self, lane: str = "quality") -> bool:
        return any(p.healthy() and p.model_for(lane) for p in self.providers)

    def _order(self, lane: str) -> list[Provider]:
        live = [p for p in self.providers if p.healthy() and p.model_for(lane)]
        return sorted(live, key=lambda p: random.random() ** (1.0 / max(p.weight, 0.01)), reverse=True)

    async def generate_json(self, schema, system, user, lane="quality", trace=None, node="llm", max_tokens=900):
        start = time.time()
        for p in self._order(lane):
            if time.time() - start > self.case_timeout:
                break
            t0 = time.time()
            try:
                out = await p.generate_json(schema, system, user, lane, max_tokens=max_tokens)
                if trace:
                    trace.add(node, p.name, p.model_for(lane), (time.time() - t0) * 1000, True)
                return out
            except RateLimited as e:
                p.cooldown_until, note = time.time() + (e.retry_after or 60), "429"
            except AuthError:
                p.cooldown_until, note = time.time() + 3600, "auth"
            except (Timeout, ServerError, BadJSON) as e:
                p.cooldown_until, note = time.time() + 30, type(e).__name__
            if trace:
                trace.add(node, p.name, p.model_for(lane), (time.time() - t0) * 1000, False, note)
        raise PoolExhausted("no healthy provider")
