from __future__ import annotations

import re
import unicodedata

from models import Job

_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def normalize_text(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return _NON_ALNUM.sub(" ", ascii_only.lower()).strip()


def _tokens(value: str) -> set[str]:
    return set(normalize_text(value).split())


def _matches_any(text_tokens: set[str], terms: list[str]) -> bool:
    for term in terms:
        term_tokens = normalize_text(term).split()
        if term_tokens and all(token in text_tokens for token in term_tokens):
            return True
    return False


def rejection_reason(job: Job, config: dict) -> str | None:
    rules = config["filters"]

    exclude_fields = rules.get("exclude_fields", ["title", "description"])
    exclusion_text = _tokens(
        " ".join(getattr(job, field, "") or "" for field in exclude_fields)
    )
    if _matches_any(exclusion_text, rules["exclude"]):
        return "termo excluído"

    location_text = _tokens(job.location or "")
    if not location_text:
        if not rules["allow_unknown_location"]:
            return "localidade desconhecida"
    elif not _matches_any(location_text, rules["locations"]):
        return "fora da região"

    if rules["keywords"]:
        keyword_text = " ".join(
            getattr(job, field, "") or "" for field in rules["keyword_fields"]
        )
        if not _matches_any(_tokens(keyword_text), rules["keywords"]):
            return "sem palavra-chave"

    if not _matches_any(_tokens(job.title), rules["levels"]):
        if not rules["allow_unknown_level"]:
            return "nível não aceito"

    if job.work_mode:
        if not _matches_any(_tokens(job.work_mode), rules["work_modes"]):
            return "modalidade não aceita"

    return None


def filter_jobs(jobs: list[Job], config: dict) -> list[Job]:
    return [job for job in jobs if rejection_reason(job, config) is None]
