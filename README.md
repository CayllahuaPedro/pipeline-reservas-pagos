# Pipeline de reservas, pagos y mensajes

Programa de línea de comandos que hace tres cosas: carga los clientes de una planilla de reservas en un CRM simulado,
concilia los avisos de pago contra las reservas y clasifica con IA los mensajes de los clientes. **Es idempotente:**
si lo corrés N veces, la base queda igual que después de la primera corrida. Todo lo que no cierra va a una cola de
`revision_humana`, con el motivo explicado para la persona que la tiene que atender.

## Cómo correrlo

```bash
uv sync
read -rs -p "API key: " K && printf 'ANTHROPIC_API_KEY=%s\n' "$K" > .env && unset K   # una sola vez
uv run --env-file .env python -m pipeline.main     # correrlo dos veces: los conteos no cambian
uv run pytest                                       # 39 tests; no usan la API
```

Para empezar de cero: `rm pipeline.db`.

Para explorar las tablas en el navegador: `uvx datasette pipeline.db` (abrí http://127.0.0.1:8001).

**Resultado esperado en la segunda corrida:** 0 reservas nuevas, 0 pagos nuevos y 0 mensajes enviados al modelo.
Los conteos dan siempre `clientes 19 · reservas 22 · pagos 10 · clasificaciones 10`.

## Cómo se evita registrar un pago dos veces

Hay dos capas, porque hay dos problemas distintos:

| Problema | Ejemplo en los datos | Defensa |
|---|---|---|
| El mismo aviso llega dos veces | `evt_002` repetido | **La base de datos.** `evento_id` es clave primaria y el insert usa `ON CONFLICT DO NOTHING`. Las reglas se aplican solo si la inserción ocurrió. |
| El mismo pago llega con dos IDs distintos | `evt_007` y `evt_008`, con un minuto de diferencia | **Una regla de negocio.** Si la reserva ya está pagada, el pago nuevo no se aplica y va a revisión como "posible doble cobro". |

Cada evento se procesa en **una transacción**: registrar el pago, actualizar la reserva y encolar la revisión pasan
todos juntos o no pasa ninguno. Si el programa se corta a la mitad, se hace rollback y la próxima corrida lo retoma
(`test_error_a_mitad_hace_rollback`).

La idempotencia la garantiza el motor de la base, no un `SELECT` previo para ver si el registro existe. Así no hay
*race conditions* aunque corran dos procesos en paralelo.

## Decisiones

| Tema | Decisión | Por qué |
|---|---|---|
| Identidad del cliente | Email normalizado (`trim` + minúsculas); si falta o es inválido, el teléfono | R-1001 y R-1005 son la misma persona escrita distinto. El teléfono lo confirma y resuelve R-1006, que no tiene email. |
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

## Cómo usé la IA

Trabajé con Claude (Claude Code) como pair programmer: análisis de los datos, diseño, tests primero (TDD) e
implementación. Yo dirigí las decisiones y revisé cada paso. Lo que la IA propuso mal o no vio, y corregí:

- **Primer análisis incompleto.** Detectó las trampas obvias, pero no M-01 (dos días, no uno), no M-09 (contradicción
  con el estado) y no el riesgo de pisar los estados al recargar el CSV.
- **Interpretación de `evt_002`.** Al principio lo trató como "pago duplicado". En realidad es un aviso reenviado por el
  proveedor: el sistema registra un solo pago, y por eso el reclamo de M-04 tiene que verlo una persona.
- **"Reintentos fuera de alcance".** Lo puso en la lista de lo que quedaba afuera. Al cuestionarlo, quedó claro que el
  SDK ya reintenta los errores transitorios y que la idempotencia funciona como reintento entre corridas.
- **Clasificación en producción.** Haiku resolvió bien 9 de los 10 mensajes, pero no vio la inconsistencia de M-01.
  No ajusté el prompt para forzar ese caso: lo documenté como límite del enfoque.

---

## Consigna

### Contexto

Una empresa vende viajes deportivos. Las reservas están en una planilla (tipo Airtable), los clientes en un CRM
(tipo HubSpot) y los pagos llegan como avisos de un proveedor de pagos.

Los datos de ejemplo están en `data/`:

- `reservas.csv`
- `avisos_de_pago.json`
- `mensajes_clientes.csv`

### Objetivos

1. **Leer las reservas y cargar los clientes en el CRM sin duplicación**  
   El CRM puede ser simulado con una base de datos local.
2. **Procesar los avisos de pago y actualizar el estado de cada reserva.** Ningún pago debería registrarse dos
   veces, y todo lo que no cierre debería quedar marcado para que lo revise una persona.
3. **Usar IA para clasificar los mensajes de los clientes** (por ejemplo: cambio de fecha, problema de pago o
   consulta). Cuando la IA no esté segura, el mensaje debería quedar marcado para revisión humana.

Se pueden usar las herramientas, librerías y modelos que se prefieran. No hace falta construir integraciones
reales ni una interfaz gráfica: la prioridad es que la lógica funcione y que las decisiones estén bien justificadas.

**Requisito clave:** si el programa se ejecuta dos veces seguidas, no se debe duplicar nada.
