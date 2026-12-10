from __future__ import annotations

from typing import Any

import requests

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
