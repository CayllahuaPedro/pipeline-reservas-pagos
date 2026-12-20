import csv
import sqlite3

from pipeline.crm import CRM
from pipeline.normalizacion import (
    email_valido,
    normalizar_email,
    normalizar_fecha,
    normalizar_telefono,
    parsear_monto,
)
from pipeline.revision import marcar_para_revision


def cargar_reservas(conn: sqlite3.Connection, crm: CRM, ruta_csv: str) -> int:
    nuevas = 0
    with open(ruta_csv, encoding="utf-8", newline="") as archivo:
        for fila in csv.DictReader(archivo):
            with conn:
                nuevas += _cargar_fila(conn, crm, fila)
    return nuevas


def _cargar_fila(conn: sqlite3.Connection, crm: CRM, fila: dict[str, str]) -> int:
    reserva_id = fila["reserva_id"].strip()
    email = normalizar_email(fila["email"])
    email_ok = email_valido(email)
    cliente = crm.obtener_o_crear_cliente(
        fila["nombre"].strip(), email if email_ok else None, normalizar_telefono(fila["telefono"])
    )
    cliente_id = cliente.id
    fecha = _fecha_o_none(fila["fecha_viaje"])
    monto = parsear_monto(fila["monto_usd"])
    reserva = (cliente_id, fila["viaje"].strip(), fecha, monto)

    cursor = conn.execute(
        """
        INSERT INTO reservas (reserva_id, cliente_id, viaje, fecha_viaje, monto_usd, estado)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (reserva_id) DO NOTHING
        """,
        (reserva_id, *reserva, fila["estado"].strip()),
    )
    if cursor.rowcount == 0:
        _verificar_duplicado(conn, reserva_id, reserva)
        return 0

    _marcar_problemas(conn, reserva_id, fila, email, email_ok, fecha, monto)
    if cliente.email_en_conflicto:
        marcar_para_revision(
            conn,
            "cliente_posible_duplicado",
            reserva_id,
            f"el teléfono coincide con un cliente de email {cliente.email_en_conflicto!r}, pero esta reserva trae "
            f"{email!r}: se asoció a ese cliente, confirmar si es la misma persona",
        )
    return 1


def _fecha_o_none(raw: str) -> str | None:
    try:
        return normalizar_fecha(raw)
    except ValueError:
        return None


def _verificar_duplicado(conn: sqlite3.Connection, reserva_id: str, reserva: tuple) -> None:
    guardada = conn.execute(
        "SELECT cliente_id, viaje, fecha_viaje, monto_usd FROM reservas WHERE reserva_id = ?",
        (reserva_id,),
    ).fetchone()
    if tuple(guardada) != reserva:
        marcar_para_revision(
            conn,
            "reserva_duplicada_distinta",
            reserva_id,
            f"la reserva aparece repetida con datos distintos: guardada {tuple(guardada)}, nueva {reserva}",
        )


def _marcar_problemas(
    conn: sqlite3.Connection,
    reserva_id: str,
    fila: dict[str, str],
    email: str,
    email_ok: bool,
    fecha: str | None,
    monto: int | None,
) -> None:
    if not email:
        marcar_para_revision(conn, "cliente_sin_email", reserva_id, "cliente sin email: identificado solo por teléfono")
    elif not email_ok:
        marcar_para_revision(conn, "cliente_email_invalido", reserva_id, f"email inválido: {email!r}")
    if fecha is None:
        marcar_para_revision(conn, "reserva_fecha_invalida", reserva_id, f"fecha no reconocida: {fila['fecha_viaje']!r}")
    if monto is None:
        marcar_para_revision(conn, "reserva_monto_invalido", reserva_id, f"monto inválido: {fila['monto_usd']!r}")
