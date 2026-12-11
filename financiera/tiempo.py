"""Fechas: todo se guarda en UTC con formato ISO fijo, que se puede comparar como texto."""
from datetime import datetime, timedelta, timezone

FORMATO = "%Y-%m-%dT%H:%M:%SZ"


def ahora_dt():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime(FORMATO)


def ahora():
    return iso(ahora_dt())


def leer(texto):
    # Camino rápido para el formato propio (AAAA-MM-DDTHH:MM:SSZ): fromisoformat es unas 10 veces más rápido que strptime.
    if len(texto) == 20 and texto[10] == "T" and texto[-1] == "Z" and texto[4] == "-":
        try:
            return datetime.fromisoformat(texto)
        except ValueError:
            pass
    return datetime.strptime(texto, FORMATO).replace(tzinfo=timezone.utc)


def hace(**kwargs):
    return iso(ahora_dt() - timedelta(**kwargs))


def minutos_desde(texto):
    return (ahora_dt() - leer(texto)).total_seconds() / 60
