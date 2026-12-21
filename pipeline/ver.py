import argparse
import sqlite3
import sys
from pathlib import Path

from rich.console import Console

from pipeline.contexto import armar_ficha, revisiones_con_contexto
from pipeline.main import TABLAS
from pipeline.reporte import imprimir_estado, imprimir_ficha, tabla_sql


def main() -> None:
    parser = argparse.ArgumentParser(description="Muestra el contenido de la base sin correr el pipeline.")
    parser.add_argument("tablas", nargs="*", metavar="tabla", help=f"Una o más de: {', '.join(TABLAS)}")
    parser.add_argument("--db", default="pipeline.db")
    parser.add_argument("--ficha", metavar="REF", help="Reserva, evento o mensaje (ej. R-1014, evt_008, M-06)")
    args = parser.parse_args()
    if desconocidas := set(args.tablas) - set(TABLAS):
        parser.error(f"tabla desconocida: {', '.join(sorted(desconocidas))}. Opciones: {', '.join(TABLAS)}")

    if not Path(args.db).exists():
        sys.exit(f"No existe {args.db}. Corré primero: uv run --env-file .env python -m pipeline.main")

    console = Console()
    with sqlite3.connect(f"file:{args.db}?mode=ro", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        if args.ficha:
            ficha = armar_ficha(conn, args.ficha)
            if ficha is None:
                sys.exit(f"No encontré {args.ficha} entre reservas, pagos ni mensajes.")
            imprimir_ficha(ficha, console)
            return
        if not args.tablas:
            conteos = {tabla: conn.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0] for tabla in TABLAS}
            imprimir_estado(conteos, revisiones_con_contexto(conn), console)
            return
        for tabla in args.tablas:
            cursor = conn.execute(f"SELECT * FROM {tabla}")
            columnas = [descripcion[0] for descripcion in cursor.description]
            console.print(tabla_sql(tabla, columnas, [tuple(fila) for fila in cursor.fetchall()]))


if __name__ == "__main__":
    main()
