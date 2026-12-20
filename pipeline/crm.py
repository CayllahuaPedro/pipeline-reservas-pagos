import sqlite3
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ClienteCRM:
    id: int
    # Email ya guardado que no coincide con el de la fila: el cliente se encontró por teléfono,
    # pero puede ser otra persona que comparte el número.
    email_en_conflicto: str | None = None


class CRM(Protocol):
    def obtener_o_crear_cliente(self, nombre: str, email: str | None, telefono: str) -> ClienteCRM: ...


class SqliteCRM:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def obtener_o_crear_cliente(self, nombre: str, email: str | None, telefono: str) -> ClienteCRM:
        if email:
            fila = self._conn.execute("SELECT id FROM clientes WHERE email = ?", (email,)).fetchone()
            if fila:
                return ClienteCRM(fila["id"])
        if telefono:
            fila = self._conn.execute("SELECT id, email FROM clientes WHERE telefono = ?", (telefono,)).fetchone()
            if fila:
                conflicto = fila["email"] if email and fila["email"] and fila["email"] != email else None
                return ClienteCRM(fila["id"], conflicto)
        cursor = self._conn.execute(
            "INSERT INTO clientes (nombre, email, telefono) VALUES (?, ?, ?) RETURNING id",
            (nombre, email, telefono or None),
        )
        return ClienteCRM(cursor.fetchone()[0])
