import pytest

from pipeline.normalizacion import (
    email_valido,
    normalizar_email,
    normalizar_fecha,
    normalizar_telefono,
    parsear_monto,
)


def test_email_normaliza_mayusculas_y_espacios():
    assert normalizar_email("Lucas.Fernandez@Gmail.com ") == "lucas.fernandez@gmail.com"


def test_email_sin_tld_es_invalido():
    assert not email_valido("federico.castro@gmail")


def test_email_vacio_es_invalido():
    assert not email_valido(normalizar_email(""))


def test_email_bien_formado_es_valido():
    assert email_valido("sofia.ruiz@yahoo.com")


def test_telefono_solo_digitos():
    assert normalizar_telefono("+54 9 11 5555-1201") == "5491155551201"


def test_fecha_formato_argentino():
    assert normalizar_fecha("23/05/2027") == "2027-05-23"


def test_fecha_iso_se_mantiene():
    assert normalizar_fecha("2027-05-29") == "2027-05-29"


def test_fecha_irreconocible_falla():
    with pytest.raises(ValueError):
        normalizar_fecha("mayo 2027")


def test_monto_negativo_y_vacio_son_none():
    assert parsear_monto("-6100") is None
    assert parsear_monto("") is None
    assert parsear_monto("4200") == 4200
