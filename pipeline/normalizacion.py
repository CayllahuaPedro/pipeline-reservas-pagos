import re
from datetime import datetime

_PATRON_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_FORMATOS_FECHA = ("%Y-%m-%d", "%d/%m/%Y")


def normalizar_email(raw: str) -> str:
    return raw.strip().lower()


def email_valido(email: str) -> bool:
    return bool(_PATRON_EMAIL.match(email))


def normalizar_telefono(raw: str) -> str:
    return re.sub(r"\D", "", raw)


def normalizar_fecha(raw: str) -> str:
    for formato in _FORMATOS_FECHA:
        try:
            return datetime.strptime(raw.strip(), formato).date().isoformat()
        except ValueError:
            continue
    raise ValueError(f"formato de fecha no reconocido: {raw!r}")


def parsear_monto(raw: str) -> int | None:
    try:
        monto = int(raw.strip())
    except ValueError:
        return None
    return monto if monto > 0 else None
