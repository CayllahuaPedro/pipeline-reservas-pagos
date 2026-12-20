import csv
import sqlite3
from dataclasses import dataclass

from pipeline.clasificador import Clasificacion, Clasificador, ErrorClasificacion, motivo_revision
from pipeline.revision import marcar_para_revision


@dataclass
class ResumenMensajes:
    clasificados: int = 0
    cacheados: int = 0
    fallidos: int = 0


def procesar_mensajes(conn: sqlite3.Connection, clasificador: Clasificador, ruta_csv: str) -> ResumenMensajes:
    resumen = ResumenMensajes()
    with open(ruta_csv, encoding="utf-8", newline="") as archivo:
        for fila in csv.DictReader(archivo):
            mensaje_id, reserva_id = fila["mensaje_id"], fila["reserva_id"]
            if _ya_clasificado(conn, mensaje_id):
                resumen.cacheados += 1
                continue
            try:
                clasificacion = clasificador.clasificar(fila["mensaje"], contexto_reserva(conn, reserva_id))
            except ErrorClasificacion:
                resumen.fallidos += 1
                continue
            with conn:
                _guardar(conn, mensaje_id, reserva_id, clasificacion, clasificador.modelo)
            resumen.clasificados += 1
    return resumen


def _ya_clasificado(conn: sqlite3.Connection, mensaje_id: str) -> bool:
    return conn.execute("SELECT 1 FROM clasificaciones WHERE mensaje_id = ?", (mensaje_id,)).fetchone() is not None


def contexto_reserva(conn: sqlite3.Connection, reserva_id: str) -> str:
    reserva = conn.execute(
        "SELECT viaje, fecha_viaje, monto_usd, estado FROM reservas WHERE reserva_id = ?", (reserva_id,)
    ).fetchone()
    if reserva is None:
        return f"Reserva {reserva_id}: reserva no encontrada."

    pagos = conn.execute(
        "SELECT evento_id, monto_usd, estado, resultado FROM pagos WHERE reserva_id = ? ORDER BY fecha", (reserva_id,)
    ).fetchall()
    detalle_pagos = ", ".join(
        f"{p['evento_id']} ({p['monto_usd']} USD, {p['estado']}, {p['resultado']})" for p in pagos
    ) or "ninguno"
    return (
        f"Reserva {reserva_id}: {reserva['viaje']}, fecha {reserva['fecha_viaje']}, "
        f"monto {reserva['monto_usd']} USD, estado {reserva['estado']}.\n"
        f"Pagos registrados: {detalle_pagos}."
    )


def _guardar(
    conn: sqlite3.Connection, mensaje_id: str, reserva_id: str, clasificacion: Clasificacion, modelo: str
) -> None:
    conn.execute(
        """
        INSERT INTO clasificaciones
            (mensaje_id, reserva_id, categoria, confianza, temas_multiples, contradice_datos, motivo, modelo)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (mensaje_id) DO NOTHING
        """,
        (
            mensaje_id,
            reserva_id,
            clasificacion.categoria,
            clasificacion.confianza,
            clasificacion.temas_multiples,
            clasificacion.contradice_datos,
            clasificacion.motivo,
            modelo,
        ),
    )
    razones = motivo_revision(clasificacion)
    if razones:
        marcar_para_revision(
            conn, "mensaje_dudoso", mensaje_id, f"{clasificacion.categoria} ({razones}). Modelo: {clasificacion.motivo}"
        )
