"""Perfis de conexão PostgreSQL (ex.: Produção, Homologação, Cliente X).

Os campos `pg_*` de AppSettings continuam existindo e passam a espelhar o
PERFIL ATIVO — então todo código que já usa `DbConfig.from_settings` segue
funcionando. A lista completa fica em `db_profiles_json`.

Senha por perfil no .env: PG_PASSWORD_<NOME> (ex.: PG_PASSWORD_HOMOLOGACAO);
sem ela, vale a PG_PASSWORD geral.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import asdict, dataclass

DEFAULT_PROFILE = "Padrão"


@dataclass
class DbProfile:
    name: str
    host: str = "localhost"
    port: int = 5432
    database: str = ""
    user: str = ""
    statement_timeout_ms: int = 5000
    max_rows: int = 200


def password_env_var(profile_name: str) -> str:
    """'Homologação 2' -> 'PG_PASSWORD_HOMOLOGACAO_2'"""
    ascii_name = unicodedata.normalize("NFKD", profile_name).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^A-Za-z0-9]+", "_", ascii_name).strip("_").upper()
    return f"PG_PASSWORD_{slug}" if slug else "PG_PASSWORD"


def _from_fields(settings, name: str) -> DbProfile:
    return DbProfile(name, settings.pg_host, settings.pg_port, settings.pg_database,
                     settings.pg_user, settings.pg_statement_timeout_ms, settings.pg_max_rows)


def load_profiles(settings) -> list[DbProfile]:
    """Perfis salvos; sem nenhum, um único perfil com a configuração atual."""
    profiles: list[DbProfile] = []
    if settings.db_profiles_json:
        try:
            profiles = [DbProfile(**item) for item in json.loads(settings.db_profiles_json)]
        except (ValueError, TypeError):
            profiles = []  # JSON corrompido: recomeça pelo perfil atual
    if not profiles:
        profiles = [_from_fields(settings, settings.active_db_profile or DEFAULT_PROFILE)]
    return profiles


def find_profile(profiles: list[DbProfile], name: str) -> DbProfile | None:
    key = _normalize(name)
    for profile in profiles:
        if _normalize(profile.name) == key:
            return profile
    return None


def store_profiles(settings, profiles: list[DbProfile], active: str) -> None:
    """Grava a lista e torna `active` o perfil em uso (copiando-o para os campos pg_*)."""
    chosen = find_profile(profiles, active) or profiles[0]
    settings.db_profiles_json = json.dumps([asdict(p) for p in profiles], ensure_ascii=False)
    settings.active_db_profile = chosen.name
    settings.pg_host, settings.pg_port = chosen.host, chosen.port
    settings.pg_database, settings.pg_user = chosen.database, chosen.user
    settings.pg_statement_timeout_ms, settings.pg_max_rows = chosen.statement_timeout_ms, chosen.max_rows


def _normalize(name: str) -> str:
    text = unicodedata.normalize("NFKD", name.strip().lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))
