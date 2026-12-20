from pipeline.main import ejecutar
from tests.conftest import FakeClasificador


def test_correr_dos_veces_no_duplica_nada(tmp_path):
    ruta_db = str(tmp_path / "pipeline.db")
    fake = FakeClasificador()

    primera = ejecutar(ruta_db, "data", fake)
    segunda = ejecutar(ruta_db, "data", fake)

    assert primera.conteos == segunda.conteos
    assert primera.conteos == {
        "clientes": 19,
        "reservas": 22,
        "pagos": 10,
        "clasificaciones": 10,
        "revision_humana": 8,
    }
    assert segunda.reservas_nuevas == 0
    assert segunda.pagos.nuevos == 0
    assert segunda.mensajes.clasificados == 0
    assert len(fake.llamadas) == 10
