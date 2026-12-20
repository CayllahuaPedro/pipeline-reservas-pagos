import pytest

from pipeline.clasificador import Clasificacion, ErrorClasificacion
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


CONSULTA_SEGURA = Clasificacion(
    categoria="consulta", confianza=0.95, temas_multiples=False, contradice_datos=False, motivo="pregunta concreta"
)


class FakeClasificador:
    modelo = "fake"

    def __init__(self, respuestas: dict[str, Clasificacion] | None = None, falla_en: set[str] | None = None) -> None:
        self.respuestas = respuestas or {}
        self.falla_en = falla_en or set()
        self.llamadas: list[tuple[str, str]] = []

    def clasificar(self, mensaje: str, contexto: str) -> Clasificacion:
        self.llamadas.append((mensaje, contexto))
        if mensaje in self.falla_en:
            raise ErrorClasificacion("API caída")
        return self.respuestas.get(mensaje, CONSULTA_SEGURA)
