import sqlite3
from typing import Protocol


class CRM(Protocol):
    def obtener_o_crear_cliente(self, nombre: str, email: str | None, telefono: str) -> int: ...


class SqliteCRM:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def obtener_o_crear_cliente(self, nombre: str, email: str | None, telefono: str) -> int:
        existente = self._buscar(email, telefono)
        if existente is not None:
            return existente
        cursor = self._conn.execute(
            "INSERT INTO clientes (nombre, email, telefono) VALUES (?, ?, ?) RETURNING id",
            (nombre, email, telefono or None),
        )
        return cursor.fetchone()[0]

    def _buscar(self, email: str | None, telefono: str) -> int | None:
        if email:
            fila = self._conn.execute("SELECT id FROM clientes WHERE email = ?", (email,)).fetchone()
            if fila:
                return fila[0]
        if telefono:
            fila = self._conn.execute("SELECT id FROM clientes WHERE telefono = ?", (telefono,)).fetchone()
            if fila:
                return fila[0]
        return None
