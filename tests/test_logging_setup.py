import logging
from datetime import datetime, timezone
from pathlib import Path

import pytest

from logging_setup import make_run_id, setup_logging


@pytest.fixture(autouse=True)
def reset_logging() -> None:
    yield
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()


def flush_handlers() -> None:
    for handler in logging.getLogger().handlers:
        handler.flush()


def test_run_id_formato() -> None:
    fixed = datetime(2026, 12, 6, 0, 5, 0, tzinfo=timezone.utc)
    assert make_run_id(fixed) == "20261206T000500Z"


def test_grava_run_id_no_arquivo(tmp_path: Path) -> None:
    log_file = setup_logging("RUN123", log_dir=tmp_path, log_to_stdout=False)
    logging.getLogger("teste").info("mensagem")
    flush_handlers()

    conteudo = log_file.read_text(encoding="utf-8")
    assert "run=RUN123" in conteudo
    assert "teste mensagem" in conteudo


def test_nao_duplica_handlers(tmp_path: Path) -> None:
    setup_logging("RUN123", log_dir=tmp_path, log_to_stdout=False)
    setup_logging("RUN123", log_dir=tmp_path, log_to_stdout=False)

    logging.getLogger("teste").info("única")
    flush_handlers()

    conteudo = (tmp_path / "jobwatch.log").read_text(encoding="utf-8")
    assert conteudo.count("única") == 1
