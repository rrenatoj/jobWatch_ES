from pathlib import Path

import pytest

from database import (
    SCHEMA_VERSION,
    Database,
    DatabaseError,
    normalize_url,
    utc_now_iso,
)
from models import Job


def make_job(**overrides: object) -> Job:
    data: dict[str, object] = {
        "title": "Desenvolvedor Python Júnior",
        "url": "https://exemplo.com/vaga/1",
        "source": "gupy",
        "company": "Empresa X",
        "location": "Serra, ES",
        "description": "Desenvolvimento",
        "work_mode": "presencial",
    }
    data.update(overrides)
    return Job(**data)


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "jobs.db")
    yield database
    database.close()


def test_schema_criado_na_versao_atual(tmp_path: Path) -> None:
    with Database(tmp_path / "jobs.db") as database:
        version = database.connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in database.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    assert version == SCHEMA_VERSION == 2
    assert "jobs" in tables


def test_reabrir_banco_nao_reaplica_migracao(tmp_path: Path) -> None:
    path = tmp_path / "jobs.db"
    with Database(path):
        pass
    with Database(path) as database:
        version = database.connection.execute("PRAGMA user_version").fetchone()[0]

    assert version == SCHEMA_VERSION


def test_versao_futura_falha(tmp_path: Path) -> None:
    path = tmp_path / "jobs.db"
    with Database(path) as database:
        database.connection.execute("PRAGMA user_version = 99")

    with pytest.raises(DatabaseError, match="versão 99"):
        Database(path)


def test_salva_vaga_nova_com_id_e_pending(db: Database) -> None:
    novas = db.save_new_jobs([make_job()])

    assert len(novas) == 1
    assert novas[0].id is not None

    row = db.connection.execute("SELECT * FROM jobs").fetchone()
    assert row["notification_status"] == "pending"
    assert row["notification_attempts"] == 0
    assert row["first_seen_at"] == row["last_seen_at"]


def test_url_repetida_nao_duplica(db: Database) -> None:
    primeira = db.save_new_jobs([make_job()])
    segunda = db.save_new_jobs([make_job()])

    total = db.connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]

    assert len(primeira) == 1
    assert segunda == []
    assert total == 1


def test_url_com_rastreamento_e_mesma_vaga(db: Database) -> None:
    db.save_new_jobs([make_job(url="https://exemplo.com/vaga/1")])
    novas = db.save_new_jobs(
        [
            make_job(
                url="https://EXEMPLO.com/vaga/1/?utm_source=telegram#topo"
            )
        ]
    )

    total = db.connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]

    assert novas == []
    assert total == 1


def test_vaga_repetida_atualiza_campos_e_preserva_status(db: Database) -> None:
    (nova,) = db.save_new_jobs([make_job()])
    db.mark_notifications_sent([nova.id])

    db.save_new_jobs([make_job(title="Desenvolvedor Python Pleno")])

    row = db.connection.execute("SELECT * FROM jobs").fetchone()
    assert row["title"] == "Desenvolvedor Python Pleno"
    assert row["notification_status"] == "sent"
    assert row["source"] == "gupy"


def test_pendentes_em_ordem_de_descoberta(db: Database) -> None:
    (a,) = db.save_new_jobs([make_job(url="https://exemplo.com/a", title="A")])
    (b,) = db.save_new_jobs([make_job(url="https://exemplo.com/b", title="B")])

    pendentes = db.get_pending_notifications()

    assert [job.id for job in pendentes] == [a.id, b.id]


def test_pendentes_respeitam_limite(db: Database) -> None:
    db.save_new_jobs(
        [make_job(url=f"https://exemplo.com/{index}") for index in range(5)]
    )

    assert len(db.get_pending_notifications(limit=2)) == 2


def test_marcar_enviada_preenche_notified_at(db: Database) -> None:
    (nova,) = db.save_new_jobs([make_job()])

    db.mark_notifications_sent([nova.id])

    row = db.connection.execute("SELECT * FROM jobs").fetchone()
    assert row["notification_status"] == "sent"
    assert row["notified_at"] is not None
    assert db.get_pending_notifications() == []


def test_falha_incrementa_e_mantem_pendente(db: Database) -> None:
    (nova,) = db.save_new_jobs([make_job()])

    db.record_notification_failure(nova.id, "timeout", max_attempts=5)

    row = db.connection.execute("SELECT * FROM jobs").fetchone()
    assert row["notification_attempts"] == 1
    assert row["notification_status"] == "pending"
    assert row["last_notification_error"] == "timeout"


def test_falha_no_limite_vira_failed(db: Database) -> None:
    (nova,) = db.save_new_jobs([make_job()])

    for _ in range(5):
        db.record_notification_failure(nova.id, "401", max_attempts=5)

    row = db.connection.execute("SELECT * FROM jobs").fetchone()
    assert row["notification_attempts"] == 5
    assert row["notification_status"] == "failed"


def test_falha_em_vaga_inexistente(db: Database) -> None:
    with pytest.raises(DatabaseError, match="não encontrada"):
        db.record_notification_failure(999, "erro", max_attempts=5)


def test_marcar_lista_vazia_nao_faz_nada(db: Database) -> None:
    db.mark_notifications_sent([])


def test_normalize_url() -> None:
    assert (
        normalize_url("HTTPS://Site.COM/Vaga/123/?utm_source=x&b=2&a=1#topo")
        == "https://site.com/Vaga/123?a=1&b=2"
    )
    assert normalize_url("https://site.com/") == "https://site.com/"
    assert normalize_url("https://site.com") == "https://site.com"
    assert normalize_url("https://site.com/vaga?fbclid=1&ref=abc") == (
        "https://site.com/vaga"
    )


def test_normalize_url_rejeita_invalida() -> None:
    with pytest.raises(ValueError, match="URL inválida"):
        normalize_url("ftp://exemplo.com/vaga")


def test_utc_now_iso_formato() -> None:
    value = utc_now_iso()

    assert value.endswith("Z")
    assert len(value) == 20


def test_migracao_1_para_2_preserva_vagas(tmp_path: Path) -> None:
    import sqlite3

    from database import _migration_1

    path = tmp_path / "jobs.db"
    connection = sqlite3.connect(path)
    _migration_1(connection)
    connection.execute(
        """
        INSERT INTO jobs (title, url, url_normalized, source,
                          first_seen_at, last_seen_at, notification_status)
        VALUES ('Antiga', 'https://e.com/1', 'https://e.com/1', 'gupy',
                '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 'sent')
        """
    )
    connection.execute("PRAGMA user_version = 1")
    connection.commit()
    connection.close()

    with Database(path) as database:
        version = database.connection.execute("PRAGMA user_version").fetchone()[0]
        row = database.connection.execute("SELECT * FROM jobs").fetchone()
        indices = {
            r[0]
            for r in database.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        database.mark_notifications_skipped([row["id"]])
        status = database.connection.execute(
            "SELECT notification_status FROM jobs"
        ).fetchone()[0]

    assert version == 2
    assert row["title"] == "Antiga"
    assert row["notification_status"] == "sent"
    assert {"idx_jobs_pending", "idx_jobs_first_seen", "idx_jobs_source"} <= indices
    # só pending vira skipped: uma vaga já enviada não muda
    assert status == "sent"


def test_marcar_skipped_tira_da_fila(db: Database) -> None:
    novas = db.save_new_jobs(
        [make_job(), make_job(url="https://exemplo.com/vaga/2")]
    )

    db.mark_notifications_skipped([novas[0].id])

    pendentes = db.get_pending_notifications()
    assert [job.id for job in pendentes] == [novas[1].id]
    status = db.connection.execute(
        "SELECT notification_status FROM jobs WHERE id = ?", (novas[0].id,)
    ).fetchone()[0]
    assert status == "skipped"


def test_skipped_continua_deduplicando(db: Database) -> None:
    novas = db.save_new_jobs([make_job()])
    db.mark_notifications_skipped([novas[0].id])

    assert db.save_new_jobs([make_job()]) == []
    assert db.get_pending_notifications() == []


def test_marcar_skipped_lista_vazia_nao_faz_nada(db: Database) -> None:
    db.mark_notifications_skipped([])
