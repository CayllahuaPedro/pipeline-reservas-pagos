import os
from typing import Literal, Protocol

import anthropic
from pydantic import BaseModel

UMBRAL_CONFIANZA = 0.7
MODELO_POR_DEFECTO = "claude-haiku-5-5"

INSTRUCCIONES = """\
Clasificás mensajes de clientes de una agencia que vende viajes a eventos deportivos.

Categorías:
- cambio_fecha: el cliente quiere modificar la fecha de su viaje.
- problema_pago: cobro rechazado, cobro duplicado, pago no reflejado u otro problema con un pago.
- consulta: pregunta sobre el viaje, el paquete, la logística o la disponibilidad.
- cancelacion: el cliente quiere cancelar su reserva o su viaje.
- otro: no encaja en las anteriores (por ejemplo cambios de pasajeros o mensajes sin una solicitud concreta).

Junto con el mensaje recibís el estado de la reserva en nuestro sistema. Completá:
- temas_multiples: true si el mensaje pide más de una gestión distinta.
- contradice_datos: true si lo que afirma el cliente no coincide con los datos de la reserva (fechas, estado o pagos).
- confianza: entre 0 y 1, qué tan seguro estás de la categoría. Una persona revisa los casos dudosos, así que
  ante la ambigüedad es preferible una confianza baja a forzar una categoría.
- motivo: una oración en español que justifique la decisión citando el dato concreto.
"""


class Clasificacion(BaseModel):
    categoria: Literal["cambio_fecha", "problema_pago", "consulta", "cancelacion", "otro"]
    confianza: float
    temas_multiples: bool
    contradice_datos: bool
    motivo: str


class ErrorClasificacion(Exception):
    pass


class Clasificador(Protocol):
    modelo: str

    def clasificar(self, mensaje: str, contexto: str) -> Clasificacion: ...


class ClaudeClasificador:
    def __init__(self, modelo: str | None = None) -> None:
        self.modelo = modelo or os.environ.get("PIPELINE_MODEL", MODELO_POR_DEFECTO)
        self._cliente = anthropic.Anthropic()

    def clasificar(self, mensaje: str, contexto: str) -> Clasificacion:
        try:
            respuesta = self._cliente.messages.parse(
                model=self.modelo,
                max_tokens=2048,
                system=INSTRUCCIONES,
                messages=[{"role": "user", "content": f"<reserva>\n{contexto}\n</reserva>\n<mensaje>\n{mensaje}\n</mensaje>"}],
                output_config={"effort": "low"},
                output_format=Clasificacion,
            )
        except anthropic.APIError as error:
            raise ErrorClasificacion(f"error de la API: {error}") from error

        if respuesta.stop_reason != "end_turn" or respuesta.parsed_output is None:
            raise ErrorClasificacion(f"respuesta no utilizable (stop_reason={respuesta.stop_reason})")
        return respuesta.parsed_output


def motivo_revision(clasificacion: Clasificacion) -> str | None:
    razones = []
    if clasificacion.confianza < UMBRAL_CONFIANZA:
        razones.append(f"confianza {clasificacion.confianza:.2f}")
    if clasificacion.categoria == "cancelacion":
        razones.append("cancelación: requiere gestión manual (reembolso)")
    if clasificacion.categoria == "otro" and not clasificacion.temas_multiples:
        razones.append("no encaja en ninguna categoría")
    if clasificacion.temas_multiples:
        razones.append("mezcla varios temas")
    if clasificacion.contradice_datos:
        razones.append("contradice los datos de la reserva")
    return "; ".join(razones) or None
