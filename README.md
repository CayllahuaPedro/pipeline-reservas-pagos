# Pipeline de reservas, pagos y mensajes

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
