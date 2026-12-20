import json
import sqlite3
from dataclasses import dataclass

from pipeline.revision import marcar_para_revision


@dataclass
class ResumenPagos:
    nuevos: int = 0
    ya_procesados: int = 0


def procesar_pagos(conn: sqlite3.Connection, ruta_json: str) -> ResumenPagos:
    with open(ruta_json, encoding="utf-8") as archivo:
        eventos = sorted(json.load(archivo), key=lambda e: (e["fecha"], e["evento_id"]))

    resumen = ResumenPagos()
    for evento in eventos:
        with conn:
            if not _registrar(conn, evento):
                resumen.ya_procesados += 1
                continue
            resultado = _aplicar_reglas(conn, evento)
            conn.execute("UPDATE pagos SET resultado = ? WHERE evento_id = ?", (resultado, evento["evento_id"]))
            resumen.nuevos += 1
    return resumen


def _registrar(conn: sqlite3.Connection, evento: dict) -> bool:
    cursor = conn.execute(
        """
        INSERT INTO pagos (evento_id, reserva_id, monto_usd, estado, fecha)
        VALUES (:evento_id, :reserva_id, :monto_usd, :estado, :fecha)
        ON CONFLICT (evento_id) DO NOTHING
        """,
        evento,
    )
    return cursor.rowcount == 1


def _aplicar_reglas(conn: sqlite3.Connection, evento: dict) -> str:
    evento_id, reserva_id, monto = evento["evento_id"], evento["reserva_id"], evento["monto_usd"]

    def revisar(tipo: str, motivo: str) -> str:
        marcar_para_revision(conn, tipo, evento_id, motivo)
        return "en_revision"

    reserva = conn.execute("SELECT monto_usd, estado FROM reservas WHERE reserva_id = ?", (reserva_id,)).fetchone()
    if reserva is None:
        return revisar("pago_reserva_inexistente", f"pago de {monto} USD para la reserva {reserva_id}, que no existe")

    if evento["estado"] in ("rechazado", "pendiente"):
        return evento["estado"]
    if evento["estado"] != "aprobado":
        return revisar("pago_estado_desconocido", f"estado de pago desconocido: {evento['estado']!r}")

    if reserva["estado"] == "cancelada":
        return revisar("pago_reserva_cancelada", f"pago aprobado de {monto} USD sobre una reserva cancelada: evaluar reembolso")

    total = reserva["monto_usd"]
    if total is None:
        return revisar("pago_monto_reserva_invalido", f"no se puede conciliar {monto} USD: la reserva no tiene un monto válido")

    previos = conn.execute(
        "SELECT evento_id, monto_usd FROM pagos WHERE reserva_id = ? AND resultado IN ('aplicado', 'parcial')",
        (reserva_id,),
    ).fetchall()
    if reserva["estado"] == "confirmada" and not previos:
        return revisar(
            "pago_reserva_ya_confirmada",
            f"pago aprobado de {monto} USD sobre una reserva que ya figuraba confirmada sin pagos registrados: "
            "posible doble cobro o pago por otra vía",
        )

    pagado_previo = sum(p["monto_usd"] for p in previos)
    if pagado_previo >= total:
        ids = ", ".join(p["evento_id"] for p in previos)
        return revisar("pago_posible_doble_cobro", f"posible doble cobro de {monto} USD: la reserva ya estaba pagada por {ids}")

    pagado = pagado_previo + monto
    if pagado > total:
        return revisar("pago_excedente", f"el pago excede el total: {pagado} de {total} USD")

    if pagado < total:
        _actualizar_estado(conn, reserva_id, "pago_parcial")
        marcar_para_revision(conn, "pago_parcial", evento_id, f"pago parcial: {pagado} de {total} USD")
        return "parcial"

    _actualizar_estado(conn, reserva_id, "confirmada")
    return "aplicado"


def _actualizar_estado(conn: sqlite3.Connection, reserva_id: str, estado: str) -> None:
    conn.execute("UPDATE reservas SET estado = ? WHERE reserva_id = ?", (estado, reserva_id))
