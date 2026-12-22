# Pipeline de reservas, pagos y mensajes

[![tests](https://github.com/CayllahuaPedro/pipeline-reservas-pagos/actions/workflows/tests.yml/badge.svg)](https://github.com/CayllahuaPedro/pipeline-reservas-pagos/actions/workflows/tests.yml)

Programa de línea de comandos que:

1. Carga clientes y reservas desde `reservas.csv` a una base SQLite (con un CRM simulado).
2. Concilia los avisos de pago contra las reservas.
3. Clasifica con IA los mensajes de los clientes.

**Es idempotente:** correrlo N veces deja la base igual que la primera vez. Todo lo que no cierra va a la cola
`revision_humana`, con el motivo explicado.

## Cómo correrlo

```bash
uv sync
read -rs -p "API key: " K && printf 'ANTHROPIC_API_KEY=%s\n' "$K" > .env && unset K   # una sola vez
uv run --env-file .env python -m pipeline.main      # el pipeline
uv run pytest                                        # 52 tests, sin API (también en CI)
uv run --env-file .env python -m pipeline.evaluar   # mide el clasificador
```

| Para… | Comando |
|---|---|
| Ver conteos y cola de revisión | `uv run python -m pipeline.ver` |
| Ver tablas completas | `uv run python -m pipeline.ver reservas pagos` |
| Ver todo lo de una referencia de la cola | `uv run python -m pipeline.ver --ficha evt_008` |
| Explorar en el navegador | `uvx datasette pipeline.db` |
| Empezar de cero | `rm pipeline.db` |

**Segunda corrida esperada:** 0 reservas, 0 pagos y 0 llamadas al modelo. Conteos fijos:
`clientes 19 · reservas 22 · pagos 10 · clasificaciones 10`.

## Cómo no se duplica nada

| Riesgo | Defensa |
|---|---|
| El mismo aviso llega dos veces (`evt_002`) | `evento_id` es clave primaria con `ON CONFLICT DO NOTHING`. Las reglas se aplican solo si se insertó. |
| El mismo pago con dos IDs (`evt_007`/`evt_008`) | Si la reserva ya está pagada, el segundo va a revisión como posible doble cobro. |
| Pago sobre una reserva ya `confirmada` sin pagos | Va a revisión en vez de aplicarse en silencio (caso de borde agregado). |
| El mismo cliente escrito distinto | Email normalizado; si falta, teléfono. Mismo teléfono con otro email → se asocia y va a revisión. |
| Volver a llamar al modelo | Las clasificaciones se guardan por `mensaje_id`. Si la API falla, se reintenta en la próxima corrida. |

Cada evento de pago se procesa en **una transacción**: si el programa se corta, hay rollback y la próxima corrida lo
retoma. La idempotencia la garantiza el motor de la base, no un `SELECT` previo: dos corridas a la vez no duplican
pagos, aunque una puede cortarse con `database is locked` y hay que volver a correrla.

## Decisiones

| Tema | Decisión | Por qué |
|---|---|---|
| CSV de reservas | Carga inicial, no upsert | Re-aplicarlo devolvería a `pendiente_pago` reservas que ya confirmó un pago. |
| Montos inválidos | `NULL` + revisión, nunca se corrigen solos | Adivinar que `-6100` es `6100` cuesta plata real. |
| Fechas `dd/mm/aaaa` | Se pasan a ISO; formato desconocido → revisión | `23/05/2027` no es ambigua. |
| Orden de pagos | Por `(fecha, evento_id)` | Determinístico: en un doble cobro se aplica siempre el primero. |
| Puerto `CRM` | `Protocol` + adaptador `SqliteCRM` | Pasar a HubSpot es escribir una clase más. |
| Modelo | `claude-haiku-5-5`, `effort: low` (`PIPELINE_MODEL` para cambiarlo) | Tarea simple: el modelo más barato que la resuelve. Menos de 1 centavo por corrida. |
| Salida del modelo | Pydantic: `categoria`, `confianza`, `temas_multiples`, `contradice_datos`, `motivo` | Validable y auditable. El modelo recibe la reserva y sus pagos como contexto. |

**Categorías:** `cambio_fecha`, `problema_pago`, `consulta`, `cancelacion` y `otro`.

**Un mensaje va a revisión si:** la confianza es menor a 0.7, es una cancelación (requiere gestionar el reembolso),
es `otro`, mezcla varios temas o contradice los datos de la reserva. No alcanza con la confianza: el modelo la
autodeclara y no está calibrada (M-04 vino con 0.93 y tiene que verlo una persona).

## Problemas encontrados en los datos

| Dato | Problema | Resultado |
|---|---|---|
| R-1001/R-1005, R-1002/R-1013, R-1004/R-1021 | Mismo cliente escrito distinto o con dos reservas | Un solo cliente |
| R-1007 | Fila repetida | Se ignora |
| R-1006 / R-1014 | Sin email / email sin dominio | Identificado por teléfono → revisión |
| R-1008 / R-1016 | Monto negativo / sin monto | `NULL` → revisión |
| R-1009 | Fecha `23/05/2027` | `2027-05-23` |
| `evt_002` | Aviso repetido | Un solo pago |
| `evt_007`/`evt_008` | Dos IDs, mismo pago | Se aplica el primero; el otro → revisión |
| `evt_005` | Pago parcial | `pago_parcial` → revisión |
| `evt_006` | Reserva inexistente | Revisión |
| `evt_009` | Pago sobre reserva cancelada | Revisión (posible reembolso) |
| M-04 / M-09 | Reclamo que contradice los pagos registrados | Revisión |
| M-06 | Cambio de pasajero + cuotas | Revisión: varios temas |
| M-07 | "Quiero cancelar" | Revisión: cancelación |
| M-01 | Pide "un día antes", pero del 29 al 27 son dos | ⚠️ El modelo no lo detecta (ver abajo) |

## Qué tan bien clasifica la IA

`evals/mensajes_esperados.csv` tiene la respuesta esperada para cada mensaje; `python -m pipeline.evaluar` compara
contra eso (`--modelo` para probar otro).

| Modelo | Categoría | Ruteo a revisión | Costo | Falló en |
|---|---|---|---|---|
| `claude-haiku-5-5` | 9/10 | 8/10 | 1x | M-01, M-05 |
| `claude-sonnet-5-5` | 9/10 | 9/10 | ~20x | M-01 |

**Me quedo con Haiku.** Lo único extra que resuelve Sonnet es M-05, una charla sin pedido. M-01, el caso que importa,
lo fallan los dos: Sonnet incluso escribió la duda en su `motivo`, pero no la marcó en los flags, y el ruteo depende de
los flags. Por eso las validaciones de fechas y montos tienen que ser reglas de código, no del modelo.

Son 10 mensajes: es una prueba de humo, no una métrica. Los números pueden variar un caso entre corridas.

> Medición hecha antes de agregar la categoría `cancelacion`.

## Qué quedó afuera

- **HubSpot/Airtable reales y endpoint HTTP de webhooks:** no los pide la consigna; el puerto `CRM` y la lógica de
  deduplicación no cambian.
- **Matching difuso de nombres:** email + teléfono alcanza y no da falsos positivos.
- **Validaciones de código sobre los mensajes:** M-01 muestra que hacen falta; en producción las agregaría.

**Limitaciones conocidas:**

- Con un CRM externo, el contacto se crea fuera de la transacción de la reserva. Si la reserva falla, el contacto queda,
  pero no se duplica: la próxima corrida lo encuentra por email.
- Los montos se parsean como enteros. `4200.50` termina en revisión. La corrección sería guardar centavos enteros,
  nunca `float`.

## Cómo usé la IA

Trabajé con Claude Code como pair programmer (análisis, diseño, TDD e implementación). Yo dirigí y revisé cada paso.
Lo que corregí:

- **Análisis incompleto:** no vio M-01, M-09 ni el riesgo de pisar estados al recargar el CSV.
- **`evt_002`:** lo trató como pago duplicado; es un aviso reenviado. Por eso M-04 va a revisión.
- **Reintentos:** los dio por fuera de alcance, pero el SDK ya reintenta y la idempotencia reintenta entre corridas.
- **Caso de borde:** un pago sobre una reserva ya `confirmada` se aplicaba sin aviso. Agregué test y regla.
- **Cancelaciones:** caían en `otro` con el motivo "no encaja en ninguna categoría", aunque el pedido era clarísimo.
  Ahora tienen categoría propia y un motivo que dice qué hacer.
