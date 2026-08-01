"""core/nb10_wrapper.py — bungkus notebook 10 (Query Understanding)."""
from __future__ import annotations

from dataclasses import asdict

from . import config, nb_exec
from .nb_cwd import notebook_cwd
from .models import RecommendationQuery

_STOP = ("run_validation(", "=== UNIT TEST", "Definition of Done", "understand_query(TEST")


def understand(text: str) -> RecommendationQuery:
    """Parse teks -> RecommendationQuery via nb10 + client LLM dari env."""
    with notebook_cwd():
        g = nb_exec.load_namespace("10_", _STOP)
        LLMClient = g["LLMClient"]
        client = LLMClient(config.LLM_BASE_URL, config.LLM_API_KEY, config.LLM_MODEL,
                           config.LLM_TEMPERATURE, config.LLM_MAX_TOKENS, config.LLM_TIMEOUT_S)
        q_nb = g["understand_query"](text, client=client)
        return RecommendationQuery(**asdict(q_nb))
