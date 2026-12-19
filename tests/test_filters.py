import pytest

from filters import filter_jobs, normalize_text, rejection_reason
from models import Job


def make_config() -> dict:
    return {
        "filters": {
            "locations": ["serra", "vitoria", "vila velha", "espirito santo", "remoto"],
            "keywords": [
                "python",
                "suporte",
                "desenvolvimento",
                "redes",
                "qa",
                "dados",
                "ti",
            ],
            "levels": ["junior", "jr", "assistente", "tecnico", "entry level"],
            "work_modes": ["presencial", "hibrido", "remoto"],
            "exclude": ["senior", "gerente", "diretor", "estagio", "estagiario"],
            "keyword_fields": ["title", "description"],
            "allow_unknown_location": False,
            "allow_unknown_level": True,
        }
    }


def make_job(**overrides: object) -> Job:
    data: dict[str, object] = {
        "title": "Desenvolvedor Python Júnior",
        "url": "https://exemplo.com/vaga/1",
        "source": "fake",
        "company": "Empresa X",
        "location": "Serra, ES",
        "description": "Desenvolvimento de aplicações",
        "work_mode": "presencial",
    }
    data.update(overrides)
    return Job(**data)


def test_exemplos_do_documento_04() -> None:
    config = make_config()

    aprovada = make_job()
    gerente = make_job(title="Gerente de TI", location="Vitória, ES")
    senior = make_job(title="Analista de Suporte Sênior")
    remoto = make_job(
        title="QA Tester", location="Remoto", work_mode="remoto"
    )
    estagio = make_job(title="Estágio em Dados", location="Vila Velha, ES")
    sem_local = make_job(title="Desenvolvedor Python", location=None)
    sem_keyword = make_job(
        title="Auxiliar Administrativo", description="Rotinas de escritório"
    )

    assert rejection_reason(aprovada, config) is None
    assert rejection_reason(gerente, config) == "termo excluído"
    assert rejection_reason(senior, config) == "termo excluído"
    assert rejection_reason(remoto, config) is None
    assert rejection_reason(estagio, config) == "termo excluído"
    assert rejection_reason(sem_local, config) == "localidade desconhecida"
    assert rejection_reason(sem_keyword, config) == "sem palavra-chave"


def test_normaliza_acentos_e_caixa() -> None:
    assert normalize_text("  Júnior  ") == "junior"
    assert normalize_text("Híbrido") == "hibrido"
    assert normalize_text("ENTRY-LEVEL") == "entry level"


def test_palavra_inteira_nao_casa_pedaco() -> None:
    config = make_config()
    job = make_job(title="Analista de Atividades", description="Rotinas")

    assert rejection_reason(job, config) == "sem palavra-chave"


def test_palavra_inteira_casa_termo_curto() -> None:
    config = make_config()
    job = make_job(title="Analista de TI", description="Suporte interno")

    assert rejection_reason(job, config) is None


def test_termo_composto_exige_todas_as_palavras() -> None:
    config = make_config()
    job = make_job(title="QA Tester", location="Vila Velha, ES")

    assert rejection_reason(job, config) is None


def test_exclusao_vence_palavra_chave() -> None:
    config = make_config()
    job = make_job(title="Suporte Sênior")

    assert rejection_reason(job, config) == "termo excluído"


def test_exclusao_olha_descricao() -> None:
    config = make_config()
    job = make_job(
        title="Analista de Suporte",
        description="Vaga sênior com foco em liderança",
    )

    assert rejection_reason(job, config) == "termo excluído"


def test_keyword_na_descricao() -> None:
    config = make_config()
    job = make_job(
        title="Analista Administrativo",
        description="Desejável conhecimento em Python",
    )

    assert rejection_reason(job, config) is None


def test_localidade_desconhecida_pode_ser_permitida() -> None:
    config = make_config()
    config["filters"]["allow_unknown_location"] = True
    job = make_job(location=None)

    assert rejection_reason(job, config) is None


def test_localidade_conhecida_mas_fora_da_lista_reprova() -> None:
    config = make_config()
    config["filters"]["allow_unknown_location"] = True
    job = make_job(location="São Paulo, SP")

    assert rejection_reason(job, config) == "fora da região"


def test_nivel_desconhecido_permitido_por_padrao() -> None:
    config = make_config()
    job = make_job(title="Desenvolvedor Python", description="Python")

    assert rejection_reason(job, config) is None


def test_nivel_desconhecido_reprova_quando_configurado() -> None:
    config = make_config()
    config["filters"]["allow_unknown_level"] = False
    job = make_job(title="Desenvolvedor Python", description="Python")

    assert rejection_reason(job, config) == "nível não aceito"


def test_nivel_aceito_passa_com_exigencia_ligada() -> None:
    config = make_config()
    config["filters"]["allow_unknown_level"] = False
    job = make_job(title="Desenvolvedor Python Júnior")

    assert rejection_reason(job, config) is None


def test_modalidade_ausente_passa() -> None:
    config = make_config()
    job = make_job(work_mode=None)

    assert rejection_reason(job, config) is None


def test_modalidade_desconhecida_reprova() -> None:
    config = make_config()
    job = make_job(work_mode="Home office")

    assert rejection_reason(job, config) == "modalidade não aceita"


def test_lista_de_exclusao_vazia_e_permitida() -> None:
    config = make_config()
    config["filters"]["exclude"] = []
    job = make_job(title="Gerente de TI")

    assert rejection_reason(job, config) is None


def test_keywords_vazia_aceita_qualquer_area() -> None:
    config = make_config()
    config["filters"]["keywords"] = []
    job = make_job(title="Auxiliar Administrativo")

    assert rejection_reason(job, config) is None


def test_keywords_vazia_mantem_as_outras_regras() -> None:
    config = make_config()
    config["filters"]["keywords"] = []

    assert rejection_reason(make_job(title="Gerente Comercial"), config) == "termo excluído"
    assert rejection_reason(make_job(location="Cariacica"), config) == "fora da região"


def test_filter_jobs_preserva_ordem_e_so_aprovadas() -> None:
    config = make_config()
    jobs = [
        make_job(title="Desenvolvedor Python Júnior", url="https://exemplo.com/1"),
        make_job(title="Gerente de TI", url="https://exemplo.com/2"),
        make_job(title="QA Tester", url="https://exemplo.com/3", location="Remoto"),
    ]

    aprovadas = filter_jobs(jobs, config)

    assert [job.url for job in aprovadas] == [
        "https://exemplo.com/1",
        "https://exemplo.com/3",
    ]


@pytest.mark.parametrize(
    ("location", "esperado"),
    [
        ("Serra", None),
        ("VITÓRIA", None),
        ("Vila Velha - ES", None),
        ("Espírito Santo", None),
        ("Remoto", None),
        ("Cariacica", "fora da região"),
    ],
)
def test_localidades(location: str, esperado: str | None) -> None:
    config = make_config()
    job = make_job(location=location)

    assert rejection_reason(job, config) == esperado


def test_exclude_fields_so_titulo_ignora_descricao() -> None:
    config = make_config()
    config["filters"]["exclude"] = ["banco de talentos"]
    config["filters"]["exclude_fields"] = ["title"]

    vaga = make_job(
        title="Analista de Dados Júnior",
        description="Você também entrará no nosso banco de talentos.",
    )
    banco = make_job(title="Banco de Talentos - Analista de Dados")

    assert rejection_reason(vaga, config) is None
    assert rejection_reason(banco, config) == "termo excluído"


def test_exclude_fields_padrao_olha_titulo_e_descricao() -> None:
    config = make_config()
    config["filters"]["exclude"] = ["banco de talentos"]
    vaga = make_job(
        title="Analista de Dados Júnior",
        description="Você também entrará no nosso banco de talentos.",
    )

    assert rejection_reason(vaga, config) == "termo excluído"
