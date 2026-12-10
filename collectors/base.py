from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

import requests

if TYPE_CHECKING:
    from models import Job

TIMEOUT_SECONDS = 15
RETRIES = 2


class CollectorError(Exception):
    """Falha ao consultar ou interpretar a fonte."""


def http_get(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = TIMEOUT_SECONDS,
    retries: int = RETRIES,
) -> requests.Response:
    """GET com retentativa em erro de rede, 429 e 5xx; 4xx falha na hora."""
    last_error = "erro desconhecido"

    for _ in range(retries):
        try:
            response = requests.get(
                url, params=params, headers=headers, timeout=timeout
            )
        except requests.RequestException as exc:
            last_error = f"erro de rede: {exc}"
            continue

        if response.status_code == 429 or response.status_code >= 500:
            last_error = f"HTTP {response.status_code}"
            continue

        if response.status_code >= 400:
            raise CollectorError(f"HTTP {response.status_code} em {response.url}")

        return response

    raise CollectorError(f"falha após {retries} tentativas: {last_error}")


def get_json(url: str, **kwargs: Any) -> Any:
    response = http_get(url, **kwargs)
    try:
        return response.json()
    except ValueError as exc:
        raise CollectorError(f"resposta não é JSON: {exc}") from exc


def collect_pages(
    source: str,
    pages: Mapping[str, str],
    fetch: Callable[[str], bytes],
    parse: Callable[[bytes], list[Job]],
    logger: logging.Logger,
) -> list[Job]:
    """Busca uma página por cidade, junta e remove vagas repetidas por URL.

    Uma cidade com erro vira WARNING e as outras seguem; se todas
    falharem, levanta CollectorError para o main.py contar a fonte
    como falha. Página sem vagas avisa que o layout pode ter mudado.
    """
    jobs: list[Job] = []
    seen: set[str] = set()
    failures = 0

    for city, url in pages.items():
        try:
            page_jobs = parse(fetch(url))
        except CollectorError as exc:
            logger.warning("%s %s falhou: %s", source, city, exc)
            failures += 1
            continue

        if not page_jobs:
            logger.warning("%s %s sem vagas: o layout pode ter mudado", source, city)

        for job in page_jobs:
            if job.url not in seen:
                seen.add(job.url)
                jobs.append(job)

    if pages and failures == len(pages):
        raise CollectorError(f"todas as páginas do {source} falharam")

    return jobs
