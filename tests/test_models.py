import pytest

from models import Job, JobValidationError, SendResult, job_from_dict


def test_converte_vaga_completa() -> None:
    job = job_from_dict(
        {
            "title": "Desenvolvedor Python Júnior",
            "company": "Empresa X",
            "location": "Serra, ES",
            "url": "https://exemplo.com/vaga/1",
            "source": "gupy",
            "description": "Desenvolvimento de aplicações",
            "published_at": "2026-12-01",
            "work_mode": "presencial",
            "id": 7,
        }
    )

    assert job == Job(
        title="Desenvolvedor Python Júnior",
        url="https://exemplo.com/vaga/1",
        source="gupy",
        company="Empresa X",
        location="Serra, ES",
        description="Desenvolvimento de aplicações",
        published_at="2026-12-01",
        work_mode="presencial",
        id=7,
    )


def test_campos_opcionais_ausentes_viram_none() -> None:
    job = job_from_dict(
        {
            "title": "QA Tester",
            "url": "http://exemplo.com/2",
            "source": "indeed",
        }
    )

    assert job.company is None
    assert job.location is None
    assert job.description is None
    assert job.published_at is None
    assert job.work_mode is None
    assert job.id is None


def test_remove_espacos_das_bordas() -> None:
    job = job_from_dict(
        {
            "title": "  Analista de Suporte  ",
            "url": " https://exemplo.com/3 ",
            "source": " gupy ",
            "company": "   ",
        }
    )

    assert job.title == "Analista de Suporte"
    assert job.url == "https://exemplo.com/3"
    assert job.source == "gupy"
    assert job.company is None


@pytest.mark.parametrize("field", ["title", "url", "source"])
def test_campo_obrigatorio_ausente(field: str) -> None:
    data = {
        "title": "QA Tester",
        "url": "https://exemplo.com/4",
        "source": "indeed",
    }
    del data[field]

    with pytest.raises(JobValidationError, match=field):
        job_from_dict(data)


@pytest.mark.parametrize("field", ["title", "url", "source"])
def test_campo_obrigatorio_vazio(field: str) -> None:
    data = {
        "title": "QA Tester",
        "url": "https://exemplo.com/5",
        "source": "indeed",
    }
    data[field] = "   "

    with pytest.raises(JobValidationError, match=field):
        job_from_dict(data)


@pytest.mark.parametrize("field", ["title", "url", "source"])
def test_campo_obrigatorio_com_tipo_errado(field: str) -> None:
    data = {
        "title": "QA Tester",
        "url": "https://exemplo.com/6",
        "source": "indeed",
    }
    data[field] = 123

    with pytest.raises(JobValidationError, match=field):
        job_from_dict(data)


def test_url_sem_protocolo_e_rejeitada() -> None:
    with pytest.raises(JobValidationError, match="http"):
        job_from_dict(
            {
                "title": "QA Tester",
                "url": "exemplo.com/vaga",
                "source": "indeed",
            }
        )


def test_campo_opcional_com_tipo_errado() -> None:
    with pytest.raises(JobValidationError, match="company"):
        job_from_dict(
            {
                "title": "QA Tester",
                "url": "https://exemplo.com/7",
                "source": "indeed",
                "company": 42,
            }
        )


def test_id_com_tipo_errado() -> None:
    with pytest.raises(JobValidationError, match="id"):
        job_from_dict(
            {
                "title": "QA Tester",
                "url": "https://exemplo.com/8",
                "source": "indeed",
                "id": "8",
            }
        )


def test_campos_desconhecidos_sao_ignorados() -> None:
    job = job_from_dict(
        {
            "title": "QA Tester",
            "url": "https://exemplo.com/9",
            "source": "indeed",
            "campo_estranho": "ignorado",
        }
    )

    assert job.title == "QA Tester"


def test_send_result_sucesso() -> None:
    result = SendResult(job_id=1, ok=True)

    assert result.ok is True
    assert result.error is None


def test_send_result_falha_exige_erro() -> None:
    with pytest.raises(ValueError, match="error"):
        SendResult(job_id=1, ok=False)


def test_send_result_sucesso_nao_aceita_erro() -> None:
    with pytest.raises(ValueError, match="error"):
        SendResult(job_id=1, ok=True, error="falhou")
