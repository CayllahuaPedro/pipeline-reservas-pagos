import sqlite3
from dataclasses import dataclass

REVISIONES_CON_CONTEXTO = """
SELECT
    r.id,
    r.tipo,
    r.referencia,
    r.motivo,
    COALESCE(p.reserva_id, c.reserva_id, rr.reserva_id) AS reserva_id,
    res.viaje,
    res.estado AS estado_reserva,
    cl.id AS cliente_id,
    cl.nombre,
    cl.email,
    cl.telefono
FROM revision_humana r
LEFT JOIN pagos p ON p.evento_id = r.referencia
LEFT JOIN clasificaciones c ON c.mensaje_id = r.referencia
LEFT JOIN reservas rr ON rr.reserva_id = r.referencia
LEFT JOIN reservas res ON res.reserva_id = COALESCE(p.reserva_id, c.reserva_id, rr.reserva_id)
LEFT JOIN clientes cl ON cl.id = res.cliente_id
"""


@dataclass(frozen=True)
class Revision:
    tipo: str
    referencia: str
    motivo: str
    reserva_id: str | None
    viaje: str | None
    estado_reserva: str | None
    cliente_id: int | None
    nombre: str | None
    email: str | None
    telefono: str | None


@dataclass(frozen=True)
class Ficha:
    referencia: str
    reserva_id: str | None
    reserva: sqlite3.Row | None
    cliente: sqlite3.Row | None
    otras_reservas: list[str]
    pagos: list[sqlite3.Row]
    mensajes: list[sqlite3.Row]
    revisiones: list[Revision]


def _revision(fila: sqlite3.Row) -> Revision:
    return Revision(*(fila[campo] for campo in Revision.__dataclass_fields__))


def revisiones_con_contexto(conn: sqlite3.Connection) -> list[Revision]:
    filas = conn.execute(f"{REVISIONES_CON_CONTEXTO} ORDER BY r.id").fetchall()
    return [_revision(fila) for fila in filas]


def _resolver_reserva(conn: sqlite3.Connection, referencia: str) -> str | None:
    fila = conn.execute(
        """
        SELECT reserva_id FROM reservas WHERE reserva_id = :ref
        UNION ALL SELECT reserva_id FROM pagos WHERE evento_id = :ref
        UNION ALL SELECT reserva_id FROM clasificaciones WHERE mensaje_id = :ref
        """,
        {"ref": referencia},
    ).fetchone()
    return fila["reserva_id"] if fila else None


def armar_ficha(conn: sqlite3.Connection, referencia: str) -> Ficha | None:
    reserva_id = _resolver_reserva(conn, referencia)
    if reserva_id is None:
        return None

    reserva = conn.execute("SELECT * FROM reservas WHERE reserva_id = ?", (reserva_id,)).fetchone()
    cliente = (
        conn.execute("SELECT * FROM clientes WHERE id = ?", (reserva["cliente_id"],)).fetchone() if reserva else None
    )
    otras_reservas = (
        [
            fila["reserva_id"]
            for fila in conn.execute(
                "SELECT reserva_id FROM reservas WHERE cliente_id = ? AND reserva_id != ? ORDER BY reserva_id",
                (cliente["id"], reserva_id),
            )
        ]
        if cliente
        else []
    )
    pagos = conn.execute(
        "SELECT evento_id, monto_usd, estado, fecha, resultado FROM pagos WHERE reserva_id = ? ORDER BY fecha",
        (reserva_id,),
    ).fetchall()
    mensajes = conn.execute(
        "SELECT mensaje_id, categoria, confianza, motivo FROM clasificaciones WHERE reserva_id = ? ORDER BY mensaje_id",
        (reserva_id,),
    ).fetchall()
    revisiones = [
        _revision(fila)
        for fila in conn.execute(
            f"SELECT * FROM ({REVISIONES_CON_CONTEXTO}) WHERE reserva_id = ? ORDER BY id", (reserva_id,)
        )
    ]
    return Ficha(referencia, reserva_id, reserva, cliente, otras_reservas, pagos, mensajes, revisiones)
