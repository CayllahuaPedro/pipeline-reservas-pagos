# Pipeline de reservas, pagos y mensajes

[![tests](https://github.com/CayllahuaPedro/pipeline-reservas-pagos/actions/workflows/tests.yml/badge.svg)](https://github.com/CayllahuaPedro/pipeline-reservas-pagos/actions/workflows/tests.yml)

Programa de línea de comandos que hace tres cosas: carga los clientes de una planilla de reservas en un CRM simulado,
concilia los avisos de pago contra las reservas y clasifica con IA los mensajes de los clientes. **Es idempotente:**
si lo corrés N veces, la base queda igual que después de la primera corrida. Todo lo que no cierra va a una cola de
`revision_humana`, con el motivo explicado para la persona que la tiene que atender.

**En 30 segundos:**

- **Pagos sin duplicar:** `evento_id` es clave primaria con `ON CONFLICT DO NOTHING`, en una transacción por evento. Un mismo pago con dos IDs (`evt_007`/`evt_008`) lo frena una regla de negocio.
- **Clientes sin duplicar:** se identifican por email normalizado y, si falta, por teléfono. Si el teléfono coincide pero el email es otro, se asocian y van a revisión.
- **IA:** Claude Haiku con salida estructurada. Va a revisión si la confianza es baja, si es una cancelación, si el mensaje no encaja, si mezcla temas o si contradice los datos de la reserva. Lo medí contra respuestas esperadas.
- **Correrlo dos veces:** la segunda corrida da 0 reservas, 0 pagos y 0 llamadas al modelo. Hay un test que lo verifica.

## Cómo correrlo

```bash
uv sync
read -rs -p "API key: " K && printf 'ANTHROPIC_API_KEY=%s\n' "$K" > .env && unset K   # una sola vez
uv run --env-file .env python -m pipeline.main     # correrlo dos veces: los conteos no cambian
uv run pytest                                       # 52 tests; no usan la API (también corren en CI)
uv run --env-file .env python -m pipeline.evaluar  # mide el clasificador contra respuestas esperadas
```

Para empezar de cero: `rm pipeline.db`.

Para ver la base en la terminal sin volver a correr el pipeline: `uv run python -m pipeline.ver` (conteos y cola de revisión) o `uv run python -m pipeline.ver reservas pagos` (tablas completas). Para ver todo lo relacionado con una referencia de la cola (cliente, reserva, pagos, mensajes y revisiones): `uv run python -m pipeline.ver --ficha evt_008`.

Para explorar las tablas en el navegador: `uvx datasette pipeline.db` (abrí http://127.0.0.1:8001).

**Resultado esperado en la segunda corrida:** 0 reservas nuevas, 0 pagos nuevos y 0 mensajes enviados al modelo.
Los conteos dan siempre `clientes 19 · reservas 22 · pagos 10 · clasificaciones 10`.

## Cómo se evita registrar un pago dos veces

Hay dos capas, porque hay dos problemas distintos:

| Problema | Ejemplo en los datos | Defensa |
|---|---|---|
| El mismo aviso llega dos veces | `evt_002` repetido | **La base de datos.** `evento_id` es clave primaria y el insert usa `ON CONFLICT DO NOTHING`. Las reglas se aplican solo si la inserción ocurrió. |
| El mismo pago llega con dos IDs distintos | `evt_007` y `evt_008`, con un minuto de diferencia | **Una regla de negocio.** Si la reserva ya está pagada, el pago nuevo no se aplica y va a revisión como "posible doble cobro". |
| Llega un pago para una reserva que la planilla ya marcaba `confirmada` | No está en los datos; lo agregué como caso de borde (R-1009 y R-1017 están confirmadas y sin pagos) | **Una regla de negocio.** Probablemente ya se pagó por otra vía, así que va a revisión en lugar de aplicarse en silencio. |

Cada evento se procesa en **una transacción**: registrar el pago, actualizar la reserva y encolar la revisión pasan
todos juntos o no pasa ninguno. Si el programa se corta a la mitad, se hace rollback y la próxima corrida lo retoma
(`test_error_a_mitad_hace_rollback`).

La idempotencia la garantiza el motor de la base, no un `SELECT` previo para ver si el registro existe. Así no hay
*race conditions* aunque corran dos procesos en paralelo.

## Decisiones

| Tema | Decisión | Por qué |
|---|---|---|
| Identidad del cliente | Email normalizado (`trim` + minúsculas); si falta o es inválido, el teléfono | R-1001 y R-1005 son la misma persona escrita distinto. El teléfono lo confirma y resuelve R-1006, que no tiene email. |
| Mismo teléfono, otro email | Se asocia al cliente existente y va a revisión (`cliente_posible_duplicado`) | Puede ser la misma persona con otro email o una familia que comparte celular. No se adivina: lo confirma una persona. |
| CSV de reservas | Es la carga inicial (`ON CONFLICT DO NOTHING`), no un upsert | Si se re-aplicara en cada corrida, devolvería a `pendiente_pago` reservas que ya confirmó un pago, y nadie las volvería a confirmar. |
| Montos inválidos | Se guardan como `NULL` y van a revisión; nunca se corrigen solos | Es tentador cambiar `-6100` por `6100`, pero adivinar un monto cuesta plata real. |
| Fechas `dd/mm/aaaa` | Se convierten a ISO, con la convención argentina | `23/05/2027` no es ambigua. Un formato que no se reconoce va a revisión. |
| Orden de los pagos | Se ordenan por `(fecha, evento_id)` antes de procesar | El resultado es determinístico: en un doble cobro se aplica siempre el primero. |
| Pago parcial | La reserva pasa a `pago_parcial` y va a revisión | Un segundo pago que completa el total la confirma. |
| Puerto `CRM` | `Protocol` con un adaptador `SqliteCRM` | Pasar a HubSpot es escribir una clase más. |
| Modelo | `claude-haiku-5-5` con `effort: low` (configurable con `PIPELINE_MODEL`) | Clasificar es una tarea simple; corresponde el modelo más barato que la resuelve. Cuesta menos de 1 centavo por corrida. |
| Salida del modelo | Estructurada (Pydantic): `categoria`, `confianza`, `temas_multiples`, `contradice_datos`, `motivo` | Es validable y auditable. La categoría `otro` existe para no forzar una clasificación. |
| Cuándo un mensaje va a revisión | `confianza < 0.7`, o `otro`, o más de un tema, o contradicción con los datos | **La confianza autodeclarada no está calibrada.** M-04 y M-07 vinieron con 0.93 y 0.95, y aun así tienen que verlos una persona. |
| Contexto para el modelo | Cada mensaje viaja con su reserva y sus pagos registrados | Así el modelo detectó que M-04 ("dos cobros") contradice que haya un solo pago registrado. |
| Clasificaciones en caché | Se guardan por `mensaje_id` y no se reenvían al modelo | Es más barato y además es idempotente: una segunda llamada podría devolver otra categoría. Si la API falla, el mensaje queda pendiente y la próxima corrida lo reintenta. |

## Problemas encontrados en los datos

| Dato | Problema | Qué hace el programa |
|---|---|---|
| R-1001 / R-1005 | Misma persona, email en mayúsculas y con un espacio al final | Un solo cliente |
| R-1002 / R-1013 | `Martina Gómez` y `Martina Gomez`, email en mayúsculas | Un solo cliente |
| R-1004 / R-1021 | Misma clienta con dos reservas | Un solo cliente |
| R-1007 | Fila repetida tal cual | Se ignora (si tuviera datos distintos, iría a revisión) |
| R-1006 | Sin email | Cliente identificado por teléfono → revisión |
| R-1014 | `@gmail` sin dominio | Email descartado → revisión |
| R-1008 | Monto negativo | `NULL` → revisión |
| R-1016 | Sin monto | `NULL` → revisión |
| R-1009 | Fecha `23/05/2027` | Normalizada a `2027-05-23` |
| `evt_002` | Aviso repetido | Se registra una vez |
| `evt_007` / `evt_008` | Dos IDs para el mismo pago | Se aplica el primero; el segundo va a revisión |
| `evt_005` | Pago parcial (1200 de 2400) | `pago_parcial` → revisión |
| `evt_006` | Reserva `R-9999` inexistente | Revisión |
| `evt_009` | Pago aprobado sobre una reserva cancelada | Revisión (posible reembolso) |
| `evt_003` / `evt_010` | Pago rechazado / pendiente | Se registran sin confirmar la reserva |
| M-04 | "Dos cobros", pero hay un solo pago registrado (`evt_002` fue un aviso reenviado) | Revisión: contradice los datos |
| M-09 | "Pagué y sigo viendo pendiente", pero la reserva figura confirmada y sin pagos | Revisión: contradice los datos |
| M-06 | Mezcla un cambio de pasajero con el pago en cuotas | Revisión: varios temas |
| M-07 | "Quiero cancelar": no entra en ninguna categoría | Revisión: `otro` |
| M-01 | Pide adelantar "un día", pero del 29 al 27 son dos | ⚠️ **El modelo no lo detectó.** Ver limitaciones. |

## Qué tan bien clasifica la IA

`evals/mensajes_esperados.csv` tiene la categoría y la decisión de revisión esperadas para cada mensaje, con su
justificación. `python -m pipeline.evaluar` compara el modelo contra esas respuestas (con `--modelo` se prueba otro).

| Modelo | Categoría | Ruteo a revisión | Costo relativo | Falló en |
|---|---|---|---|---|
| `claude-haiku-5-5` | 9/10 | 8/10 | 1x | M-01, M-05 |
| `claude-sonnet-5-5` | 9/10 | 9/10 | ~20x | M-01 |

**Me quedo con Haiku.** El único caso extra que resuelve Sonnet es M-05, una charla sin pedido concreto. Si se
escapa, alguien de atención la responde como consulta y no se pierde nada. El caso que sí importa, M-01, lo fallan
los dos.

**Lo que muestra M-01:** Sonnet escribió en su `motivo` que había ambigüedad ("un día antes sería el 28 y menciona el
27") y que convenía revisarlo, pero sus campos estructurados no lo marcaron. El razonamiento en texto libre y los
flags no siempre coinciden, y el ruteo depende solo de los flags. Por eso las validaciones de fechas y montos tienen
que ser reglas de código, no responsabilidad del modelo.

Con 10 mensajes, esto es una prueba de humo, no una métrica estadística, y el modelo no es determinístico: los números
pueden variar un caso entre corridas.

## Qué quedó afuera y por qué

- **HubSpot y Airtable reales.** La consigna no los pide. El puerto `CRM` deja preparado el reemplazo.
- **Endpoint HTTP para los webhooks de pago.** Los avisos se leen del JSON. La lógica de deduplicación sería la misma.
- **Interfaz gráfica.** La consigna prioriza la lógica. La salida es un resumen en la terminal más la base SQLite;
  para inspeccionarla uso [Datasette](https://datasette.io), que no requiere escribir código.
- **Matching difuso de nombres.** Email más teléfono es determinístico y alcanza para estos datos. Comparar nombres por similitud trae falsos positivos.
- **Validaciones determinísticas sobre los mensajes.** M-01 muestra que el modelo puede pasar por alto errores aritméticos de fechas. En producción, eso lo resolvería una regla de código, no el LLM.

**Limitación conocida:** `SqliteCRM` comparte la transacción con las reservas. Con un CRM externo eso ya no se cumple:
si falla la reserva, el contacto ya quedó creado. Igual no se duplica en la siguiente corrida, porque la búsqueda por
email lo encuentra.

**Limitación conocida:** los montos se parsean como enteros porque todos los datos de ejemplo lo son. Un monto con
decimales (`4200.50`) no se pierde, pero termina en revisión como "monto inválido". La corrección sería guardar
centavos enteros (`420050`), como hacen las pasarelas de pago. No usaría `float`: con dinero, el redondeo rompe las
comparaciones de conciliación (`0.1 + 0.2 != 0.3`).

## Cómo usé la IA

Trabajé con Claude (Claude Code) como pair programmer: análisis de los datos, diseño, tests primero (TDD) e
implementación. Yo dirigí las decisiones y revisé cada paso. Lo que la IA propuso mal o no vio, y corregí:

- **Primer análisis incompleto.** Detectó las trampas obvias, pero no M-01 (dos días, no uno), no M-09 (contradicción
  con el estado) y no el riesgo de pisar los estados al recargar el CSV.
- **Interpretación de `evt_002`.** Al principio lo trató como "pago duplicado". En realidad es un aviso reenviado por el
  proveedor: el sistema registra un solo pago, y por eso el reclamo de M-04 tiene que verlo una persona.
- **"Reintentos fuera de alcance".** Lo puso en la lista de lo que quedaba afuera. Al cuestionarlo, quedó claro que el
  SDK ya reintenta los errores transitorios y que la idempotencia funciona como reintento entre corridas.
- **Clasificación en producción.** Ningún modelo detectó la inconsistencia de M-01 (ver "Qué tan bien clasifica la
  IA"). No ajusté el prompt para forzar ese caso: lo documenté como límite del enfoque.
- **Caso de borde que faltaba.** Revisando el código encontramos que un pago sobre una reserva que la planilla ya
  marcaba `confirmada` se aplicaba sin aviso. Lo cubrí con un test y una regla nueva.
