from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from collectors import COLLECTORS
from config import ConfigError, load_config
from database import Database, DatabaseError
from filters import filter_jobs
from logging_setup import make_run_id, setup_logging
from models import Job
from notifier import NotifierError, TelegramNotifier

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

Collector = Callable[[list[str]], list[Job]]


@dataclass
class CycleStats:
    sources_ok: int = 0
    sources_failed: int = 0
    collected: int = 0
    approved: int = 0
    new: int = 0
    sent: int = 0
    failed_notifications: int = 0
    duration_seconds: float = 0.0


def run_cycle(
    config: dict[str, Any],
    collectors: Mapping[str, Collector],
    database: Database | None,
    notifier: TelegramNotifier | None,
    *,
    dry_run: bool = False,
) -> CycleStats:
    log = logging.getLogger("main")
    stats = CycleStats()
    started = time.monotonic()
    search_terms = config["search"]["terms"]

    collected: list[Job] = []
    for name, collect in collectors.items():
        try:
            jobs = collect(search_terms)
        except Exception as exc:
            stats.sources_failed += 1
            log.warning("coletor %s falhou: %s", name, exc)
            continue

        stats.sources_ok += 1
        stats.collected += len(jobs)
        log.info("coletor %s: %d vagas", name, len(jobs))
        collected.extend(jobs)

    approved = filter_jobs(collected, config)
    stats.approved = len(approved)
    log.info(
        "filtro: %d coletadas -> %d aprovadas", stats.collected, stats.approved
    )

    if dry_run:
        stats.duration_seconds = round(time.monotonic() - started, 1)
        log.info("dry-run: nenhuma gravação e nenhum envio")
        _log_summary(log, stats)
        return stats

    if database is None or notifier is None:
        raise ValueError("execução normal exige database e notifier")

    new_jobs = database.save_new_jobs(approved)
    stats.new = len(new_jobs)
    log.info("banco: %d novas", stats.new)

    limits = config["notifications"]
    pending = database.get_pending_notifications(limit=limits["max_per_run"])
    if pending:
        results = notifier.send_notifications(pending)
        sent_ids: list[int] = []

        for result in results:
            if result.ok:
                sent_ids.append(result.job_id)
                continue

            stats.failed_notifications += 1
            log.warning(
                "falha ao notificar vaga %s: %s", result.job_id, result.error
            )
            database.record_notification_failure(
                result.job_id,
                result.error or "erro desconhecido",
                limits["max_attempts"],
            )

        if sent_ids:
            database.mark_notifications_sent(sent_ids)
            stats.sent = len(sent_ids)

        log.info(
            "notificações: %d enviadas, %d falhas",
            stats.sent,
            stats.failed_notifications,
        )
    else:
        log.info("notificações: nenhuma pendente")

    stats.duration_seconds = round(time.monotonic() - started, 1)
    _log_summary(log, stats)
    return stats


def _log_summary(log: logging.Logger, stats: CycleStats) -> None:
    log.info(
        "resumo fontes=%d/%d coletadas=%d aprovadas=%d novas=%d enviadas=%d falhas=%d duracao=%.1fs",
        stats.sources_ok,
        stats.sources_ok + stats.sources_failed,
        stats.collected,
        stats.approved,
        stats.new,
        stats.sent,
        stats.failed_notifications,
        stats.duration_seconds,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jobwatch",
        description="JobWatch ES — monitor pessoal de vagas",
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help="caminho do config.json (padrão: config.json)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="executa sem gravar no banco e sem enviar notificações",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if load_dotenv is not None:
        load_dotenv()

    run_id = make_run_id()

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        setup_logging(run_id)
        logging.getLogger("main").error("config inválida: %s", exc)
        return 1

    runtime = config["runtime"]
    setup_logging(run_id, level=runtime["log_level"])
    log = logging.getLogger("main")
    log.info("início")

    if args.dry_run:
        run_cycle(config, COLLECTORS, None, None, dry_run=True)
        return 0

    notification_config = config["notifications"]
    try:
        notifier = TelegramNotifier(
            timeout=notification_config["telegram_timeout_seconds"],
            interval=notification_config["send_interval_seconds"],
        )
        database = Database("jobs.db")
    except (NotifierError, DatabaseError) as exc:
        log.error("não foi possível iniciar: %s", exc)
        return 1

    try:
        with database:
            run_cycle(config, COLLECTORS, database, notifier)
    except (DatabaseError, sqlite3.Error) as exc:
        log.error("falha de banco: %s", exc)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
