import pytest

from pipeline.clasificador import Clasificacion, motivo_revision
from pipeline.crm import SqliteCRM
from pipeline.mensajes import procesar_mensajes
from pipeline.pagos import procesar_pagos
from pipeline.reservas import cargar_reservas
from tests.conftest import FakeClasificador, revisiones

MENSAJES = "data/mensajes_clientes.csv"
M04 = "Me llegaron dos cobros iguales en el resumen de la tarjeta por la final de la NBA. ¿Me pueden revisar?"


def clasificacion(**cambios) -> Clasificacion:
    base = dict(categoria="consulta", confianza=0.95, temas_multiples=False, contradice_datos=False, motivo="ok")
    return Clasificacion(**{**base, **cambios})


@pytest.fixture
def conn_completa(conn):
    cargar_reservas(conn, SqliteCRM(conn), "data/reservas.csv")
    procesar_pagos(conn, "data/avisos_de_pago.json")
    return conn


def test_clasificacion_segura_no_va_a_revision():
    assert motivo_revision(clasificacion()) is None


def test_motivo_revision_baja_confianza():
    assert "confianza 0.50" in motivo_revision(clasificacion(confianza=0.5))


def test_motivo_revision_otro():
    assert "ninguna categoría" in motivo_revision(clasificacion(categoria="otro"))


def test_motivo_revision_cancelacion_pide_gestion_manual():
    motivo = motivo_revision(clasificacion(categoria="cancelacion"))
    assert "cancelación" in motivo and "ninguna categoría" not in motivo


def test_motivo_revision_otro_con_varios_temas_solo_reporta_la_mezcla():
    motivo = motivo_revision(clasificacion(categoria="otro", temas_multiples=True))
    assert "varios temas" in motivo and "ninguna categoría" not in motivo


def test_motivo_revision_multiples_temas():
    assert "varios temas" in motivo_revision(clasificacion(temas_multiples=True))


def test_motivo_revision_contradice_datos():
    assert "contradice" in motivo_revision(clasificacion(contradice_datos=True))


def test_mensaje_dudoso_va_a_revision_con_motivo_del_modelo(conn_completa):
    fake = FakeClasificador({M04: clasificacion(categoria="problema_pago", contradice_datos=True, motivo="solo hay un pago")})

    procesar_mensajes(conn_completa, fake, MENSAJES)

    motivo = conn_completa.execute(
        "SELECT motivo FROM revision_humana WHERE tipo = 'mensaje_dudoso' AND referencia = 'M-04'"
    ).fetchone()[0]
    assert "contradice" in motivo and "solo hay un pago" in motivo


def test_contexto_incluye_pagos_de_la_reserva(conn_completa):
    fake = FakeClasificador()

    procesar_mensajes(conn_completa, fake, MENSAJES)

    contexto_m04 = next(ctx for msg, ctx in fake.llamadas if msg == M04)
    assert "R-1005" in contexto_m04 and "evt_002" in contexto_m04


def test_segunda_corrida_no_llama_al_modelo(conn_completa):
    fake = FakeClasificador()

    primera = procesar_mensajes(conn_completa, fake, MENSAJES)
    segunda = procesar_mensajes(conn_completa, fake, MENSAJES)

    assert primera.clasificados == 10
    assert (segunda.clasificados, segunda.cacheados) == (0, 10)
    assert len(fake.llamadas) == 10


def test_falla_de_api_deja_mensaje_pendiente(conn_completa):
    primera = procesar_mensajes(conn_completa, FakeClasificador(falla_en={M04}), MENSAJES)

    assert (primera.clasificados, primera.fallidos) == (9, 1)
    assert conn_completa.execute("SELECT COUNT(*) FROM clasificaciones WHERE mensaje_id = 'M-04'").fetchone()[0] == 0

    segunda = procesar_mensajes(conn_completa, FakeClasificador(), MENSAJES)
    assert (segunda.clasificados, segunda.cacheados) == (1, 9)


def test_contexto_reserva_inexistente(conn, tmp_path):
    ruta = tmp_path / "mensajes.csv"
    ruta.write_text('mensaje_id,reserva_id,mensaje\nM-99,R-9999,"Hola"\n', encoding="utf-8")
    fake = FakeClasificador()

    procesar_mensajes(conn, fake, str(ruta))

    assert "reserva no encontrada" in fake.llamadas[0][1]
    assert revisiones(conn) == set()
