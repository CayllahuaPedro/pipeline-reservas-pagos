from pipeline.crm import SqliteCRM
from pipeline.reservas import cargar_reservas
from tests.conftest import revisiones

R1001 = "R-1001,Lucas Fernández,lucas.fernandez@gmail.com,+54 9 11 5555-1201,Final Champions League 2027 - Madrid,2027-05-29,4200,confirmada"
R1005 = "R-1005,lucas fernandez,Lucas.Fernandez@Gmail.com ,+54 9 11 5555-1201,Final NBA 2027 - Partido 1,2027-06-04,3900,pendiente_pago"
R1006 = "R-1006,Valentina Torres,,+54 9 11 5555-1206,Wimbledon 2027 - Londres,2027-07-05,3400,pendiente_pago"
R1007 = "R-1007,Joaquín Pérez,joaquin.perez@gmail.com,+54 9 261 555-1207,Final Champions League 2027 - Madrid,2027-05-29,4200,confirmada"
R1008 = "R-1008,Camila Díaz,camila.diaz@gmail.com,+54 9 11 5555-1208,Super Bowl LXII,2028-02-13,-6100,pendiente_pago"
R1009 = "R-1009,Tomás Álvarez,tomas.alvarez@outlook.com,+54 9 11 5555-1209,Gran Premio de Mónaco F1 2027,23/05/2027,5800,confirmada"
R1014 = "R-1014,Federico Castro,federico.castro@gmail,+54 9 11 5555-1214,Maratón de Nueva York 2027,2027-11-07,2650,pendiente_pago"


def contar(conn, tabla: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0]


def test_mismo_cliente_con_email_distinto_formato_se_deduplica(conn, csv_reservas):
    cargar_reservas(conn, SqliteCRM(conn), csv_reservas(R1001, R1005))

    assert contar(conn, "clientes") == 1
    assert contar(conn, "reservas") == 2
    assert conn.execute("SELECT nombre FROM clientes").fetchone()[0] == "Lucas Fernández"


def test_cliente_sin_email_se_crea_por_telefono_y_va_a_revision(conn, csv_reservas):
    cargar_reservas(conn, SqliteCRM(conn), csv_reservas(R1006))

    cliente = conn.execute("SELECT email, telefono FROM clientes").fetchone()
    assert cliente["email"] is None
    assert cliente["telefono"] == "5491155551206"
    assert ("cliente_sin_email", "R-1006") in revisiones(conn)


def test_email_invalido_va_a_revision(conn, csv_reservas):
    cargar_reservas(conn, SqliteCRM(conn), csv_reservas(R1014))

    assert conn.execute("SELECT email FROM clientes").fetchone()[0] is None
    assert ("cliente_email_invalido", "R-1014") in revisiones(conn)


def test_monto_negativo_se_guarda_null_y_va_a_revision(conn, csv_reservas):
    cargar_reservas(conn, SqliteCRM(conn), csv_reservas(R1008))

    assert conn.execute("SELECT monto_usd FROM reservas").fetchone()[0] is None
    assert ("reserva_monto_invalido", "R-1008") in revisiones(conn)


def test_fecha_formato_argentino_se_normaliza(conn, csv_reservas):
    cargar_reservas(conn, SqliteCRM(conn), csv_reservas(R1009))

    assert conn.execute("SELECT fecha_viaje FROM reservas").fetchone()[0] == "2027-05-23"


def test_fila_identica_repetida_no_duplica_ni_genera_revision(conn, csv_reservas):
    nuevas = cargar_reservas(conn, SqliteCRM(conn), csv_reservas(R1007, R1007))

    assert nuevas == 1
    assert contar(conn, "reservas") == 1
    assert revisiones(conn) == set()


def test_reserva_repetida_con_datos_distintos_va_a_revision(conn, csv_reservas):
    otra_version = R1007.replace(",4200,", ",9999,")
    cargar_reservas(conn, SqliteCRM(conn), csv_reservas(R1007, otra_version))

    assert conn.execute("SELECT monto_usd FROM reservas").fetchone()[0] == 4200
    assert ("reserva_duplicada_distinta", "R-1007") in revisiones(conn)


def test_segunda_carga_no_pisa_estado_actualizado(conn, csv_reservas):
    ruta = csv_reservas(R1005)
    cargar_reservas(conn, SqliteCRM(conn), ruta)
    with conn:
        conn.execute("UPDATE reservas SET estado = 'confirmada' WHERE reserva_id = 'R-1005'")

    nuevas = cargar_reservas(conn, SqliteCRM(conn), ruta)

    assert nuevas == 0
    assert conn.execute("SELECT estado FROM reservas").fetchone()[0] == "confirmada"


def test_mismo_telefono_con_otro_email_se_asocia_pero_va_a_revision(conn, csv_reservas):
    otra_persona = "R-2001,Ana Fernández,ana.fernandez@gmail.com,+54 9 11 5555-1201,Maratón de Berlín 2027,2027-09-26,2400,pendiente_pago"
    cargar_reservas(conn, SqliteCRM(conn), csv_reservas(R1001, otra_persona))

    assert contar(conn, "clientes") == 1
    assert ("cliente_posible_duplicado", "R-2001") in revisiones(conn)


def test_cliente_sin_email_que_luego_aparece_con_email_no_genera_conflicto(conn, csv_reservas):
    con_email = R1006.replace("Valentina Torres,,", "Valentina Torres,valentina.torres@gmail.com,").replace("R-1006", "R-2002")
    cargar_reservas(conn, SqliteCRM(conn), csv_reservas(R1006, con_email))

    assert contar(conn, "clientes") == 1
    assert ("cliente_posible_duplicado", "R-2002") not in revisiones(conn)
