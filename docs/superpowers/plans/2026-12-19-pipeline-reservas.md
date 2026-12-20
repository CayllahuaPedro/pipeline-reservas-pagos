# Pipeline de reservas — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Programa CLI que carga clientes en un CRM simulado, concilia avisos de pago y clasifica mensajes con IA. Es idempotente: correrlo N veces deja el mismo estado.

**Architecture:** SQLite con claves únicas como garantía de idempotencia (`ON CONFLICT DO NOTHING` y una transacción por unidad de trabajo). Hay dos puertos, `CRM` y `Clasificador`, cada uno con un adaptador real (`SqliteCRM`, `ClaudeClasificador`); los tests usan un clasificador falso. Todo lo dudoso termina en `revision_humana` con su motivo.

**Tech Stack:** Python 3.14, `sqlite3` (stdlib), `anthropic`, `pytest`, `uv`.

**Spec:** `docs/superpowers/specs/2026-12-19-pipeline-reservas-design.md`

## Global Constraints

- Artefactos en español (identificadores de dominio, mensajes de revisión, README).
- Sin comentarios redundantes: el código tiene que explicarse solo.
- Dependencias: `anthropic` y `pytest`. Nada más.
- Modelo por defecto: `claude-haiku-5-5`, sobrescribible con la variable de entorno `PIPELINE_MODEL`.
- Umbral de confianza: `0.7`.
- Los montos se manejan como `int` (USD enteros en los datos).
- Los tests nunca llaman a la API real.

## Review Focus

1. `reserva_id` repetido en el CSV **con datos distintos**: se conserva el primero y va a revisión ("reserva duplicada con datos distintos"). Test en la Task 2.
2. Pago aprobado sobre una reserva con monto `NULL`: no se aplica y va a revisión. Test en la Task 3.
3. Excepción a mitad del procesamiento de un pago: rollback, el evento no queda registrado y la próxima corrida lo retoma. Test en la Task 3.
4. Falla de la API en un mensaje: los demás se guardan y ese queda pendiente para la próxima corrida. Test en la Task 4.
5. Mensaje cuyo `reserva_id` no existe: se clasifica igual, con el contexto "reserva no encontrada". Test en la Task 4.

---

### Task 1: Scaffolding + normalización

**Files:**
- Create: `pyproject.toml`, `pipeline/__init__.py`, `pipeline/normalizacion.py`, `tests/test_normalizacion.py`
- Move: `reservas.csv`, `avisos_de_pago.json`, `mensajes_clientes.csv` → `data/`

**Interfaces:**
- Produces:
  - `normalizar_email(raw: str) -> str` (`strip().lower()`; `""` si viene vacío)
  - `email_valido(email: str) -> bool` (regex `^[^@\s]+@[^@\s]+\.[^@\s]+$`)
  - `normalizar_telefono(raw: str) -> str` (solo dígitos)
  - `normalizar_fecha(raw: str) -> str` (acepta ISO y `dd/mm/aaaa`; devuelve `aaaa-mm-dd`; si no reconoce el formato, `ValueError`)
  - `parsear_monto(raw: str) -> int | None` (`None` si viene vacío o es ≤ 0)

- [x] **Step 1:** `uv init --no-workspace`, `uv add anthropic`, `uv add --dev pytest`, y mover los datos a `data/`.
- [x] **Step 2: Tests**
```python
def test_email_normaliza_mayusculas_y_espacios():
    assert normalizar_email("Lucas.Fernandez@Gmail.com ") == "lucas.fernandez@gmail.com"
def test_email_sin_tld_es_invalido():
    assert not email_valido("federico.castro@gmail")
def test_email_vacio_es_invalido():
    assert not email_valido(normalizar_email(""))
def test_telefono_solo_digitos():
    assert normalizar_telefono("+54 9 11 5555-1201") == "5491155551201"
def test_fecha_formato_argentino():
    assert normalizar_fecha("23/05/2027") == "2027-05-23"
def test_fecha_iso_se_mantiene():
    assert normalizar_fecha("2027-05-29") == "2027-05-29"
def test_monto_negativo_y_vacio_son_none():
    assert parsear_monto("-6100") is None and parsear_monto("") is None and parsear_monto("4200") == 4200
```
- [x] **Step 3:** `uv run pytest tests/test_normalizacion.py -v` → FAIL (ImportError).
- [x] **Step 4:** Implementar `pipeline/normalizacion.py`.
- [x] **Step 5:** `uv run pytest tests/test_normalizacion.py -v` → PASS.

### Task 2: Base de datos, CRM y carga de reservas

**Files:**
- Create: `pipeline/db.py`, `pipeline/revision.py`, `pipeline/crm.py`, `pipeline/reservas.py`, `tests/conftest.py`, `tests/test_reservas.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `conectar(ruta: str) -> sqlite3.Connection`: `row_factory = sqlite3.Row`, `PRAGMA foreign_keys = ON`, crea el esquema del spec con `CREATE TABLE IF NOT EXISTS`.
  - `marcar_para_revision(conn, tipo: str, referencia: str, motivo: str) -> None`: `INSERT ... ON CONFLICT(tipo, referencia) DO NOTHING`.
  - `class CRM(Protocol): def obtener_o_crear_cliente(self, nombre: str, email: str, telefono: str) -> int`
  - `class SqliteCRM(CRM)`: `__init__(self, conn)`. Busca por email (si es válido) y después por teléfono; si no encuentra, inserta. Guarda `email = NULL` cuando es inválido.
  - `cargar_reservas(conn, crm: CRM, ruta_csv: str) -> int`: devuelve la cantidad de reservas nuevas. Usa una transacción por fila.
- Tipos de revisión: `cliente_sin_email`, `cliente_email_invalido`, `reserva_monto_invalido`, `reserva_fecha_invalida`, `reserva_duplicada_distinta`. Referencia: `reserva_id`.
- Fixture `conn` en `tests/conftest.py`: `conectar(":memory:")`. Fixture `csv_reservas(tmp_path)`: escribe un CSV con las filas que le pasan.

- [x] **Step 1: Tests** (`tests/test_reservas.py`, con filas armadas a mano a partir de los datos reales)
```python
def test_mismo_cliente_con_email_distinto_formato_se_deduplica(...)  # R-1001 + R-1005 → 1 cliente, 2 reservas
def test_cliente_sin_email_se_crea_por_telefono_y_va_a_revision(...) # R-1006 → revision tipo cliente_sin_email
def test_email_invalido_va_a_revision(...)                           # R-1014 → cliente_email_invalido, email NULL
def test_monto_negativo_se_guarda_null_y_va_a_revision(...)          # R-1008 → monto_usd IS NULL
def test_fila_identica_repetida_no_duplica_ni_genera_revision(...)   # R-1007 x2 → 1 reserva, 0 revisiones
def test_reserva_repetida_con_datos_distintos_va_a_revision(...)     # mismo id, otro monto → reserva_duplicada_distinta
def test_segunda_carga_no_pisa_estado_actualizado(...)               # carga, UPDATE estado='confirmada', recarga → sigue 'confirmada'
```
- [x] **Step 2:** `uv run pytest tests/test_reservas.py -v` → FAIL.
- [x] **Step 3:** Implementar `db.py`, `revision.py`, `crm.py` y `reservas.py`. Para detectar un duplicado con datos distintos: si el `INSERT ... ON CONFLICT DO NOTHING` no insertó, comparar la fila guardada contra la nueva (viaje, fecha, monto, cliente).
- [x] **Step 4:** `uv run pytest -v` → PASS.

### Task 3: Conciliación de pagos

**Files:**
- Create: `pipeline/pagos.py`, `tests/test_pagos.py`

**Interfaces:**
- Consumes: `conectar`, `marcar_para_revision`, `cargar_reservas`.
- Produces: `procesar_pagos(conn, ruta_json: str) -> ResumenPagos`, con `@dataclass ResumenPagos(nuevos: int, ya_procesados: int)`.
- Valores de `pagos.resultado`: `aplicado`, `parcial`, `rechazado`, `pendiente`, `en_revision`.
- Tipos de revisión (referencia = `evento_id`): `pago_reserva_inexistente`, `pago_reserva_cancelada`, `pago_monto_reserva_invalido`, `pago_posible_doble_cobro`, `pago_parcial`, `pago_excedente`.
- Algoritmo por evento (ordenados por `(fecha, evento_id)`, cada uno dentro de `with conn:`):
  1. `INSERT INTO pagos ... ON CONFLICT(evento_id) DO NOTHING`. Si `rowcount == 0`, cuenta como `ya_procesados` y sigue con el próximo.
  2. Aplicar las reglas del spec. `pagado_previo = SUM(monto_usd)` de los pagos de esa reserva con resultado `aplicado` o `parcial`.
     Si `pagado_previo >= monto` → `pago_posible_doble_cobro`, con un motivo que nombre el o los `evento_id` previos.
  3. `UPDATE pagos SET resultado = ?`.

- [x] **Step 1: Tests**
```python
def test_evento_repetido_en_el_archivo_se_registra_una_vez(...)      # evt_002 x2 → 1 fila, ya_procesados == 1, R-1005 confirmada
def test_dos_eventos_distintos_mismo_pago_segundo_va_a_revision(...)  # evt_007/evt_008 → evt_007 aplicado, evt_008 en_revision, motivo contiene "evt_007"
def test_pago_parcial(...)                                            # evt_005 → R-1018 pago_parcial, motivo contiene "1200 de 2400"
def test_reserva_inexistente(...)                                     # evt_006 → pago_reserva_inexistente
def test_pago_sobre_reserva_cancelada(...)                            # evt_009 → R-1010 sigue cancelada, revision
def test_rechazado_y_pendiente_no_confirman(...)                      # evt_003, evt_010 → reservas siguen pendiente_pago
def test_monto_reserva_null_no_se_aplica(...)                         # Review Focus 2
def test_error_a_mitad_hace_rollback(monkeypatch, ...)                # Review Focus 3: forzar excepción en la regla → 0 filas en pagos; segunda corrida sin el fallo → registrado
def test_segunda_corrida_no_registra_nada(...)                        # nuevos == 0
```
- [x] **Step 2:** `uv run pytest tests/test_pagos.py -v` → FAIL.
- [x] **Step 3:** Implementar `pipeline/pagos.py`.
- [x] **Step 4:** `uv run pytest -v` → PASS.

### Task 4: Clasificación de mensajes

**Files:**
- Create: `pipeline/clasificador.py`, `pipeline/mensajes.py`, `tests/test_mensajes.py`

**Interfaces:**
- Consumes: `conectar`, `marcar_para_revision`.
- Produces:
  - `class Clasificacion(BaseModel)` (pydantic): `categoria: Literal["cambio_fecha", "problema_pago", "consulta", "otro"]`, `confianza: float`, `temas_multiples: bool`, `contradice_datos: bool`, `motivo: str`.
  - `class Clasificador(Protocol): modelo: str; def clasificar(self, mensaje: str, contexto: str) -> Clasificacion`
  - `class ClaudeClasificador`: `__init__(self, modelo: str = os.environ.get("PIPELINE_MODEL", "claude-haiku-5-5"))`. Usa structured outputs del SDK (`client.messages.parse` con `Clasificacion` como schema; la sintaxis exacta sale del README del SDK de Python), `effort: "low"` y `max_tokens` de alrededor de 1024. El system prompt define las cuatro categorías, explica qué significan `temas_multiples` y `contradice_datos`, y pide no inventar confianza alta.
  - `motivo_revision(c: Clasificacion) -> str | None`: `None` si no hace falta revisión. Si no, concatena las razones ("confianza 0.55", "categoría otro", "mezcla varios temas", "contradice los datos: …").
  - `procesar_mensajes(conn, clasificador: Clasificador, ruta_csv: str) -> ResumenMensajes`, con `@dataclass ResumenMensajes(clasificados: int, cacheados: int, fallidos: int)`.
- Contexto de la reserva (un string): viaje, fecha, estado, monto y la lista de pagos registrados (`evento_id`, monto, estado, resultado). Si la reserva no existe: `"reserva no encontrada"`.
- Tipo de revisión: `mensaje_dudoso`. Referencia: `mensaje_id`.
- `FakeClasificador` en `tests/conftest.py`: devuelve resultados fijos por texto, cuenta las llamadas y puede lanzar una excepción para un mensaje dado.

- [x] **Step 1: Tests**
```python
def test_motivo_revision_baja_confianza(): ...       # confianza 0.5 → contiene "confianza"
def test_motivo_revision_otro(): ...
def test_motivo_revision_multiples_temas(): ...
def test_clasificacion_segura_no_va_a_revision(): ... # consulta 0.95 → None
def test_segunda_corrida_no_llama_al_modelo(...)      # fake.llamadas == 10 tras la 1ª corrida y sigue en 10 tras la 2ª; cacheados == 10
def test_falla_de_api_deja_mensaje_pendiente(...)     # Review Focus 4: fallidos == 1, ese mensaje no está en clasificaciones; la siguiente corrida sin fallo lo clasifica
def test_contexto_reserva_inexistente(...)            # Review Focus 5: el fake recibe un contexto que contiene "reserva no encontrada"
```
- [x] **Step 2:** `uv run pytest tests/test_mensajes.py -v` → FAIL.
- [x] **Step 3:** Leer `python/claude-api/README.md` del skill claude-api para la sintaxis exacta de structured outputs y effort. Implementar `clasificador.py` y `mensajes.py`. Atrapar `anthropic.APIError` por mensaje, contarlo en `fallidos` y no guardar nada de ese mensaje.
- [x] **Step 4:** `uv run pytest -v` → PASS.

### Task 5: Orquestación, test de idempotencia y README

**Files:**
- Create: `pipeline/main.py`, `tests/test_idempotencia.py`, `README.md`, `.gitignore` (`*.db`, `.venv/`)

**Interfaces:**
- Consumes: todo lo anterior.
- Produces:
  - `ejecutar(ruta_db: str, dir_datos: str, clasificador: Clasificador) -> dict[str, int]`: corre clientes/reservas → pagos → mensajes, en ese orden (los mensajes necesitan los pagos ya registrados para armar el contexto). Devuelve `COUNT(*)` por tabla.
  - `main()`: CLI `uv run python -m pipeline.main [--db pipeline.db] [--datos data]`. Imprime el resumen de cada paso, los conteos por tabla y la cola de revisión (`tipo | referencia | motivo`).

- [x] **Step 1: Test**
```python
def test_correr_dos_veces_no_duplica_nada(tmp_path):
    fake = FakeClasificador(...)
    primera = ejecutar(str(tmp_path / "t.db"), "data", fake)
    segunda = ejecutar(str(tmp_path / "t.db"), "data", fake)
    assert primera == segunda
    assert primera["pagos"] == 10 and primera["reservas"] == 22 and primera["clientes"] == 19
```
- [x] **Step 2:** `uv run pytest tests/test_idempotencia.py -v` → FAIL.
- [x] **Step 3:** Implementar `main.py`.
- [x] **Step 4:** `uv run pytest -v` → PASS.
- [x] **Step 5:** Corrida real: `uv run python -m pipeline.main` dos veces seguidas. Esperado: conteos idénticos, y en la segunda corrida `clasificados == 0` y `nuevos == 0`.
- [x] **Step 6:** README con: qué hace, cómo correrlo, decisiones (con el porqué en una línea cada una), problemas encontrados en los datos, qué quedó afuera y por qué, y cómo se usó la IA (completa Pedro, con lo real).
