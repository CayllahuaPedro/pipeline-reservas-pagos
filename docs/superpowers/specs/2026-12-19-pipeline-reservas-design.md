# Pipeline de reservas, pagos y mensajes — Diseño

## Intención

Ejercicio técnico. Se evalúa el criterio para resolver el problema
(decisiones, trampas detectadas en los datos, idempotencia), no lo sofisticado del código.

## Objetivos

1. Cargar clientes desde `reservas.csv` a un CRM simulado sin duplicarlos.
2. Procesar `avisos_de_pago.json`, actualizar el estado de las reservas, no registrar nunca un pago dos veces
   y mandar a revisión humana todo lo que no cierre.
3. Clasificar `mensajes_clientes.csv` con IA y mandar a revisión humana los casos dudosos.
4. Correr el programa dos veces seguidas sin que se duplique nada.

**Fuera de alcance:** interfaz gráfica, HubSpot/Airtable reales, endpoint HTTP para webhooks
(los avisos se leen del JSON) y matching difuso de nombres.

**Anti-objetivo:** sobreingeniería visible (más de ~2–3 h de trabajo aparente).

## Enfoques considerados

| Enfoque | Trade-off | Decisión |
|---|---|---|
| Idempotencia en la lógica (chequear "¿ya existe?" antes de insertar) | Race conditions; un corte a mitad de corrida deja estado inconsistente | Descartado |
| **Idempotencia en la base: claves únicas + `ON CONFLICT DO NOTHING` + transacción por unidad de trabajo** | Requiere pensar bien las claves | **Elegido** |
| Archivo JSON como CRM | Sin transacciones ni restricciones | Descartado |

## Stack

Python 3 + `sqlite3` (stdlib) + SDK `anthropic`. `uv` para el entorno y `pytest` para los tests.
Modelo: `claude-haiku-5-5` (configurable vía `PIPELINE_MODEL`). Clasificar es una tarea simple y conviene usar
el modelo más barato que la resuelve.

## Esquema

- `clientes(id, nombre, email UNIQUE NULL, telefono UNIQUE NULL)`
- `reservas(reserva_id PK, cliente_id FK, viaje, fecha_viaje, monto_usd NULL, estado)`
- `pagos(evento_id PK, reserva_id, monto_usd, estado, fecha, resultado)`
- `clasificaciones(mensaje_id PK, reserva_id, categoria, confianza, temas_multiples, contradice_datos, motivo, modelo)`
- `revision_humana(id, tipo, referencia, motivo, creado_en, UNIQUE(tipo, referencia))`

## Reglas de negocio

### Clientes (puerto `CRM`, adaptador `SqliteCRM`)
- Email normalizado: `strip().lower()`. Es válido si tiene el formato `x@dominio.tld`.
- Teléfono normalizado: solo dígitos.
- Identidad: se busca primero por email válido y después por teléfono. Si no hay coincidencia, se crea el cliente.
- Si falta el email o es inválido, el cliente se crea igual (identificado por teléfono) y queda en revisión.

### Reservas
- El CSV es la **carga inicial**: `INSERT ... ON CONFLICT(reserva_id) DO NOTHING`. Una segunda corrida
  no pisa los estados que ya actualizaron los pagos.
- Fechas `dd/mm/aaaa` → ISO (convención argentina, documentada).
- Monto vacío o ≤ 0 → se guarda `NULL` y la reserva va a revisión. No se corrige plata automáticamente.

### Pagos (una transacción por evento)
1. `INSERT INTO pagos ... ON CONFLICT(evento_id) DO NOTHING`. Si no insertó, el evento ya fue procesado → se saltea.
2. Reglas:
   - La reserva no existe → revisión.
   - `rechazado` / `pendiente` → se registra y la reserva no cambia.
   - `aprobado`:
     - La reserva está cancelada → revisión (posible reembolso).
     - La reserva tiene un monto inválido → revisión.
     - La reserva ya estaba pagada → revisión ("posible doble cobro, ya pagada por evt_X"). El pago no se aplica.
     - Pago parcial → `pago_parcial` + revisión ("1200 de 2400").
     - Pago exacto → `confirmada`.
     - Sobrepago → revisión.
3. Los eventos se procesan ordenados por `(fecha, evento_id)` para que el resultado sea determinístico.

### Mensajes
- Primero se mira la caché: si el `mensaje_id` ya está en `clasificaciones`, no se llama al modelo.
- Al modelo se le pasa el mensaje junto con el contexto de la reserva (viaje, fecha, estado, pagos registrados).
- Salida estructurada: `categoria ∈ {cambio_fecha, problema_pago, consulta, otro}`, `confianza`,
  `temas_multiples`, `contradice_datos`, `motivo`.
- Va a revisión si: `confianza < 0.7`, `categoria == otro`, `temas_multiples` o `contradice_datos`.
  La confianza autodeclarada no está calibrada, por eso no es la única señal.
- Si la API falla, ese mensaje no se guarda y lo retoma la próxima corrida.

## Verificación
- `test_idempotencia`: corre el pipeline dos veces con un clasificador falso y compara los conteos de todas las tablas.
- Tests de reglas de pago: duplicado por ID, doble cobro con distinto ID, parcial, cancelada e inexistente.

## Decisiones tomadas por el implementador
- Umbral de confianza en 0.7.
- El nombre del cliente es el de la primera aparición.
- Los artefactos (código, README) se escriben en español para mantener el idioma de los datos y del equipo.
