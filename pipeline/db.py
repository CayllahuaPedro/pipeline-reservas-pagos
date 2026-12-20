import sqlite3

ESQUEMA = """
CREATE TABLE IF NOT EXISTS clientes (
    id       INTEGER PRIMARY KEY,
    nombre   TEXT NOT NULL,
    email    TEXT UNIQUE,
    telefono TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS reservas (
    reserva_id  TEXT PRIMARY KEY,
    cliente_id  INTEGER NOT NULL REFERENCES clientes(id),
    viaje       TEXT NOT NULL,
    fecha_viaje TEXT,
    monto_usd   INTEGER,
    estado      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pagos (
    evento_id  TEXT PRIMARY KEY,
    reserva_id TEXT NOT NULL,
    monto_usd  INTEGER NOT NULL,
    estado     TEXT NOT NULL,
    fecha      TEXT NOT NULL,
    resultado  TEXT
);

CREATE TABLE IF NOT EXISTS clasificaciones (
    mensaje_id       TEXT PRIMARY KEY,
    reserva_id       TEXT,
    categoria        TEXT NOT NULL,
    confianza        REAL NOT NULL,
    temas_multiples  INTEGER NOT NULL,
    contradice_datos INTEGER NOT NULL,
    motivo           TEXT NOT NULL,
    modelo           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS revision_humana (
    id         INTEGER PRIMARY KEY,
    tipo       TEXT NOT NULL,
    referencia TEXT NOT NULL,
    motivo     TEXT NOT NULL,
    creado_en  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (tipo, referencia)
);
"""


def conectar(ruta: str) -> sqlite3.Connection:
    conn = sqlite3.connect(ruta, autocommit=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(ESQUEMA)
    conn.commit()
    return conn
