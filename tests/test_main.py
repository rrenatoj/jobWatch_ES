import logging
from pathlib import Path

import pytest

from database import Database
from main import CycleStats, run_cycle
from models import Job, SendResult


def make_config() -> dict:
    return {
        "search": {"terms": ["python", "suporte"]},
        "filters": {
            "locations": ["serra", "vitoria", "remoto"],
            "keywords": ["python", "ti"],
            "levels": ["junior", "assistente"],
            "work_modes": ["presencial", "hibrido", "remoto"],
            "exclude": ["senior", "gerente"],
            "keyword_fields": ["title", "description"],
            "allow_unknown_location": False,
            "allow_unknown_level": True,
        },
        "runtime": {"log_level": "INFO"},
        "notifications": {
            "max_per_run": 20,
            "send_interval_seconds": 0,
            "max_attempts": 3,
            "telegram_timeout_seconds": 10,
        },
    }


def aprovada(**overrides: object) -> Job:
    data: dict[str, object] = {
        "title": "Desenvolvedor Python Júnior",
        "url": "https://exemplo.com/vaga/1",
        "source": "fake",
        "company": "Empresa X",
        "location": "Serra, ES",
        "work_mode": "presencial",
    }
    data.update(overrides)
    return Job(**data)


def reprovada() -> Job:
    return aprovada(
        title="Gerente de TI",
        url="https://exemplo.com/vaga/2",
        location="Vitória, ES",
    )


class FakeNotifier:
    def __init__(self, results: list[SendResult] | None = None) -> None:
        self.results = results
        self.calls: list[list[Job]] = []

    def send_notifications(self, jobs: list[Job]) -> list[SendResult]:
        self.calls.append(list(jobs))
        if self.results is not None:
            return self.results
        return [SendResult(job_id=job.id, ok=True) for job in jobs]


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "jobs.db")
    yield database
    database.close()


def test_ciclo_completo_grava_e_notifica(db: Database) -> None:
    notifier = FakeNotifier()
    recebidos: list[list[str]] = []

    def coletor(terms: list[str]) -> list[Job]:
        recebidos.append(terms)
        return [aprovada(), reprovada()]

    stats = run_cycle(
        make_config(), {"fake": coletor}, db, notifier
    )

    assert stats == CycleStats(
        sources_ok=1,
        sources_failed=0,
        collected=2,
        approved=1,
        new=1,
        sent=1,
        failed_notifications=0,
        duration_seconds=stats.duration_seconds,
    )
    # coletores recebem search.terms, não filters.keywords
    assert recebidos == [["python", "suporte"]]
    assert notifier.calls[0][0].title == "Desenvolvedor Python Júnior"

    row = db.connection.execute("SELECT * FROM jobs").fetchone()
    assert row["notification_status"] == "sent"


def test_segunda_execucao_nao_duplica_nem_notifica(db: Database) -> None:
    notifier = FakeNotifier()
    coletor = lambda terms: [aprovada()]

    run_cycle(make_config(), {"fake": coletor}, db, notifier)
    stats = run_cycle(make_config(), {"fake": coletor}, db, notifier)

    assert stats.new == 0
    assert stats.sent == 0
    assert len(notifier.calls) == 1


def test_falha_de_um_coletor_nao_derruba_o_outro(db: Database) -> None:
    def quebrado(terms: list[str]) -> list[Job]:
        raise RuntimeError("site fora do ar")

    stats = run_cycle(
        make_config(),
        {"quebrado": quebrado, "bom": lambda terms: [aprovada()]},
        db,
        FakeNotifier(),
    )

    assert stats.sources_failed == 1
    assert stats.sources_ok == 1
    assert stats.approved == 1


def test_falha_de_notificacao_registra_tentativa(db: Database) -> None:
    notifier = FakeNotifier(
        [SendResult(job_id=1, ok=False, error="HTTP 401: Unauthorized")]
    )

    stats = run_cycle(
        make_config(), {"fake": lambda terms: [aprovada()]}, db, notifier
    )

    assert stats.sent == 0
    assert stats.failed_notifications == 1
    row = db.connection.execute("SELECT * FROM jobs").fetchone()
    assert row["notification_status"] == "pending"
    assert row["notification_attempts"] == 1
    assert row["last_notification_error"] == "HTTP 401: Unauthorized"


def test_seed_grava_sem_notificar(db: Database) -> None:
    stats = run_cycle(
        make_config(), {"fake": lambda terms: [aprovada()]}, db, None, seed=True
    )

    assert stats.new == 1
    assert stats.sent == 0
    row = db.connection.execute("SELECT * FROM jobs").fetchone()
    assert row["notification_status"] == "skipped"
    assert row["notified_at"] is None


def test_depois_do_seed_so_vaga_nova_e_notificada(db: Database) -> None:
    antiga = aprovada()
    nova = aprovada(title="Analista de TI Júnior", url="https://exemplo.com/vaga/2")
    run_cycle(make_config(), {"fake": lambda terms: [antiga]}, db, None, seed=True)

    notifier = FakeNotifier()
    stats = run_cycle(
        make_config(), {"fake": lambda terms: [antiga, nova]}, db, notifier
    )

    assert stats.new == 1
    assert stats.sent == 1
    assert [job.title for job in notifier.calls[0]] == ["Analista de TI Júnior"]


def test_seed_nao_mexe_em_pendente_antiga(db: Database) -> None:
    notifier = FakeNotifier(
        [SendResult(job_id=1, ok=False, error="HTTP 500: erro")]
    )
    run_cycle(make_config(), {"fake": lambda terms: [aprovada()]}, db, notifier)

    run_cycle(make_config(), {"fake": lambda terms: [aprovada()]}, db, None, seed=True)

    assert [job.id for job in db.get_pending_notifications()] == [1]


def test_main_recusa_dry_run_com_seed() -> None:
    from main import main

    with pytest.raises(SystemExit):
        main(["--dry-run", "--seed"])


def test_dry_run_nao_cria_banco_nem_notifica(tmp_path: Path) -> None:
    banco = tmp_path / "jobs.db"

    stats = run_cycle(
        make_config(), {"fake": lambda terms: [aprovada()]}, None, None, dry_run=True
    )

    assert stats.approved == 1
    assert stats.new == 0
    assert not banco.exists()


def test_resumo_no_log(db: Database, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="main"):
        run_cycle(make_config(), {"fake": lambda terms: [aprovada()]}, db, FakeNotifier())

    assert "resumo fontes=1/1" in caplog.text
    assert "aprovadas=1" in caplog.text
    assert "novas=1" in caplog.text


def test_build_notifier_escolhe_o_canal(monkeypatch: pytest.MonkeyPatch) -> None:
    from email_notifier import EmailNotifier
    from main import build_notifier
    from notifier import TelegramNotifier

    monkeypatch.setenv("EMAIL_USER", "eu@gmail.com")
    monkeypatch.setenv("EMAIL_PASSWORD", "senha")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "c")
    config = make_config()
    config["runtime"]["timezone"] = "America/Sao_Paulo"
    config["notifications"]["email_timeout_seconds"] = 30

    config["notifications"]["channel"] = "email"
    assert isinstance(build_notifier(config), EmailNotifier)

    config["notifications"]["channel"] = "telegram"
    assert isinstance(build_notifier(config), TelegramNotifier)
