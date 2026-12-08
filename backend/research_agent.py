"""LLM-powered Research Agent using Groq for reasoning and Tavily for web search."""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import groq
import requests
import tavily
from groq import Groq
from tavily import TavilyClient

from backend import config

logger = logging.getLogger("cogniroute.research")

RESEARCH_KEYWORDS = [
    "research", "search", "find", "investigat", "survey", "literature",
    "summar", "gather", "collect", "sources", "trend", "market", "study",
    "explor", "look up", "overview", "background", "article", "paper", "news",
]

# Indicators that a task benefits from live/factual web search.
_SEARCH_SIGNAL_PATTERNS = [
    re.compile(r"\b(recent|latest|current|currently|today|now|news|update|updates|release)\b", re.I),
    re.compile(r"\b(trend|trends|market|statistics|stats|benchmark|benchmarks|pricing|price)\b", re.I),
    re.compile(r"\b(source|sources|article|articles|paper|papers|literature|study|studies|report)\b", re.I),
    re.compile(r"\b(search|find|gather|collect|look\s+up|investigate|survey|overview|background)\b", re.I),
    re.compile(r"\b(law|act|regulation|policy|compliance|cve|vulnerability|history)\b", re.I),
    re.compile(r"\b(who|what|when|where)\s+(is|are|was|were|did)\b", re.I),
    re.compile(r"\b20[12]\d\b"),
]

_CONCEPTUAL_ONLY_PATTERNS = [
    re.compile(r"^\s*(explain|define|brainstorm|draft|outline|compare)\b", re.I),
    re.compile(r"\b(concept|conceptual|theory|theoretical|in general|pros and cons)\b", re.I),
]

_QUERY_PREFIX_RE = re.compile(
    r"^\s*(please\s+)?("
    r"research|search(\s+the\s+web)?(\s+for)?|find(\s+background)?(\s+articles)?(\s+about|\s+on)?|"
    r"gather\s+sources(\s+and\s+summarize)?(\s+about|\s+on)?|look\s+up|investigate|summarize"
    r")\s+",
    re.I,
)

_SECRET_TOKEN_RE = re.compile(r"(gsk_[A-Za-z0-9_-]+|tvly-[A-Za-z0-9_-]+|Bearer\s+[A-Za-z0-9._-]+)")


class ResearchAgentError(RuntimeError):
    """Raised when the configured LLM fails, carrying sanitized context."""

    def __init__(
        self,
        message: str,
        *,
        error_type: str = "api_error",
        sources: Optional[List[Dict[str, Optional[str]]]] = None,
        research_details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.sources = sources or []
        self.research_details = research_details


def sanitize_error_text(text: str, extra_secrets: Optional[List[str]] = None) -> str:
    """Strip API keys and bearer tokens from any error string before logging or returning."""
    cleaned = str(text or "")
    candidates = [config.get_groq_api_key(), config.get_tavily_api_key()]
    if extra_secrets:
        candidates.extend(extra_secrets)
    for secret in candidates:
        if secret:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = _SECRET_TOKEN_RE.sub("[REDACTED]", cleaned)
    return cleaned


def should_search_web(description: str) -> bool:
    """Decide whether a research task requires live web search via Tavily."""
    mode = config.get_tavily_search_mode()
    if mode == "always":
        return True
    if mode == "never":
        return False

    has_search_signal = any(p.search(description) for p in _SEARCH_SIGNAL_PATTERNS)
    if has_search_signal:
        return True

    if any(p.search(description) for p in _CONCEPTUAL_ONLY_PATTERNS):
        return False

    # Default for ambiguous short requests (e.g. general prompts without factual cues):
    # avoid unnecessary external calls unless factual/current signals are present.
    return False


def build_search_query(description: str) -> str:
    """Normalize a task description into a concise web search query."""
    cleaned = " ".join(description.split())
    stripped = _QUERY_PREFIX_RE.sub("", cleaned).strip(" .:-")
    query = stripped if len(stripped) >= 5 else cleaned
    return query[:400]


def _extract_json_payload(raw_text: str) -> Optional[Dict[str, Any]]:
    """Parse JSON from LLM output, tolerating markdown code fences."""
    text = (raw_text or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.S)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


def _format_research_text(
    summary: str,
    key_findings: List[str],
    analysis: str,
    sources: List[Dict[str, Optional[str]]],
    notice: Optional[str] = None,
) -> str:
    """Format structured research components into a clear, readable report."""
    sections = ["[Research Agent]"]
    if notice:
        sections.append(f"Note: {notice}")
    if summary:
        sections.append(f"Summary:\n{summary.strip()}")
    if key_findings:
        bullets = "\n".join(f"- {item.strip()}" for item in key_findings if str(item).strip())
        if bullets:
            sections.append(f"Key Findings:\n{bullets}")
    if analysis:
        sections.append(f"Analysis:\n{analysis.strip()}")
    if sources:
        lines = []
        for idx, src in enumerate(sources, start=1):
            title = src.get("title") or "Untitled Source"
            url = src.get("url") or ""
            lines.append(f"{idx}. {title} — {url}")
        sections.append("Sources:\n" + "\n".join(lines))
    return "\n\n".join(sections)


class ResearchAgent:
    """Real AI-powered Research Agent backed by Tavily search and Groq LLM."""

    def __init__(self, name: str = "Research Agent", keywords: Optional[List[str]] = None) -> None:
        self.name = name
        self.keywords = keywords or list(RESEARCH_KEYWORDS)

    def _create_tavily_client(self, api_key: str) -> TavilyClient:
        return TavilyClient(api_key=api_key)

    def _create_groq_client(self, api_key: str, timeout: float, max_retries: int) -> Groq:
        return Groq(api_key=api_key, timeout=timeout, max_retries=max_retries)

    def _search_web(self, query: str) -> Tuple[List[Dict[str, Optional[str]]], str, Optional[str]]:
        """Run Tavily web search. Never raises; returns (sources, status, note)."""
        tavily_key = config.get_tavily_api_key()
        if not tavily_key:
            msg = "TAVILY_API_KEY is not configured; web search skipped."
            logger.warning(msg)
            return [], "missing_key", msg

        timeout = config.get_research_timeout()
        depth = config.get_tavily_search_depth()
        max_results = config.get_tavily_max_results()

        try:
            client = self._create_tavily_client(tavily_key)
            response = client.search(
                query=query,
                search_depth=depth,
                max_results=max_results,
                timeout=timeout,
            )
        except (requests.Timeout, TimeoutError) as exc:
            logger.warning("Tavily web search timed out: %s", sanitize_error_text(str(exc), [tavily_key]))
            return [], "timeout", "Web search timed out; answered using LLM reasoning only."
        except (
            tavily.InvalidAPIKeyError,
            tavily.MissingAPIKeyError,
            tavily.UsageLimitExceededError,
            tavily.BadRequestError,
            requests.RequestException,
        ) as exc:
            safe = sanitize_error_text(str(exc), [tavily_key])
            logger.warning("Tavily web search failed: %s", safe)
            return [], "error", f"Web search unavailable ({safe}); answered using LLM reasoning only."
        except Exception as exc:
            safe = sanitize_error_text(str(exc), [tavily_key])
            logger.warning("Unexpected Tavily error: %s", safe)
            return [], "error", f"Web search unavailable ({safe}); answered using LLM reasoning only."

        raw_results = (response or {}).get("results") or []
        sources: List[Dict[str, Optional[str]]] = []
        seen_urls = set()

        for item in raw_results:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url or not url.startswith(("http://", "https://")) or url in seen_urls:
                continue
            seen_urls.add(url)
            title = " ".join(str(item.get("title") or "Untitled Source").split())
            content = " ".join(str(item.get("content") or "").split())
            snippet = content[:400] if content else None
            sources.append({"title": title, "url": url, "snippet": snippet})

        if not sources:
            return [], "empty", "Web search returned no relevant results; answered using LLM reasoning only."

        return sources, "success", None

    def _synthesize_with_groq(
        self,
        description: str,
        sources: List[Dict[str, Optional[str]]],
        search_status: str,
        search_note: Optional[str],
        on_specialty: bool,
    ) -> Dict[str, Any]:
        """Use Groq LLM to analyze gathered information and return structured fields."""
        groq_key = config.get_groq_api_key()
        model = config.get_groq_model()

        if not groq_key:
            logger.warning("GROQ_API_KEY is not configured; returning fallback research output.")
            if sources:
                findings = [
                    f"{src['title']}: {src['snippet'] or src['url']}"
                    for src in sources[:5]
                ]
                summary = (
                    f"Retrieved {len(sources)} web source(s) for '{description}', "
                    "but LLM synthesis was skipped because GROQ_API_KEY is not configured."
                )
                analysis = (
                    "Configure GROQ_API_KEY in your .env file to enable Groq-powered "
                    "synthesis and deeper analysis of these sources."
                )
                mode = "degraded"
            else:
                findings = [
                    "GROQ_API_KEY is not set in the environment or .env file.",
                    "Set GROQ_API_KEY (and TAVILY_API_KEY for live web search) to enable real AI research.",
                ]
                summary = (
                    f"Research task '{description}' could not run live LLM synthesis "
                    "because GROQ_API_KEY is not configured."
                )
                analysis = (
                    "Returned a graceful fallback response so the CogniRoute pipeline remains operational."
                )
                mode = "fallback"

            notice = "GROQ_API_KEY is missing; running in fallback mode."
            if search_note:
                notice = f"{notice} {search_note}"
            result_text = _format_research_text(summary, findings, analysis, sources, notice=notice)
            return {
                "result": result_text,
                "summary": summary,
                "key_findings": findings,
                "analysis": analysis,
                "model": model,
                "mode": mode,
                "error": "GROQ_API_KEY is not configured.",
            }

        timeout = config.get_research_timeout()
        max_retries = config.get_groq_max_retries()
        temperature = config.get_groq_temperature()
        max_tokens = config.get_groq_max_tokens()

        source_block = "No external web search results were used."
        if sources:
            formatted_sources = []
            for idx, src in enumerate(sources, start=1):
                formatted_sources.append(
                    f"[{idx}] Title: {src['title']}\nURL: {src['url']}\nExcerpt: {src.get('snippet') or 'N/A'}"
                )
            source_block = "\n\n".join(formatted_sources)

        specialty_note = "" if on_specialty else (
            " Note: This task was rebalanced to Research Agent under load; "
            "provide thorough research-oriented analysis."
        )

        system_prompt = (
            "You are the CogniRoute Research Agent, a precise research analyst. "
            "Analyze the user's research task and any provided web search sources. "
            "Cite source numbers like [1], [2] when referencing web sources, never invent URLs, "
            "and respond ONLY with valid JSON containing keys: "
            '"summary" (string, 2-4 sentences), '
            '"key_findings" (array of 3-5 concise strings), and '
            '"analysis" (string, clear structured explanation).'
        )

        user_prompt = (
            f"Task: {description}{specialty_note}\n\n"
            f"Web search status: {search_status}"
            + (f" ({search_note})" if search_note else "")
            + f"\n\nRetrieved sources:\n{source_block}"
        )

        try:
            client = self._create_groq_client(groq_key, timeout=timeout, max_retries=max_retries)
            completion = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except (groq.APITimeoutError, TimeoutError) as exc:
            safe = sanitize_error_text(str(exc), [groq_key])
            logger.error("Groq request timed out: %s", safe)
            raise ResearchAgentError(
                "Research Agent error: Groq LLM request timed out.",
                error_type="timeout",
                sources=sources,
            ) from exc
        except groq.AuthenticationError as exc:
            safe = sanitize_error_text(str(exc), [groq_key])
            logger.error("Groq authentication error: %s", safe)
            raise ResearchAgentError(
                "Research Agent error: Groq API authentication failed. Check GROQ_API_KEY.",
                error_type="auth_error",
                sources=sources,
            ) from exc
        except groq.RateLimitError as exc:
            safe = sanitize_error_text(str(exc), [groq_key])
            logger.error("Groq rate limit error: %s", safe)
            raise ResearchAgentError(
                "Research Agent error: Groq API rate limit exceeded.",
                error_type="rate_limit",
                sources=sources,
            ) from exc
        except groq.APIConnectionError as exc:
            safe = sanitize_error_text(str(exc), [groq_key])
            logger.error("Groq connection error: %s", safe)
            raise ResearchAgentError(
                "Research Agent error: unable to reach Groq API.",
                error_type="connection_error",
                sources=sources,
            ) from exc
        except (groq.APIStatusError, groq.GroqError) as exc:
            safe = sanitize_error_text(str(exc), [groq_key])
            logger.error("Groq API error: %s", safe)
            raise ResearchAgentError(
                f"Research Agent error: Groq API failure ({safe}).",
                error_type="api_error",
                sources=sources,
            ) from exc
        except Exception as exc:
            safe = sanitize_error_text(str(exc), [groq_key])
            logger.error("Unexpected Groq error: %s", safe)
            raise ResearchAgentError(
                f"Research Agent error: unexpected LLM failure ({safe}).",
                error_type="unexpected_error",
                sources=sources,
            ) from exc

        choices = getattr(completion, "choices", None) or []
        raw_content = ""
        if choices:
            message = getattr(choices[0], "message", None)
            raw_content = getattr(message, "content", "") or ""

        if not raw_content.strip():
            raise ResearchAgentError(
                "Research Agent error: Groq returned an empty response.",
                error_type="empty_response",
                sources=sources,
            )

        parsed = _extract_json_payload(raw_content)
        if parsed:
            summary = str(parsed.get("summary") or "").strip()
            raw_findings = parsed.get("key_findings") or []
            if isinstance(raw_findings, str):
                key_findings = [raw_findings]
            elif isinstance(raw_findings, list):
                key_findings = [str(x).strip() for x in raw_findings if str(x).strip()]
            else:
                key_findings = []
            analysis = str(parsed.get("analysis") or "").strip()
            if not summary and not analysis:
                summary = raw_content.strip()
        else:
            # Model returned plain text/markdown instead of JSON; wrap cleanly.
            summary = raw_content.strip().splitlines()[0][:300]
            key_findings = []
            analysis = raw_content.strip()

        mode = "live" if sources else "llm_only"
        result_text = _format_research_text(
            summary=summary,
            key_findings=key_findings,
            analysis=analysis,
            sources=sources,
            notice=search_note,
        )
        return {
            "result": result_text,
            "summary": summary,
            "key_findings": key_findings,
            "analysis": analysis,
            "model": model,
            "mode": mode,
            "error": search_note,
        }

    def execute_structured(self, description: str, on_specialty: bool = True) -> Dict[str, Any]:
        """Run the full research workflow and return result, sources, and metadata."""
        use_search = should_search_web(description)
        search_query: Optional[str] = None
        sources: List[Dict[str, Optional[str]]] = []
        search_status = "skipped"
        search_note: Optional[str] = None

        if use_search:
            search_query = build_search_query(description)
            sources, search_status, search_note = self._search_web(search_query)

        try:
            synth = self._synthesize_with_groq(
                description=description,
                sources=sources,
                search_status=search_status,
                search_note=search_note,
                on_specialty=on_specialty,
            )
        except ResearchAgentError as exc:
            # Attach search metadata so callers/DB can preserve any gathered sources on failure.
            exc.research_details = {
                "summary": None,
                "key_findings": [],
                "analysis": None,
                "used_web_search": bool(sources),
                "search_query": search_query,
                "search_status": search_status,
                "model": config.get_groq_model(),
                "mode": "error",
                "error": str(exc),
                "source_count": len(sources),
            }
            raise

        research_details = {
            "summary": synth["summary"],
            "key_findings": synth["key_findings"],
            "analysis": synth["analysis"],
            "used_web_search": bool(sources),
            "search_query": search_query,
            "search_status": search_status,
            "model": synth["model"],
            "mode": synth["mode"],
            "error": synth["error"],
            "source_count": len(sources),
        }

        return {
            "result": synth["result"],
            "sources": sources,
            "research_details": research_details,
        }

    def execute(self, description: str, on_specialty: bool = True) -> str:
        """Backwards-compatible execution method returning the formatted result string."""
        return self.execute_structured(description, on_specialty=on_specialty)["result"]
