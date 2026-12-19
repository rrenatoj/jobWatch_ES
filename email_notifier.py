"""Notificação por e-mail: um resumo HTML por ciclo, com as vagas em seções
(para você, outras de TI, outras áreas, antigas).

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
from datetime import date, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from zoneinfo import ZoneInfo

from filters import _matches_any, _tokens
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


# --- Triagem: em que seção do e-mail cada vaga aparece --------------------
#
# Só apresentação: não decide o que é gravado nem enviado (isso é do filtro).
# A lista é aproximada de propósito; o filtro continua amplo (ADR D80).

TECH_TERMS = [
    "ti", "tecnologia da informacao", "informatica", "computacao",
    "dev", "devs", "desenvolvedor", "desenvolvedora", "programador", "programadora",
    "software", "sistemas", "full stack", "fullstack", "front end", "frontend",
    "back end", "backend", "web", "mobile", "python", "java", "javascript",
    "php", "sql", "dados", "data", "banco de dados", "qa", "testes", "devops",
    "cloud", "infraestrutura", "redes", "noc", "seguranca da informacao",
    "suporte tecnico", "analista suporte", "tecnico suporte", "help desk",
    "helpdesk", "service desk", "ux", "ui", "rpa", "red team", "pentest",
    "ciberseguranca", "cybersecurity", "soc",
]
SENIOR_TERMS = [
    "senior", "sr", "pleno", "pl", "especialista", "coordenador", "coordenadora",
    "gerente", "lider", "lead", "supervisor", "supervisora", "head", "diretor",
    "diretora", "iii",
]
INTERNSHIP_TERMS = ["estagio", "estagiario", "estagiaria", "aprendiz"]
# Áreas que citam "TI" ou "redes" sem ser vaga de tecnologia.
NOT_TECH_TERMS = [
    "redes sociais", "account", "vendas", "vendedor", "vendedora", "comercial",
    "marketing", "professor", "professora", "employer branding",
]
OLD_AFTER_DAYS = 30

SECTION_FOR_YOU = "para_voce"
SECTION_TECH = "ti"
SECTION_OTHER = "outras"
SECTION_OLD = "antigas"

SECTIONS = [
    (SECTION_FOR_YOU, "Para você", "TI em nível de entrada. Mais recentes primeiro."),
    (SECTION_TECH, "Outras vagas de TI", "Sênior, pleno, liderança ou estágio."),
    (SECTION_OTHER, "Outras áreas", "Passaram no filtro, mas não parecem ser de TI."),
    (
        SECTION_OLD,
        f"Publicadas há mais de {OLD_AFTER_DAYS} dias",
        "Ainda abertas na fonte, mas antigas. Muitas são cadastro permanente.",
    ),
]

WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def _published_date(job: Job) -> date | None:
    value = (job.published_at or "")[:10]
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _age_days(job: Job, now: datetime) -> int | None:
    published = _published_date(job)
    if published is None:
        return None
    return max((now.date() - published).days, 0)


def _title_has(job: Job, terms: list[str]) -> bool:
    return _matches_any(_tokens(job.title), terms)


def classify(job: Job, now: datetime) -> str:
    """Seção do e-mail: para_voce, ti, outras ou antigas."""
    age = _age_days(job, now)
    if age is not None and age > OLD_AFTER_DAYS:
        return SECTION_OLD
    if not _title_has(job, TECH_TERMS) or _title_has(job, NOT_TECH_TERMS):
        return SECTION_OTHER
    if _title_has(job, SENIOR_TERMS) or _title_has(job, INTERNSHIP_TERMS):
        return SECTION_TECH
    return SECTION_FOR_YOU


def group_jobs(jobs: list[Job], now: datetime) -> list[tuple[str, str, str, list[Job]]]:
    """Seções não vazias, na ordem de SECTIONS; dentro, mais recentes primeiro."""
    buckets: dict[str, list[Job]] = {key: [] for key, _, _, in SECTIONS}
    for job in jobs:
        buckets[classify(job, now)].append(job)

    def newest_first(job: Job) -> tuple[int, int]:
        age = _age_days(job, now)
        return (age is None, age if age is not None else 0)

    return [
        (key, title, note, sorted(buckets[key], key=newest_first))
        for key, title, note in SECTIONS
        if buckets[key]
    ]


def _where(job: Job) -> str:
    """Empresa e lugar em prosa: "Empresa X, Serra, Espírito Santo (híbrido)"."""
    work_mode = WORK_MODE_NAMES.get(job.work_mode or "")
    location = job.location
    if location and work_mode and location.casefold() == work_mode.casefold():
        location, work_mode = None, work_mode.lower()  # evita "Remoto (remoto)"
    text = ", ".join(part for part in (job.company, location) if part)
    if work_mode:
        mode = work_mode.lower()
        text = f"{text} ({mode})" if text else mode.capitalize()
    return text


def _when(job: Job, now: datetime) -> str:
    age = _age_days(job, now)
    if age is None:
        return "sem data"
    if age > OLD_AFTER_DAYS:
        published = _published_date(job)
        return f"publicada em {published:%d/%m/%Y}"
    if age == 0:
        return "hoje"
    if age == 1:
        return "ontem"
    return f"há {age} dias"


def _origin(job: Job, now: datetime) -> str:
    return f"{_source_name(job.source)}, {_when(job, now)}"


def build_subject(jobs: list[Job], now: datetime) -> str:
    total = len(jobs)
    noun = "vaga nova" if total == 1 else "vagas novas"
    for_you = sum(1 for job in jobs if classify(job, now) == SECTION_FOR_YOU)
    if for_you:
        return f"JobWatch ES ({now:%d/%m}): {for_you} para você, {total} {noun}"
    return f"JobWatch ES ({now:%d/%m}): {total} {noun}"


def _headline(jobs: list[Job], now: datetime) -> tuple[str, str]:
    total = len(jobs)
    for_you = sum(1 for job in jobs if classify(job, now) == SECTION_FOR_YOU)
    noun = "vaga nova" if total == 1 else "vagas novas"
    if for_you == 1:
        title = "1 vaga para você"
    elif for_you:
        title = f"{for_you} vagas para você"
    else:
        title = "Nenhuma vaga de TI de entrada neste ciclo"
    sub = (
        f"{total} {noun} no ciclo das {now:%H:%M} de "
        f"{WEEKDAYS[now.weekday()]}, {now:%d/%m/%Y}."
    )
    return title, sub


def build_text(jobs: list[Job], now: datetime) -> str:
    title, sub = _headline(jobs, now)
    lines = [title, sub, ""]
    for _, section_title, note, group in group_jobs(jobs, now):
        lines.append(f"== {section_title} ({len(group)})")
        lines.append(note)
        lines.append("")
        for job in group:
            lines.append(f"- {job.title}")
            where = _where(job)
            if where:
                lines.append(f"  {where}")
            lines.append(f"  {_origin(job, now)}")
            lines.append(f"  {job.url}")
        lines.append("")
    lines.append(EXCLUDE_TIP)
    return "\n".join(lines)


# --- HTML -----------------------------------------------------------------
#
# E-mail: estilos inline e tabelas, porque o Gmail ignora CSS externo.
# Paleta: folha branca sobre cinza frio, tinta grafite e um verde-petróleo
# só para o que é "para você".

FONT = "Verdana, 'DejaVu Sans', Geneva, sans-serif"
PAGE_BG = "#E8ECEF"
SHEET_BG = "#FFFFFF"
INK = "#1B2228"
MUTED = "#56616B"
RULE = "#D5DBE0"
ACCENT = "#0E5E4E"
ACCENT_TINT = "#E6F2EE"

EXCLUDE_TIP = (
    "Para parar de receber um tipo de vaga, acrescente uma palavra do título "
    "em filters.exclude no config.json."
)


def _job_html(
    job: Job, now: datetime, *, size: int, color: str, gap: int, weight: str
) -> str:
    esc = html.escape
    where = _where(job)
    where_html = (
        f'<div style="font-size:13px;line-height:1.5;color:{INK};margin-top:4px;">'
        f"{esc(where)}</div>"
        if where
        else ""
    )
    return (
        f'<tr><td style="padding:{gap}px 0;border-bottom:1px solid {RULE};">'
        f'<a href="{esc(job.url, quote=True)}" style="font-size:{size}px;'
        f"line-height:1.35;font-weight:{weight};color:{color};"
        f'text-decoration:underline;">{esc(job.title)}</a>'
        f"{where_html}"
        f'<div style="font-size:12px;line-height:1.5;color:{MUTED};margin-top:2px;">'
        f"{esc(_origin(job, now))}</div>"
        "</td></tr>"
    )


def _section_html(key: str, title: str, note: str, group: list[Job], now: datetime) -> str:
    esc = html.escape
    featured = key == SECTION_FOR_YOU
    compact = key in (SECTION_OTHER, SECTION_OLD)
    size = 17 if featured else (14 if compact else 15)
    color = ACCENT if featured else INK
    gap = 6 if compact else 12
    weight = "normal" if compact else "bold"
    rows = "".join(
        _job_html(job, now, size=size, color=color, gap=gap, weight=weight)
        for job in group
    )
    note_html = (
        f'<p style="margin:4px 0 6px;font-size:13px;line-height:1.5;color:{MUTED};">'
        f"{esc(note)}</p>"
    )
    heading = (
        f'<h2 style="margin:0;font-size:17px;line-height:1.3;color:{INK};">'
        f"{esc(title)} "
        f'<span style="font-weight:normal;color:{MUTED};">({len(group)})</span></h2>'
        f"{note_html}"
    )
    table = (
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0">'
        f"{rows}</table>"
    )
    if featured:
        # Sem título próprio: o h1 logo acima já diz "N vagas para você".
        return (
            f'<div style="background:{ACCENT_TINT};padding:10px 20px 8px;'
            f'margin:0 -20px 32px;">{note_html}{table}</div>'
        )
    return f'<div style="margin:0 0 32px;">{heading}{table}</div>'


def build_html(jobs: list[Job], now: datetime) -> str:
    esc = html.escape
    title, sub = _headline(jobs, now)
    sections = "".join(
        _section_html(key, section_title, note, group, now)
        for key, section_title, note, group in group_jobs(jobs, now)
    )
    return (
        "<!DOCTYPE html>"
        '<html lang="pt-BR"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{esc(build_subject(jobs, now))}</title></head>"
        f'<body style="margin:0;padding:0;background:{PAGE_BG};">'
        f'<div style="max-width:600px;margin:0 auto;padding:16px 0;">'
        f'<div style="background:{SHEET_BG};padding:28px 20px 20px;'
        f'font-family:{FONT};color:{INK};">'
        f'<h1 style="margin:0;font-size:22px;line-height:1.25;color:{INK};">'
        f"{esc(title)}</h1>"
        f'<p style="margin:6px 0 28px;font-size:14px;line-height:1.5;color:{MUTED};">'
        f"{esc(sub)}</p>"
        f"{sections}"
        f'<p style="margin:8px 0 0;padding-top:16px;border-top:1px solid {RULE};'
        f'font-size:13px;line-height:1.5;color:{MUTED};">{esc(EXCLUDE_TIP)}<br>'
        "JobWatch ES, rodando no seu celular.</p>"
        "</div></div></body></html>"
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
