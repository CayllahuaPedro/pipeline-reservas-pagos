import json

import pytest

import pipeline.pagos
from pipeline.crm import SqliteCRM
from pipeline.pagos import procesar_pagos
from pipeline.reservas import cargar_reservas
from tests.conftest import revisiones


@pytest.fixture
def conn_reservas(conn):
    cargar_reservas(conn, SqliteCRM(conn), "data/reservas.csv")
    return conn


@pytest.fixture
def json_pagos(tmp_path):
    def escribir(*eventos: dict) -> str:
        ruta = tmp_path / "avisos.json"
        ruta.write_text(json.dumps(list(eventos)), encoding="utf-8")
        return str(ruta)

    return escribir


def evento(evento_id: str, reserva_id: str, monto: int, estado: str = "aprobado", fecha: str = "2026-12-10T10:00:00Z") -> dict:
    return {"evento_id": evento_id, "reserva_id": reserva_id, "monto_usd": monto, "estado": estado, "fecha": fecha}


def estado_reserva(conn, reserva_id: str) -> str:
    return conn.execute("SELECT estado FROM reservas WHERE reserva_id = ?", (reserva_id,)).fetchone()[0]


def resultado_pago(conn, evento_id: str) -> str:
    return conn.execute("SELECT resultado FROM pagos WHERE evento_id = ?", (evento_id,)).fetchone()[0]


def motivo(conn, tipo: str, referencia: str) -> str:
    return conn.execute(
        "SELECT motivo FROM revision_humana WHERE tipo = ? AND referencia = ?", (tipo, referencia)
    ).fetchone()[0]


def test_evento_repetido_en_el_archivo_se_registra_una_vez(conn_reservas, json_pagos):
    evt = evento("evt_002", "R-1005", 3900)

    resumen = procesar_pagos(conn_reservas, json_pagos(evt, evt))

    assert (resumen.nuevos, resumen.ya_procesados) == (1, 1)
    assert conn_reservas.execute("SELECT COUNT(*) FROM pagos").fetchone()[0] == 1
    assert estado_reserva(conn_reservas, "R-1005") == "confirmada"


def test_dos_eventos_distintos_mismo_pago_segundo_va_a_revision(conn_reservas, json_pagos):
    procesar_pagos(
        conn_reservas,
        json_pagos(
            evento("evt_008", "R-1020", 3400, fecha="2026-12-11T12:31:10Z"),
            evento("evt_007", "R-1020", 3400, fecha="2026-12-11T12:30:00Z"),
        ),
    )

    assert resultado_pago(conn_reservas, "evt_007") == "aplicado"
    assert resultado_pago(conn_reservas, "evt_008") == "en_revision"
    assert "evt_007" in motivo(conn_reservas, "pago_posible_doble_cobro", "evt_008")


def test_pago_parcial(conn_reservas, json_pagos):
    procesar_pagos(conn_reservas, json_pagos(evento("evt_005", "R-1018", 1200)))

    assert estado_reserva(conn_reservas, "R-1018") == "pago_parcial"
    assert "1200 de 2400" in motivo(conn_reservas, "pago_parcial", "evt_005")


def test_pago_parcial_completado_confirma(conn_reservas, json_pagos):
    procesar_pagos(
        conn_reservas,
        json_pagos(
            evento("evt_a", "R-1018", 1200, fecha="2026-12-11T10:00:00Z"),
            evento("evt_b", "R-1018", 1200, fecha="2026-12-12T10:00:00Z"),
        ),
    )

    assert estado_reserva(conn_reservas, "R-1018") == "confirmada"


def test_reserva_inexistente(conn_reservas, json_pagos):
    procesar_pagos(conn_reservas, json_pagos(evento("evt_006", "R-9999", 2500)))

    assert resultado_pago(conn_reservas, "evt_006") == "en_revision"
    assert ("pago_reserva_inexistente", "evt_006") in revisiones(conn_reservas)


def test_pago_sobre_reserva_cancelada(conn_reservas, json_pagos):
    procesar_pagos(conn_reservas, json_pagos(evento("evt_009", "R-1010", 3100)))

    assert estado_reserva(conn_reservas, "R-1010") == "cancelada"
    assert ("pago_reserva_cancelada", "evt_009") in revisiones(conn_reservas)


def test_rechazado_y_pendiente_no_confirman(conn_reservas, json_pagos):
    procesar_pagos(
        conn_reservas,
        json_pagos(evento("evt_003", "R-1006", 3400, "rechazado"), evento("evt_010", "R-1021", 2400, "pendiente")),
    )

    assert estado_reserva(conn_reservas, "R-1006") == "pendiente_pago"
    assert estado_reserva(conn_reservas, "R-1021") == "pendiente_pago"
    assert resultado_pago(conn_reservas, "evt_003") == "rechazado"
    assert resultado_pago(conn_reservas, "evt_010") == "pendiente"


def test_pago_sobre_reserva_ya_confirmada_sin_pagos_va_a_revision(conn_reservas, json_pagos):
    procesar_pagos(conn_reservas, json_pagos(evento("evt_z", "R-1017", 4200)))

    assert resultado_pago(conn_reservas, "evt_z") == "en_revision"
    assert "ya figuraba confirmada" in motivo(conn_reservas, "pago_reserva_ya_confirmada", "evt_z")


def test_monto_reserva_null_no_se_aplica(conn_reservas, json_pagos):
    procesar_pagos(conn_reservas, json_pagos(evento("evt_x", "R-1016", 5800)))

    assert estado_reserva(conn_reservas, "R-1016") == "pendiente_pago"
    assert ("pago_monto_reserva_invalido", "evt_x") in revisiones(conn_reservas)


def test_sobrepago_va_a_revision(conn_reservas, json_pagos):
    procesar_pagos(conn_reservas, json_pagos(evento("evt_y", "R-1018", 3000)))

    assert estado_reserva(conn_reservas, "R-1018") == "pendiente_pago"
    assert ("pago_excedente", "evt_y") in revisiones(conn_reservas)


def test_error_a_mitad_hace_rollback(conn_reservas, json_pagos, monkeypatch):
    ruta = json_pagos(evento("evt_001", "R-1003", 5800))

    def explotar(*_):
        raise RuntimeError("corte simulado")

    monkeypatch.setattr(pipeline.pagos, "_aplicar_reglas", explotar)
    with pytest.raises(RuntimeError):
        procesar_pagos(conn_reservas, ruta)
    assert conn_reservas.execute("SELECT COUNT(*) FROM pagos").fetchone()[0] == 0

    monkeypatch.undo()
    resumen = procesar_pagos(conn_reservas, ruta)
    assert resumen.nuevos == 1
    assert estado_reserva(conn_reservas, "R-1003") == "confirmada"


def test_segunda_corrida_no_registra_nada(conn_reservas):
    primera = procesar_pagos(conn_reservas, "data/avisos_de_pago.json")
    segunda = procesar_pagos(conn_reservas, "data/avisos_de_pago.json")

    assert (primera.nuevos, primera.ya_procesados) == (10, 1)
    assert (segunda.nuevos, segunda.ya_procesados) == (0, 11)
