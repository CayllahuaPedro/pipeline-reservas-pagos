import pytest

from pipeline.db import conectar

CABECERA_RESERVAS = "reserva_id,nombre,email,telefono,viaje,fecha_viaje,monto_usd,estado"


@pytest.fixture
def conn():
    conexion = conectar(":memory:")
    yield conexion
    conexion.close()


@pytest.fixture
def csv_reservas(tmp_path):
    def escribir(*filas: str) -> str:
        ruta = tmp_path / "reservas.csv"
        ruta.write_text("\n".join([CABECERA_RESERVAS, *filas]) + "\n", encoding="utf-8")
        return str(ruta)

    return escribir


def revisiones(conn) -> set[tuple[str, str]]:
    return {(f["tipo"], f["referencia"]) for f in conn.execute("SELECT tipo, referencia FROM revision_humana")}
