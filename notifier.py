from __future__ import annotations

import html
import os
import time

import requests

from models import Job, SendResult

API_URL = "https://api.telegram.org/bot{token}/sendMessage"
RETRIES = 2
MAX_RETRY_AFTER = 30


class NotifierError(Exception):
    """Falha de configuração ou uso indevido do notificador."""


def format_message(job: Job) -> str:
    lines = ["<b>Nova vaga</b>", "", f"<b>{html.escape(job.title)}</b>"]

    details = " · ".join(part for part in (job.company, job.location) if part)
    if details:
        lines.append(html.escape(details))

    lines.append(f"Fonte: {html.escape(job.source)}")
    lines.append("")
    lines.append(f'<a href="{html.escape(job.url, quote=True)}">Ver vaga</a>')

    return "\n".join(lines)


class TelegramNotifier:
    def __init__(
        self,
        token: str | None = None,
        chat_id: str | None = None,
        *,
        timeout: float = 10,
        interval: float = 1,
        session: requests.Session | None = None,
    ) -> None:
        self.token = token or os.environ.get("TELEGRAM_BOT_TOKEN", "")
        self.chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID", "")
        if not self.token or not self.chat_id:
            raise NotifierError(
                "defina TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no ambiente/.env"
            )

        self.timeout = timeout
        self.interval = interval
        self.session = session or requests.Session()

    def send_notifications(self, jobs: list[Job]) -> list[SendResult]:
        results: list[SendResult] = []
        for index, job in enumerate(jobs):
            if index > 0 and self.interval > 0:
                time.sleep(self.interval)
            results.append(self._send_one(job))
        return results

    def _send_one(self, job: Job) -> SendResult:
        if job.id is None:
            raise NotifierError("vaga sem id não pode ser notificada")

        payload = {
            "chat_id": self.chat_id,
            "text": format_message(job),
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        url = API_URL.format(token=self.token)
        last_error = "erro desconhecido"

        for _ in range(RETRIES):
            try:
                response = self.session.post(
                    url, json=payload, timeout=self.timeout
                )
            except requests.RequestException as exc:
                last_error = f"erro de rede: {exc}"
                continue

            if response.status_code == 429:
                last_error = "HTTP 429 (rate limit)"
                self._sleep_retry_after(response)
                continue

            if response.status_code >= 500:
                last_error = f"HTTP {response.status_code}"
                continue

            if response.status_code >= 400:
                return SendResult(
                    job_id=job.id,
                    ok=False,
                    error=self._error_description(response),
                )

            return SendResult(job_id=job.id, ok=True)

        return SendResult(job_id=job.id, ok=False, error=last_error)

    @staticmethod
    def _error_description(response: requests.Response) -> str:
        try:
            data = response.json()
        except ValueError:
            return f"HTTP {response.status_code}"

        description = data.get("description") if isinstance(data, dict) else None
        if description:
            return f"HTTP {response.status_code}: {description}"[:300]
        return f"HTTP {response.status_code}"

    @staticmethod
    def _sleep_retry_after(response: requests.Response) -> None:
        try:
            data = response.json()
            seconds = data.get("parameters", {}).get("retry_after", 1)
        except (ValueError, AttributeError):
            seconds = 1

        try:
            wait = float(seconds)
        except (TypeError, ValueError):
            wait = 1

        time.sleep(min(max(wait, 0), MAX_RETRY_AFTER))
