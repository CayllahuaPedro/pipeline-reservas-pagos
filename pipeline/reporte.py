from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from pipeline.contexto import Ficha, Revision

if TYPE_CHECKING:
    from pipeline.main import ResultadoEjecucion

ESTILO_POR_TIPO = {
    "pago_posible_doble_cobro": "bold red",
    "pago_reserva_cancelada": "bold red",
    "pago_reserva_inexistente": "red",
    "pago_parcial": "yellow",
    "reserva_monto_invalido": "yellow",
    "mensaje_dudoso": "magenta",
    "cliente_email_invalido": "blue",
    "cliente_sin_email": "blue",
}


def _resumen(resultado: ResultadoEjecucion) -> Panel:
    tabla = Table.grid(padding=(0, 2))
    tabla.add_column(style="bold")
    tabla.add_column(justify="right", style="cyan")
    tabla.add_column(style="dim")
    tabla.add_row("Reservas nuevas", str(resultado.reservas_nuevas), "")
    tabla.add_row(
        "Pagos nuevos", str(resultado.pagos.nuevos), f"ya procesados: {resultado.pagos.ya_procesados}"
    )
    fallidos = resultado.mensajes.fallidos
    tabla.add_row(
        "Mensajes clasificados",
        str(resultado.mensajes.clasificados),
        f"en caché: {resultado.mensajes.cacheados} · fallidos: "
        + (f"[bold red]{fallidos}[/]" if fallidos else "0"),
    )
    return Panel(tabla, title="Resumen de la corrida", border_style="green", expand=False)


def _registros(conteos: dict[str, int]) -> Table:
    tabla = Table(title="Registros en la base", box=box.SIMPLE_HEAD, title_justify="left")
    tabla.add_column("Tabla")
    tabla.add_column("Filas", justify="right", style="cyan")
    for nombre, cantidad in conteos.items():
        tabla.add_row(nombre, str(cantidad))
    return tabla


def _vacio() -> Text:
    return Text("—", style="dim")


def _celda_reserva(revision: Revision) -> Text:
    if revision.reserva_id is None:
        return _vacio()
    texto = Text(revision.reserva_id, style="cyan")
    if revision.estado_reserva is None:
        texto.append("\nno existe", style="bold red")
    else:
        texto.append(f"\n{revision.estado_reserva}", style="dim")
    return texto


def _celda_cliente(revision: Revision) -> Text:
    if revision.nombre is None:
        return _vacio()
    texto = Text(revision.nombre, style="bold")
    texto.append(f"\n{revision.email or 'sin email'}", style="dim" if revision.email else "red")
    texto.append(f"\n{revision.telefono or 'sin teléfono'}", style="dim" if revision.telefono else "red")
    return texto


def _revisiones(revisiones: list[Revision], titulo: str = "Cola de revisión humana") -> Table:
    tabla = Table(title=f"{titulo} ({len(revisiones)})", box=box.ROUNDED, show_lines=True, title_justify="left")
    tabla.add_column("Ref", style="cyan", no_wrap=True)
    tabla.add_column("Tipo", no_wrap=True)
    tabla.add_column("Reserva", no_wrap=True)
    tabla.add_column("Cliente", no_wrap=True)
    tabla.add_column("Motivo", overflow="fold", ratio=1)
    for revision in revisiones:
        tabla.add_row(
            Text(revision.referencia),
            Text(revision.tipo, style=ESTILO_POR_TIPO.get(revision.tipo, "white")),
            _celda_reserva(revision),
            _celda_cliente(revision),
            Text(revision.motivo),
        )
    return tabla


def _ficha_campos(titulo: str, fila: sqlite3.Row, estilo: str) -> Panel:
    grilla = Table.grid(padding=(0, 2))
    grilla.add_column(style="bold")
    grilla.add_column()
    for campo in fila.keys():
        grilla.add_row(campo, _vacio() if fila[campo] is None else Text(str(fila[campo])))
    return Panel(grilla, title=titulo, border_style=estilo, expand=False)


def imprimir_ficha(ficha: Ficha, console: Console) -> None:
    console.print(Text(f"Ficha de {ficha.referencia}", style="bold underline"))
    if ficha.cliente is None:
        console.print(Panel(Text("sin cliente asociado", style="red"), title="Cliente", border_style="red", expand=False))
    else:
        panel_cliente = _ficha_campos("Cliente", ficha.cliente, "blue")
        console.print(panel_cliente)
        if ficha.otras_reservas:
            console.print(Text(f"Otras reservas del cliente: {', '.join(ficha.otras_reservas)}", style="dim"))
    if ficha.reserva is None:
        mensaje = Text(f"{ficha.reserva_id} no existe en reservas", style="bold red")
        console.print(Panel(mensaje, title="Reserva", border_style="red", expand=False))
    else:
        console.print(_ficha_campos(f"Reserva {ficha.reserva_id}", ficha.reserva, "cyan"))
    if ficha.pagos:
        console.print(tabla_sql("Pagos", list(ficha.pagos[0].keys()), [tuple(fila) for fila in ficha.pagos]))
    if ficha.mensajes:
        console.print(tabla_sql("Mensajes", list(ficha.mensajes[0].keys()), [tuple(fila) for fila in ficha.mensajes]))
    if ficha.revisiones:
        console.print(_revisiones(ficha.revisiones, titulo="Revisiones pendientes"))


def tabla_sql(nombre: str, columnas: list[str], filas: list[tuple]) -> Table:
    tabla = Table(title=f"{nombre} ({len(filas)})", box=box.ROUNDED, title_justify="left", header_style="bold")
    for columna in columnas:
        tabla.add_column(columna, overflow="fold")
    for fila in filas:
        tabla.add_row(*(_vacio() if valor is None else Text(str(valor)) for valor in fila))
    return tabla


def imprimir_estado(conteos: dict[str, int], revisiones: list[Revision], console: Console) -> None:
    console.print(_registros(conteos))
    if revisiones:
        console.print(_revisiones(revisiones))
    else:
        console.print("[green]Sin pendientes de revisión humana.[/]")


def imprimir(resultado: ResultadoEjecucion, console: Console | None = None) -> None:
    console = console or Console()
    console.print(_resumen(resultado))
    imprimir_estado(resultado.conteos, resultado.revisiones, console)
