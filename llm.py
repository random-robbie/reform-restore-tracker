import re
import json
import requests

LLM_BASE_URL = "http://192.168.1.80:18080/v1"

_bill_cache: dict[str, str] = {}

VALID_IMPACT = {"helps", "hurts", "neutral", "mixed"}

SYSTEM = "Think briefly. Output JSON only. No extra text."

_model_cache: str | None = None


def _model() -> str:
    """First model advertised by the vLLM endpoint's /v1/models (checked once per process)."""
    global _model_cache
    if _model_cache:
        return _model_cache
    r = requests.get(f"{LLM_BASE_URL}/models", timeout=15)
    r.raise_for_status()
    models = r.json().get("data", [])
    if not models:
        raise RuntimeError(f"No models available at {LLM_BASE_URL}/models")
    _model_cache = models[0]["id"]
    print(f"[llm] using model {_model_cache} at {LLM_BASE_URL}")
    return _model_cache

BILLS_API    = "https://bills-api.parliament.uk/api/v1/Bills"

USER_TMPL = """UK Parliament vote: {title}
{context_line}Result: Ayes {aye_count} Noes {no_count} {result}

The tracked MPs are from Reform UK and Restore Britain.

Output only valid JSON with these exact keys:
{{"plain_explanation":"2-3 sentences explaining the vote in plain English","working_class_impact":"helps|hurts|neutral|mixed","working_class_reason":"1-2 sentences on impact for workers/wages/jobs/housing/NHS","business_impact":"helps|hurts|neutral|mixed","business_reason":"1-2 sentences on impact for businesses","women_children_impact":"helps|hurts|neutral|mixed","women_children_reason":"1-2 sentences on impact for women, children and family safety/welfare","public_impact":"2-3 sentences on day-to-day impact for ordinary people","impact_summary":"one punchy sentence: who wins and who loses","party_motivation":"1-2 sentences on what political position or ideology Reform UK and Restore Britain were advancing with their vote — why they voted as they did, not just what the bill does","concrete_effect":"one specific, concrete, real-world change this would cause in people's daily lives — like a news headline (e.g. Council tax could rise by £400/yr for average households or Minimum wage would have risen by 50p/hr)"}}"""

PATCH_TMPL = """UK Parliament vote: {title}
{context_line}Result: Ayes {aye_count} Noes {no_count} {result}

Output only valid JSON with these exact keys:
{{"women_children_impact":"helps|hurts|neutral|mixed","women_children_reason":"1-2 sentences on impact for women, children and family safety/welfare"}}"""


def _bill_context(title: str) -> str:
    name = title.split(":")[0].strip()
    if name in _bill_cache:
        return _bill_cache[name]
    try:
        r = requests.get(BILLS_API, params={"SearchTerm": name, "take": 1},
                         headers={"Accept": "application/json"}, timeout=8)
        r.raise_for_status()
        items = r.json().get("items", [])
        long_title = ""
        if items:
            long_title = items[0].get("longTitle", "") or ""
            if not long_title:
                bid = items[0].get("billId")
                r2  = requests.get(f"{BILLS_API}/{bid}", timeout=8)
                long_title = r2.json().get("longTitle", "") or ""
        _bill_cache[name] = long_title.strip()
    except Exception:
        _bill_cache[name] = ""
    return _bill_cache[name]


def _clean_impact(val: str) -> str:
    v = (val or "").lower().strip().split()[0]
    return v if v in VALID_IMPACT else "neutral"


def analyse_division(title: str, date: str, aye_count: int, no_count: int) -> dict:
    result  = "PASSED" if aye_count > no_count else "FAILED"
    context = _bill_context(title)
    ctx_line = f"Bill description: {context}\n" if context else ""

    user_msg = USER_TMPL.format(
        title=title, context_line=ctx_line,
        aye_count=aye_count, no_count=no_count, result=result,
    )

    payload = {
        "model":       _model(),
        "messages":    [
            {"role": "system", "content": SYSTEM},
            {"role": "user",   "content": user_msg},
        ],
        "temperature": 0.1,
        "max_tokens":  8192,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    resp = requests.post(f"{LLM_BASE_URL}/chat/completions", json=payload, timeout=600)
    resp.raise_for_status()
    raw  = resp.json()["choices"][0]["message"]["content"] or ""

    # Strip <think>...</think> reasoning (MiniMax / DeepSeek-R1 style)
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    if text.startswith("```"):
        text = re.sub(r"^```\w*\n?", "", text).rstrip("`").strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]+\}", text, re.DOTALL)
        if not m:
            raise ValueError(f"No JSON in response: {text[:300]}")
        data = json.loads(m.group(0))

    return {
        "plain_explanation":      data.get("plain_explanation", ""),
        "working_class_impact":   _clean_impact(data.get("working_class_impact", "")),
        "working_class_reason":   data.get("working_class_reason", ""),
        "business_impact":        _clean_impact(data.get("business_impact", "")),
        "business_reason":        data.get("business_reason", ""),
        "women_children_impact":  _clean_impact(data.get("women_children_impact", "")),
        "women_children_reason":  data.get("women_children_reason", ""),
        "public_impact":          data.get("public_impact", ""),
        "impact_summary":         data.get("impact_summary", ""),
        "party_motivation":       data.get("party_motivation", ""),
        "concrete_effect":        data.get("concrete_effect", ""),
    }


PATCH_NEW_FIELDS_TMPL = """UK Parliament vote: {title}
{context_line}Result: Ayes {aye_count} Noes {no_count} {result}

The tracked MPs are from Reform UK and Restore Britain.

Output only valid JSON:
{{"party_motivation":"1-2 sentences on what political position or ideology Reform UK and Restore Britain were advancing with their vote — why they voted as they did","concrete_effect":"one specific, concrete, real-world change this would cause in people's daily lives — like a news headline"}}"""


def patch_new_fields(title: str, date: str, aye_count: int, no_count: int) -> dict:
    """Back-fill party_motivation and concrete_effect on already-analysed divisions."""
    result  = "PASSED" if aye_count > no_count else "FAILED"
    context = _bill_context(title)
    ctx_line = f"Bill description: {context}\n" if context else ""

    user_msg = PATCH_NEW_FIELDS_TMPL.format(
        title=title, context_line=ctx_line,
        aye_count=aye_count, no_count=no_count, result=result,
    )
    payload = {
        "model":       _model(),
        "messages":    [
            {"role": "system", "content": SYSTEM},
            {"role": "user",   "content": user_msg},
        ],
        "temperature": 0.1,
        "max_tokens":  512,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    resp = requests.post(f"{LLM_BASE_URL}/chat/completions", json=payload, timeout=600)
    resp.raise_for_status()
    raw  = resp.json()["choices"][0]["message"]["content"] or ""
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    if text.startswith("```"):
        text = re.sub(r"^```\w*\n?", "", text).rstrip("`").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]+\}", text, re.DOTALL)
        if not m:
            raise ValueError(f"No JSON in response: {text[:300]}")
        data = json.loads(m.group(0))
    return {
        "party_motivation": data.get("party_motivation", ""),
        "concrete_effect":  data.get("concrete_effect", ""),
    }


def patch_women_children(title: str, date: str, aye_count: int, no_count: int) -> dict:
    """Lightweight pass to add women_children fields to already-analysed divisions."""
    result  = "PASSED" if aye_count > no_count else "FAILED"
    context = _bill_context(title)
    ctx_line = f"Bill description: {context}\n" if context else ""

    user_msg = PATCH_TMPL.format(
        title=title, context_line=ctx_line,
        aye_count=aye_count, no_count=no_count, result=result,
    )
    payload = {
        "model":       _model(),
        "messages":    [
            {"role": "system", "content": SYSTEM},
            {"role": "user",   "content": user_msg},
        ],
        "temperature": 0.1,
        "max_tokens":  4096,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    resp = requests.post(f"{LLM_BASE_URL}/chat/completions", json=payload, timeout=600)
    resp.raise_for_status()
    raw  = resp.json()["choices"][0]["message"]["content"] or ""
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    if text.startswith("```"):
        text = re.sub(r"^```\w*\n?", "", text).rstrip("`").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]+\}", text, re.DOTALL)
        if not m:
            raise ValueError(f"No JSON in response: {text[:300]}")
        data = json.loads(m.group(0))
    return {
        "women_children_impact": _clean_impact(data.get("women_children_impact", "")),
        "women_children_reason": data.get("women_children_reason", ""),
    }
