import argparse
import csv
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.clasificador import Clasificador, ClaudeClasificador, motivo_revision
from pipeline.crm import SqliteCRM
from pipeline.db import conectar
from pipeline.mensajes import contexto_reserva
from pipeline.pagos import procesar_pagos
from pipeline.reservas import cargar_reservas


@dataclass
class Falla:
    mensaje_id: str
    esperado: str
    obtenido: str


@dataclass
class ResultadoEval:
    total: int = 0
    categoria_ok: int = 0
    revision_ok: int = 0
    fallas: list[Falla] = field(default_factory=list)


def evaluar(clasificador: Clasificador, ruta_esperados: str, dir_datos: str) -> ResultadoEval:
    datos = Path(dir_datos)
    conn = conectar(":memory:")
    cargar_reservas(conn, SqliteCRM(conn), str(datos / "reservas.csv"))
    procesar_pagos(conn, str(datos / "avisos_de_pago.json"))

    with open(datos / "mensajes_clientes.csv", encoding="utf-8", newline="") as archivo:
        mensajes = {f["mensaje_id"]: f for f in csv.DictReader(archivo)}
    with open(ruta_esperados, encoding="utf-8", newline="") as archivo:
        esperados = list(csv.DictReader(archivo))

    resultado = ResultadoEval()
    for esperado in esperados:
        mensaje = mensajes[esperado["mensaje_id"]]
        obtenida = clasificador.clasificar(mensaje["mensaje"], contexto_reserva(conn, mensaje["reserva_id"]))
        revision_obtenida = "si" if motivo_revision(obtenida) else "no"

        resultado.total += 1
        categoria_ok = obtenida.categoria == esperado["categoria"]
        revision_ok = revision_obtenida == esperado["revision"]
        resultado.categoria_ok += categoria_ok
        resultado.revision_ok += revision_ok
        if not (categoria_ok and revision_ok):
            resultado.fallas.append(
                Falla(
                    esperado["mensaje_id"],
                    f"{esperado['categoria']} / revisión {esperado['revision']}",
                    f"{obtenida.categoria} / revisión {revision_obtenida} — {obtenida.motivo}",
                )
            )
    conn.close()
    return resultado


def main() -> None:
    parser = argparse.ArgumentParser(description="Evalúa el clasificador contra respuestas esperadas.")
    parser.add_argument("--modelo", default=None)
    parser.add_argument("--esperados", default="evals/mensajes_esperados.csv")
    parser.add_argument("--datos", default="data")
    args = parser.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Falta ANTHROPIC_API_KEY. Ejecutá con: uv run --env-file .env python -m pipeline.evaluar")

    clasificador = ClaudeClasificador(args.modelo)
    resultado = evaluar(clasificador, args.esperados, args.datos)
    print(f"Modelo: {clasificador.modelo}")
    print(f"Categoría correcta:       {resultado.categoria_ok}/{resultado.total}")
    print(f"Ruteo a revisión correcto: {resultado.revision_ok}/{resultado.total}")
    for falla in resultado.fallas:
        print(f"\n✗ {falla.mensaje_id}\n  esperado: {falla.esperado}\n  obtenido: {falla.obtenido}")


if __name__ == "__main__":
    main()
