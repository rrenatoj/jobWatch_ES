from __future__ import annotations

import argparse
import logging
import sys

from config import ConfigError, load_config
from logging_setup import make_run_id, setup_logging

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None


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
    log.info("config carregada de %s", args.config)
    if args.dry_run:
        log.info("modo dry-run: nada será gravado nem enviado")
    log.info("M0 concluído; próximo passo: models.py")

    return 0


if __name__ == "__main__":
    sys.exit(main())
