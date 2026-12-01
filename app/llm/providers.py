"""LLM 공급자. 모두 call(...) -> (text, in_tokens, out_tokens) 하나로 통일한다."""
import base64
import os
import time

import httpx
import truststore

# 백신·방화벽이 HTTPS를 검사하는 PC에서도 윈도우에 등록된 인증서를 믿도록 한다(검증은 그대로 켠다).
truststore.inject_into_ssl()


class LLMError(Exception):
    pass


def media_type(b: bytes):
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:4] == b"RIFF":
        return "image/webp"
    return "image/png"


def b64(b):
    return base64.standard_b64encode(b).decode()


class Ollama:
    def __init__(self, cfg):
        self.url = os.environ.get("OLLAMA_URL", cfg["base_url"])

    def call(self, role, system, user, schema=None, images=(), max_tokens=3000):
        msg = {"role": "user", "content": user}
        if images:
            msg["images"] = [b64(i) for i in images]
        body = {"model": role["model"], "stream": False, "think": False, "keep_alive": "30m",
                "messages": [{"role": "system", "content": system}, msg],
                "options": {"num_ctx": 8192, "num_predict": max_tokens, "temperature": role.get("temperature", 0.3)}}
        if schema:
            body["format"] = schema
        try:
            r = httpx.post(self.url + "/api/chat", json=body, timeout=600)
            j = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise LLMError(f"로컬 모델(Ollama)에 연결하지 못했습니다: {e}")
        if r.status_code != 200 or "message" not in j:
            raise LLMError(f"로컬 모델 오류: {j.get('error', r.status_code)}")
        if j.get("done_reason") == "length":
            raise LLMError("로컬 모델 응답이 길이 제한에서 잘렸습니다.")
        return j["message"]["content"], j.get("prompt_eval_count", 0), j.get("eval_count", 0)


def strict_schema(s):
    """클라우드 구조화 출력용: 객체를 닫고, 지원하지 않는 개수 제약은 뺀다(개수는 rules에서 다시 검사)."""
    if isinstance(s, list):
        return [strict_schema(x) for x in s]
    if not isinstance(s, dict):
        return s
    o = {k: strict_schema(v) for k, v in s.items() if k not in ("minItems", "maxItems", "minLength", "maxLength")}
    if o.get("type") == "object":
        o["additionalProperties"] = False
        o["required"] = list(o.get("properties", {}))
    return o


class Anthropic:
    def __init__(self, cfg):
        import anthropic
        self.sdk = anthropic
        if not os.environ.get(cfg["key_env"]):
            raise LLMError(f"{cfg['key_env']} 가 설정되지 않았습니다. 설정 화면에서 로컬로 바꾸거나 .env에 키를 넣으세요.")
        self.client = anthropic.Anthropic(timeout=600)

    def call(self, role, system, user, schema=None, images=(), max_tokens=3000):
        content = [{"type": "image", "source": {"type": "base64", "media_type": media_type(i), "data": b64(i)}} for i in images]
        content.append({"type": "text", "text": user})
        out = {"effort": role.get("effort", "medium")}
        if schema:
            out["format"] = {"type": "json_schema", "schema": strict_schema(schema)}
        sdk = self.sdk
        try:
            # 안전 분류기가 거절하면 서버가 대체 모델로 다시 실행한다.
            with self.client.beta.messages.stream(
                    model=role["model"], max_tokens=32000, system=system, output_config=out,
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                    messages=[{"role": "user", "content": content}]) as s:
                m = s.get_final_message()
        except sdk.AuthenticationError:
            raise LLMError("Anthropic API 키가 올바르지 않습니다.")
        except sdk.RateLimitError:
            raise LLMError("Anthropic 사용 한도를 넘었습니다. 잠시 뒤 다시 시도하세요.")
        except sdk.APIStatusError as e:
            raise LLMError(f"Anthropic 오류 {e.status_code}: {e.message}")
        except sdk.APIConnectionError as e:
            raise LLMError(f"Anthropic에 연결하지 못했습니다: {e}")
        if m.stop_reason == "refusal":
            raise LLMError("모델이 이 요청을 거절했습니다.")
        if m.stop_reason == "max_tokens":
            raise LLMError("응답이 길이 제한에서 잘렸습니다.")
        return "".join(b.text for b in m.content if b.type == "text"), m.usage.input_tokens, m.usage.output_tokens


class OpenAICompat:
    """OpenAI 호환 주소를 쓰는 공급자(Gemini, OpenAI, EXAONE 등). base_url과 key_env만 바꾸면 된다."""

    def __init__(self, cfg):
        self.name = cfg["key_env"]
        self.key = os.environ.get(self.name, "")
        if not self.key:
            raise LLMError(f"{self.name} 가 설정되지 않았습니다. 설정 화면에서 로컬로 바꾸거나 .env에 키를 넣으세요.")
        self.url = os.environ.get(self.name.replace("_API_KEY", "_BASE_URL"), cfg["base_url"]).rstrip("/") + "/chat/completions"

    def call(self, role, system, user, schema=None, images=(), max_tokens=3000):
        content = [{"type": "text", "text": user}]
        content += [{"type": "image_url", "image_url": {"url": f"data:{media_type(i)};base64,{b64(i)}"}} for i in images]
        body = {"model": role["model"], "max_tokens": 32000,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
        if role.get("effort"):
            body["reasoning_effort"] = role["effort"]
        if schema:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "out", "strict": True, "schema": strict_schema(schema)}}
        last = ""
        for n in range(3):
            try:
                r = httpx.post(self.url, json=body, headers={"Authorization": "Bearer " + self.key}, timeout=600)
            except httpx.HTTPError as e:
                last = f"연결 실패: {e}"
                continue
            if r.status_code in (429, 500, 502, 503):
                last = f"오류 {r.status_code}"
                time.sleep(2 * (n + 1))
                continue
            if r.status_code != 200:
                raise LLMError(f"검증 모델 공급자 오류 {r.status_code}: {r.text[:200]}")
            j = r.json()
            ch = j["choices"][0]
            if ch.get("finish_reason") == "length":
                raise LLMError("응답이 길이 제한에서 잘렸습니다.")
            u = j.get("usage", {})
            return ch["message"]["content"] or "", u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
        raise LLMError(f"{self.name} 공급자 {last}")


TYPES = {"ollama": Ollama, "anthropic": Anthropic, "openai": OpenAICompat}
