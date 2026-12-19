"""Notificação por e-mail: um resumo HTML por ciclo com todas as vagas novas.

Segredos e endereço vêm do ambiente/.env (nunca do config.json):
    EMAIL_USER        conta que envia (ex.: voce@gmail.com)
    EMAIL_PASSWORD    senha de app do Gmail (espaços são ignorados)
    EMAIL_TO          destinatário; padrão = EMAIL_USER
    EMAIL_SMTP_HOST   padrão smtp.gmail.com
    EMAIL_SMTP_PORT   padrão 587 (STARTTLS); 465 usa SSL direto

O contrato é o mesmo do TelegramNotifier: devolve um SendResult por vaga.
Como é um e-mail só, todas as vagas do lote têm o mesmo resultado.
"""

from __future__ import annotations

import html
import os
import smtplib
import socket
from collections.abc import Callable
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from zoneinfo import ZoneInfo

from models import Job, SendResult
from notifier import NotifierError

DEFAULT_HOST = "smtp.gmail.com"
DEFAULT_PORT = 587
RETRIES = 2

SOURCE_NAMES = {
    "gupy": "Gupy",
    "maisvagas": "Mais Vagas ES",
    "guiaserra": "Guia Serra",
    "infojobs": "InfoJobs",
    "vagascom": "Vagas.com.br",
    "solides": "Sólides",
    "catho": "Catho",
    "superestagios": "SuperEstágios",
}

WORK_MODE_NAMES = {"presencial": "Presencial", "hibrido": "Híbrido", "remoto": "Remoto"}

# Erros que valem nova tentativa: rede caiu ou o servidor pediu para tentar depois.
_TRANSIENT_ERRORS = (
    smtplib.SMTPServerDisconnected,
    smtplib.SMTPConnectError,
    socket.timeout,
    ConnectionError,
)


def _source_name(source: str) -> str:
    return SOURCE_NAMES.get(source, source)


def _published(job: Job) -> str | None:
    value = (job.published_at or "")[:10]
    if len(value) == 10 and value[4] == "-" and value[7] == "-":
        return f"{value[8:10]}/{value[5:7]}/{value[0:4]}"
    return None


def _details(job: Job) -> list[str]:
    work_mode = WORK_MODE_NAMES.get(job.work_mode or "")
    if work_mode and job.location and job.location.casefold() == work_mode.casefold():
        work_mode = None  # evita "Remoto · Remoto"
    parts = [job.company, job.location, work_mode]
    published = _published(job)
    if published:
        parts.append(f"publicada em {published}")
    return [part for part in parts if part]


def _group_by_source(jobs: list[Job]) -> dict[str, list[Job]]:
    groups: dict[str, list[Job]] = {}
    for job in jobs:
        groups.setdefault(job.source, []).append(job)
    return groups


def build_subject(jobs: list[Job], now: datetime) -> str:
    total = len(jobs)
    noun = "vaga nova" if total == 1 else "vagas novas"
    return f"JobWatch ES — {total} {noun} ({now:%d/%m})"


def build_text(jobs: list[Job], now: datetime) -> str:
    lines = [build_subject(jobs, now), ""]
    for source, group in _group_by_source(jobs).items():
        lines.append(f"== {_source_name(source)} ({len(group)})")
        for job in group:
            lines.append(f"- {job.title}")
            details = " · ".join(_details(job))
            if details:
                lines.append(f"  {details}")
            lines.append(f"  {job.url}")
        lines.append("")
    return "\n".join(lines)


def build_html(jobs: list[Job], now: datetime) -> str:
    esc = html.escape
    sections: list[str] = []

    for source, group in _group_by_source(jobs).items():
        items: list[str] = []
        for job in group:
            details = " · ".join(esc(part) for part in _details(job))
            items.append(
                '<tr><td style="padding:10px 0;border-bottom:1px solid #e5e7eb;">'
                f'<a href="{esc(job.url, quote=True)}" '
                'style="color:#1d4ed8;font-weight:600;font-size:15px;'
                f'text-decoration:none;">{esc(job.title)}</a>'
                + (
                    f'<div style="color:#4b5563;font-size:13px;margin-top:3px;">'
                    f"{details}</div>"
                    if details
                    else ""
                )
                + "</td></tr>"
            )
        sections.append(
            '<h2 style="font-size:16px;color:#111827;margin:24px 0 4px;">'
            f"{esc(_source_name(source))} "
            f'<span style="color:#6b7280;font-weight:400;">({len(group)})</span></h2>'
            '<table role="presentation" width="100%" cellspacing="0" cellpadding="0">'
            + "".join(items)
            + "</table>"
        )

    total = len(jobs)
    noun = "vaga nova" if total == 1 else "vagas novas"
    return (
        "<!DOCTYPE html>"
        '<html lang="pt-BR"><head><meta charset="utf-8">'
        f"<title>{esc(build_subject(jobs, now))}</title></head>"
        '<body style="margin:0;padding:0;background:#f3f4f6;">'
        '<div style="max-width:640px;margin:0 auto;padding:24px 16px;'
        "font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;"
        'background:#ffffff;">'
        '<h1 style="font-size:20px;color:#111827;margin:0 0 4px;">JobWatch ES</h1>'
        f'<p style="color:#374151;margin:0;">{total} {noun} em '
        f"{now:%d/%m/%Y} às {now:%H:%M}</p>"
        + "".join(sections)
        + '<p style="color:#9ca3af;font-size:12px;margin-top:32px;">'
        "Enviado pelo seu monitor pessoal de vagas.</p>"
        "</div></body></html>"
    )


class EmailNotifier:
    def __init__(
        self,
        user: str | None = None,
        password: str | None = None,
        to: str | None = None,
        *,
        host: str | None = None,
        port: int | None = None,
        timeout: float = 30,
        timezone: str = "America/Sao_Paulo",
        smtp_factory: Callable[..., smtplib.SMTP] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.user = (user or os.environ.get("EMAIL_USER", "")).strip()
        raw_password = password or os.environ.get("EMAIL_PASSWORD", "")
        self.password = raw_password.replace(" ", "").strip()
        if not self.user or not self.password:
            raise NotifierError("defina EMAIL_USER e EMAIL_PASSWORD no ambiente/.env")

        self.to = (to or os.environ.get("EMAIL_TO", "") or self.user).strip()
        self.host = host or os.environ.get("EMAIL_SMTP_HOST", "") or DEFAULT_HOST

        raw_port = port or os.environ.get("EMAIL_SMTP_PORT", "") or DEFAULT_PORT
        try:
            self.port = int(raw_port)
        except (TypeError, ValueError):
            raise NotifierError(f"EMAIL_SMTP_PORT inválida: {raw_port!r}") from None

        self.timeout = timeout
        self.tz = ZoneInfo(timezone)
        self.smtp_factory = smtp_factory
        self.clock = clock or (lambda: datetime.now(self.tz))

    def build_message(self, jobs: list[Job]) -> EmailMessage:
        now = self.clock()
        message = EmailMessage()
        message["Subject"] = build_subject(jobs, now)
        message["From"] = f"JobWatch ES <{self.user}>"
        message["To"] = self.to
        message["Date"] = formatdate(localtime=True)
        message["Message-ID"] = make_msgid(domain="jobwatch.local")
        message.set_content(build_text(jobs, now))
        message.add_alternative(build_html(jobs, now), subtype="html")
        return message

    def send_notifications(self, jobs: list[Job]) -> list[SendResult]:
        if not jobs:
            return []
        if any(job.id is None for job in jobs):
            raise NotifierError("vaga sem id não pode ser notificada")

        error = self._send(self.build_message(jobs))
        if error is None:
            return [SendResult(job_id=job.id, ok=True) for job in jobs]
        return [SendResult(job_id=job.id, ok=False, error=error) for job in jobs]

    def _connect(self) -> smtplib.SMTP:
        if self.smtp_factory is not None:
            return self.smtp_factory(self.host, self.port, timeout=self.timeout)
        if self.port == 465:
            return smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout)
        return smtplib.SMTP(self.host, self.port, timeout=self.timeout)

    def _send(self, message: EmailMessage) -> str | None:
        """None se enviou; senão a mensagem de erro (sem a senha)."""
        last_error = "erro desconhecido"

        for _ in range(RETRIES):
            try:
                with self._connect() as smtp:
                    if self.port != 465:
                        smtp.starttls()
                    smtp.login(self.user, self.password)
                    smtp.send_message(message)
                return None
            except smtplib.SMTPAuthenticationError as exc:
                return f"autenticação recusada ({exc.smtp_code}): confira a senha de app"
            except smtplib.SMTPResponseException as exc:
                last_error = f"SMTP {exc.smtp_code}"
                if not 400 <= exc.smtp_code < 500:
                    return last_error
            except smtplib.SMTPRecipientsRefused:
                return f"destinatário recusado: {self.to}"
            except _TRANSIENT_ERRORS as exc:
                last_error = f"erro de rede: {type(exc).__name__}"
            except (smtplib.SMTPException, OSError) as exc:
                return f"falha no envio: {type(exc).__name__}"

        return f"falha após {RETRIES} tentativas: {last_error}"
