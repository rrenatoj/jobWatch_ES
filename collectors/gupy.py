from __future__ import annotations

import logging

import requests

from models import Job, JobValidationError, job_from_dict

logger = logging.getLogger(__name__)

BASE_URL = "https://portal.gupy.io/api/job-search/jobs"
STATE = "Espírito Santo"
PAGE_SIZE = 50
MAX_PAGES_PER_QUERY = 20
TIMEOUT_SECONDS = 15
RETRIES = 2

WORKPLACE_TYPES = {
    "on-site": "presencial",
    "hybrid": "hibrido",
    "remote": "remoto",
}


class CollectorError(Exception):
    """Falha ao consultar ou interpretar a fonte."""


def _get_json(params: dict) -> dict:
    headers = {
        "User-Agent": "JobWatch-ES/0.1 (monitor pessoal de vagas)",
        "Accept": "application/json",
    }
    last_error = "erro desconhecido"

    for _ in range(RETRIES):
        try:
            response = requests.get(
                BASE_URL,
                params=params,
                headers=headers,
                timeout=TIMEOUT_SECONDS,
            )
        except requests.RequestException as exc:
            last_error = f"erro de rede: {exc}"
            continue

        if response.status_code == 429 or response.status_code >= 500:
            last_error = f"HTTP {response.status_code}"
            continue

        if response.status_code >= 400:
            raise CollectorError(
                f"HTTP {response.status_code} em {response.url}"
            )

        try:
            return response.json()
        except ValueError as exc:
            raise CollectorError(f"resposta não é JSON: {exc}") from exc

    raise CollectorError(f"falha após {RETRIES} tentativas: {last_error}")


def parse(payload: dict) -> list[Job]:
    jobs: list[Job] = []

    for item in payload.get("data") or []:
        if not isinstance(item, dict):
            continue

        workplace = item.get("workplaceType")
        work_mode = (
            WORKPLACE_TYPES.get(workplace) if isinstance(workplace, str) else None
        )

        city = (item.get("city") or "").strip()
        state = (item.get("state") or "").strip()
        if work_mode == "remoto":
            location = "Remoto"
        else:
            location = ", ".join(part for part in (city, state) if part) or None

        data = {
            "title": item.get("name"),
            "company": item.get("careerPageName"),
            "location": location,
            "url": item.get("jobUrl"),
            "source": "gupy",
            "description": item.get("description"),
            "published_at": item.get("publishedDate"),
            "work_mode": work_mode,
        }

        try:
            jobs.append(job_from_dict(data))
        except JobValidationError as exc:
            logger.warning("vaga da Gupy descartada: %s", exc)

    return jobs


def collect(search_terms: list[str], state: str = STATE) -> list[Job]:
    jobs: list[Job] = []

    for term in search_terms:
        if not term.strip():
            continue
        for scope in ({"state": state}, {"workplaceType": "remote"}):
            jobs.extend(_collect_query(term, scope))

    return jobs


def _collect_query(term: str, scope: dict) -> list[Job]:
    collected: list[Job] = []
    offset = 0

    for _ in range(MAX_PAGES_PER_QUERY):
        params = {"jobName": term, "limit": PAGE_SIZE, "offset": offset, **scope}
        payload = _get_json(params)
        raw_items = payload.get("data") or []
        collected.extend(parse(payload))

        total = int(payload.get("pagination", {}).get("total", 0) or 0)
        offset += len(raw_items)
        if not raw_items or offset >= total:
            break

    return collected
