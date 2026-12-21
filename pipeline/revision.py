import sqlite3


def marcar_para_revision(
    conn: sqlite3.Connection, tipo: str, referencia: str, motivo: str
) -> None:
    conn.execute(
        """
        INSERT INTO revision_humana (tipo, referencia, motivo) VALUES (?, ?, ?)
        ON CONFLICT (tipo, referencia) DO NOTHING
        """,
        (tipo, referencia, motivo),
    )
