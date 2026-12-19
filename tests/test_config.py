import json
from pathlib import Path

import pytest

from config import ConfigError, load_config


def base_config() -> dict:
    return {
        "search": {"terms": ["python", "suporte"]},
        "filters": {
            "locations": ["serra", "vitoria"],
            "keywords": ["python", "suporte"],
            "levels": ["junior", "assistente"],
            "work_modes": ["presencial", "hibrido", "remoto"],
            "exclude": ["senior", "gerente"],
            "keyword_fields": ["title", "description"],
            "allow_unknown_location": False,
            "allow_unknown_level": True,
        },
        "runtime": {
            "timezone": "America/Sao_Paulo",
            "log_level": "INFO",
            "http_timeout_seconds": 15,
            "http_retries": 2,
            "run_timeout_seconds": 600,
        },
        "notifications": {
            "channel": "telegram",
            "max_per_run": 20,
            "send_interval_seconds": 1,
            "max_attempts": 5,
            "telegram_timeout_seconds": 10,
            "email_timeout_seconds": 30,
        },
    }


def write_config(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_carrega_config_valida(tmp_path: Path) -> None:
    data = base_config()
    assert load_config(write_config(tmp_path, data)) == data


def test_arquivo_ausente(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="não encontrado"):
        load_config(tmp_path / "nao_existe.json")


def test_json_invalido(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(ConfigError, match="JSON inválido"):
        load_config(path)


def test_secao_obrigatoria(tmp_path: Path) -> None:
    data = base_config()
    del data["notifications"]
    with pytest.raises(ConfigError, match="notifications"):
        load_config(write_config(tmp_path, data))


def test_modalidade_invalida(tmp_path: Path) -> None:
    data = base_config()
    data["filters"]["work_modes"] = ["home office"]
    with pytest.raises(ConfigError, match=r"filters\.work_modes\[0\]"):
        load_config(write_config(tmp_path, data))


def test_limite_invalido(tmp_path: Path) -> None:
    data = base_config()
    data["notifications"]["max_per_run"] = 0
    with pytest.raises(ConfigError, match=r"notifications\.max_per_run"):
        load_config(write_config(tmp_path, data))


def test_timezone_invalida(tmp_path: Path) -> None:
    data = base_config()
    data["runtime"]["timezone"] = "Marte/Base"
    with pytest.raises(ConfigError, match="fuso horário"):
        load_config(write_config(tmp_path, data))


def test_booleano_como_texto(tmp_path: Path) -> None:
    data = base_config()
    data["filters"]["allow_unknown_location"] = "sim"
    with pytest.raises(ConfigError, match="true ou false"):
        load_config(write_config(tmp_path, data))


def test_log_level_normalizado(tmp_path: Path) -> None:
    data = base_config()
    data["runtime"]["log_level"] = "debug"
    config = load_config(write_config(tmp_path, data))
    assert config["runtime"]["log_level"] == "DEBUG"


def test_search_terms_obrigatorio(tmp_path: Path) -> None:
    data = base_config()
    del data["search"]
    with pytest.raises(ConfigError, match="search"):
        load_config(write_config(tmp_path, data))


def test_search_terms_nao_pode_ser_vazio(tmp_path: Path) -> None:
    data = base_config()
    data["search"]["terms"] = []
    with pytest.raises(ConfigError, match=r"search\.terms"):
        load_config(write_config(tmp_path, data))


def test_keywords_vazia_e_permitida(tmp_path: Path) -> None:
    data = base_config()
    data["filters"]["keywords"] = []
    assert load_config(write_config(tmp_path, data))["filters"]["keywords"] == []


def test_canal_invalido(tmp_path: Path) -> None:
    data = base_config()
    data["notifications"]["channel"] = "sms"
    with pytest.raises(ConfigError, match="notifications.channel"):
        load_config(write_config(tmp_path, data))


def test_exclude_fields_invalido(tmp_path: Path) -> None:
    data = base_config()
    data["filters"]["exclude_fields"] = ["empresa"]
    with pytest.raises(ConfigError, match=r"filters\.exclude_fields\[0\]"):
        load_config(write_config(tmp_path, data))
