import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from pipeline.clasificador import Clasificador, ClaudeClasificador
from pipeline.contexto import Revision, revisiones_con_contexto
from pipeline.crm import SqliteCRM
from pipeline.db import conectar
from pipeline.mensajes import ResumenMensajes, procesar_mensajes
from pipeline.pagos import ResumenPagos, procesar_pagos
from pipeline.reporte import imprimir
from pipeline.reservas import cargar_reservas

TABLAS = ("clientes", "reservas", "pagos", "clasificaciones", "revision_humana")


@dataclass
class ResultadoEjecucion:
    reservas_nuevas: int
    pagos: ResumenPagos
    mensajes: ResumenMensajes
    conteos: dict[str, int]
    revisiones: list[Revision]


def ejecutar(ruta_db: str, dir_datos: str, clasificador: Clasificador) -> ResultadoEjecucion:
    datos = Path(dir_datos)
    conn = conectar(ruta_db)
    try:
        reservas_nuevas = cargar_reservas(conn, SqliteCRM(conn), str(datos / "reservas.csv"))
        pagos = procesar_pagos(conn, str(datos / "avisos_de_pago.json"))
        mensajes = procesar_mensajes(conn, clasificador, str(datos / "mensajes_clientes.csv"))
        conteos = {tabla: conn.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0] for tabla in TABLAS}
        revisiones = revisiones_con_contexto(conn)
        return ResultadoEjecucion(reservas_nuevas, pagos, mensajes, conteos, revisiones)
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Carga clientes, concilia pagos y clasifica mensajes.")
    parser.add_argument("--db", default="pipeline.db")
    parser.add_argument("--datos", default="data")
    args = parser.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Falta ANTHROPIC_API_KEY. Ejecutá con: uv run --env-file .env python -m pipeline.main")

    imprimir(ejecutar(args.db, args.datos, ClaudeClasificador()))


if __name__ == "__main__":
    main()
