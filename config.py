from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ALLOWED_WORK_MODES = {"presencial", "hibrido", "remoto"}
ALLOWED_KEYWORD_FIELDS = {"title", "description"}
ALLOWED_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR"}
ALLOWED_CHANNELS = {"telegram", "email"}


class ConfigError(Exception):
    """Configuração inválida: impede a execução do ciclo."""


def load_config(path: str | Path = "config.json") -> dict[str, Any]:
    config_path = Path(path)
    try:
        raw = config_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"arquivo não encontrado: {config_path}") from None
    except OSError as exc:
        raise ConfigError(f"não foi possível ler {config_path}: {exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"JSON inválido em {config_path} "
            f"(linha {exc.lineno}, coluna {exc.colno}): {exc.msg}"
        ) from exc

    if not isinstance(data, dict):
        raise ConfigError("a raiz do config deve ser um objeto JSON")

    search = _section(data, "search")
    filters = _section(data, "filters")
    runtime = _section(data, "runtime")
    notifications = _section(data, "notifications")

    _string_list(search, "search", "terms")
    _validate_filters(filters)
    _validate_runtime(runtime)
    _validate_notifications(notifications)

    return data


def _fail(path: str, message: str) -> None:
    raise ConfigError(f"{path}: {message}")


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        _fail(name, "seção obrigatória e deve ser um objeto")
    return value


def _string_list(
    parent: dict[str, Any],
    parent_name: str,
    key: str,
    *,
    allow_empty: bool = False,
    allowed: set[str] | None = None,
) -> None:
    path = f"{parent_name}.{key}"
    value = parent.get(key)
    if not isinstance(value, list):
        _fail(path, "deve ser uma lista de textos")
    if not value and not allow_empty:
        _fail(path, "não pode ser vazia")
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            _fail(f"{path}[{index}]", "deve ser texto não vazio")
        if allowed is not None and item not in allowed:
            _fail(
                f"{path}[{index}]",
                f"valor inválido {item!r}; use um de {sorted(allowed)}",
            )


def _boolean(parent: dict[str, Any], parent_name: str, key: str) -> None:
    if not isinstance(parent.get(key), bool):
        _fail(f"{parent_name}.{key}", "deve ser true ou false")


def _integer(parent: dict[str, Any], parent_name: str, key: str, minimum: int) -> None:
    path = f"{parent_name}.{key}"
    value = parent.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(path, "deve ser um número inteiro")
    if value < minimum:
        _fail(path, f"deve ser >= {minimum}")


def _number(parent: dict[str, Any], parent_name: str, key: str, minimum: float) -> None:
    path = f"{parent_name}.{key}"
    value = parent.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(path, "deve ser um número")
    if value < minimum:
        _fail(path, f"deve ser >= {minimum}")


def _validate_filters(config: dict[str, Any]) -> None:
    _string_list(config, "filters", "locations")
    # vazia = sem exigência de palavra-chave (aceita qualquer vaga)
    _string_list(config, "filters", "keywords", allow_empty=True)
    _string_list(config, "filters", "levels")
    _string_list(config, "filters", "work_modes", allowed=ALLOWED_WORK_MODES)
    _string_list(config, "filters", "exclude", allow_empty=True)
    _string_list(
        config, "filters", "keyword_fields", allowed=ALLOWED_KEYWORD_FIELDS
    )
    # opcional: onde procurar os termos de exclusão (padrão: título e descrição)
    if "exclude_fields" in config:
        _string_list(
            config, "filters", "exclude_fields", allowed=ALLOWED_KEYWORD_FIELDS
        )
    _boolean(config, "filters", "allow_unknown_location")
    _boolean(config, "filters", "allow_unknown_level")


def _validate_runtime(config: dict[str, Any]) -> None:
    timezone_path = "runtime.timezone"
    timezone_name = config.get("timezone")
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        _fail(timezone_path, "deve ser um texto, ex.: America/Sao_Paulo")
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError):
        _fail(timezone_path, f"fuso horário desconhecido: {timezone_name!r}")

    log_level = config.get("log_level")
    if not isinstance(log_level, str) or log_level.upper() not in ALLOWED_LOG_LEVELS:
        _fail(
            "runtime.log_level",
            f"use um de {sorted(ALLOWED_LOG_LEVELS)}",
        )
    config["log_level"] = log_level.upper()

    _integer(config, "runtime", "http_timeout_seconds", 1)
    _integer(config, "runtime", "http_retries", 0)
    _integer(config, "runtime", "run_timeout_seconds", 1)


def _validate_notifications(config: dict[str, Any]) -> None:
    channel = config.get("channel")
    if channel not in ALLOWED_CHANNELS:
        _fail("notifications.channel", f"use um de {sorted(ALLOWED_CHANNELS)}")
    _integer(config, "notifications", "max_per_run", 1)
    _number(config, "notifications", "send_interval_seconds", 0)
    _integer(config, "notifications", "max_attempts", 1)
    _integer(config, "notifications", "telegram_timeout_seconds", 1)
    _integer(config, "notifications", "email_timeout_seconds", 1)
