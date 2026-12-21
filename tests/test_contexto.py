import pytest

from pipeline.contexto import armar_ficha, revisiones_con_contexto
from pipeline.crm import SqliteCRM
from pipeline.pagos import procesar_pagos
from pipeline.reservas import cargar_reservas


@pytest.fixture
def conn_cargada(conn):
    cargar_reservas(conn, SqliteCRM(conn), "data/reservas.csv")
    procesar_pagos(conn, "data/avisos_de_pago.json")
    return conn


def _por_referencia(conn):
    return {revision.referencia: revision for revision in revisiones_con_contexto(conn)}


def test_revision_de_reserva_llega_al_cliente(conn_cargada):
    revision = _por_referencia(conn_cargada)["R-1014"]

    assert revision.reserva_id == "R-1014"
    assert revision.nombre == "Federico Castro"
    assert revision.telefono is not None


def test_revision_de_pago_llega_al_cliente_a_traves_de_la_reserva(conn_cargada):
    revision = _por_referencia(conn_cargada)["evt_008"]

    assert revision.reserva_id == "R-1020"
    assert revision.nombre == "Ignacio Silva"


def test_pago_a_reserva_inexistente_conserva_la_reserva_pero_no_tiene_cliente(conn_cargada):
    revision = _por_referencia(conn_cargada)["evt_006"]

    assert revision.reserva_id == "R-9999"
    assert revision.estado_reserva is None
    assert revision.cliente_id is None


def test_ficha_desde_un_evento_junta_todos_los_pagos_de_la_reserva(conn_cargada):
    ficha = armar_ficha(conn_cargada, "evt_008")

    assert ficha.reserva_id == "R-1020"
    assert ficha.cliente["nombre"] == "Ignacio Silva"
    assert [pago["evento_id"] for pago in ficha.pagos] == ["evt_007", "evt_008"]
    assert [revision.referencia for revision in ficha.revisiones] == ["evt_008"]


def test_ficha_muestra_las_otras_reservas_del_mismo_cliente(conn_cargada):
    ficha = armar_ficha(conn_cargada, "R-1001")

    assert "R-1005" in ficha.otras_reservas


def test_ficha_de_referencia_desconocida_es_none(conn_cargada):
    assert armar_ficha(conn_cargada, "XX") is None
