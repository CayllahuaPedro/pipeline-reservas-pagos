import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from pipeline.clasificador import Clasificador, ClaudeClasificador
from pipeline.crm import SqliteCRM
from pipeline.db import conectar
from pipeline.mensajes import ResumenMensajes, procesar_mensajes
from pipeline.pagos import ResumenPagos, procesar_pagos
from pipeline.reservas import cargar_reservas

TABLAS = ("clientes", "reservas", "pagos", "clasificaciones", "revision_humana")


@dataclass
class ResultadoEjecucion:
    reservas_nuevas: int
    pagos: ResumenPagos
    mensajes: ResumenMensajes
    conteos: dict[str, int]
    revisiones: list[tuple[str, str, str]]


def ejecutar(ruta_db: str, dir_datos: str, clasificador: Clasificador) -> ResultadoEjecucion:
    datos = Path(dir_datos)
    conn = conectar(ruta_db)
    try:
        reservas_nuevas = cargar_reservas(conn, SqliteCRM(conn), str(datos / "reservas.csv"))
        pagos = procesar_pagos(conn, str(datos / "avisos_de_pago.json"))
        mensajes = procesar_mensajes(conn, clasificador, str(datos / "mensajes_clientes.csv"))
        conteos = {tabla: conn.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0] for tabla in TABLAS}
        revisiones = [
            tuple(fila) for fila in conn.execute("SELECT tipo, referencia, motivo FROM revision_humana ORDER BY id")
        ]
        return ResultadoEjecucion(reservas_nuevas, pagos, mensajes, conteos, revisiones)
    finally:
        conn.close()


def _imprimir(resultado: ResultadoEjecucion) -> None:
    print("== Resumen de la corrida ==")
    print(f"Reservas nuevas:     {resultado.reservas_nuevas}")
    print(f"Pagos nuevos:        {resultado.pagos.nuevos} (ya procesados: {resultado.pagos.ya_procesados})")
    print(
        f"Mensajes clasificados: {resultado.mensajes.clasificados} "
        f"(en caché: {resultado.mensajes.cacheados}, fallidos: {resultado.mensajes.fallidos})"
    )
    print("\n== Registros en la base ==")
    for tabla, cantidad in resultado.conteos.items():
        print(f"{tabla:<17}{cantidad}")
    print("\n== Cola de revisión humana ==")
    for tipo, referencia, motivo in resultado.revisiones:
        print(f"[{referencia}] {tipo}: {motivo}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Carga clientes, concilia pagos y clasifica mensajes.")
    parser.add_argument("--db", default="pipeline.db")
    parser.add_argument("--datos", default="data")
    args = parser.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Falta ANTHROPIC_API_KEY. Ejecutá con: uv run --env-file .env python -m pipeline.main")

    _imprimir(ejecutar(args.db, args.datos, ClaudeClasificador()))


if __name__ == "__main__":
    main()
