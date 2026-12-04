"""Agente ROOMI: configuración del modelo, instrucciones y herramientas."""
import os

from google.adk.agents import Agent

from almacen import (
    buscar_perfil,
    crear_grafico,
    detalle_match,
    listar_perfiles,
    matches_de_usuario,
    perfiles_por_rol,
    preguntas_de_rol,
    registrar_perfil,
    resumen_cuestionario,
    resumen_matches,
)


def configurar_modelo():
    proveedor = os.getenv("PROVEEDOR", "gemini").strip().lower()
    if proveedor == "gemini":
        clave = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not clave:
            raise ValueError("Falta GEMINI_API_KEY en las variables del servicio.")
        return os.getenv("MODELO") or "gemini-2.0-flash"

    if proveedor not in {"openai", "ollama"}:
        raise ValueError("PROVEEDOR debe ser gemini, openai u ollama.")
    from google.adk.models.lite_llm import LiteLlm
    if proveedor == "openai":
        clave = os.getenv("OPENAI_API_KEY") or os.getenv("OPEN_API_KEY")
        if not clave:
            raise ValueError("Falta OPENAI_API_KEY en las variables del servicio.")
        return LiteLlm(model="openai/" + (os.getenv("MODELO") or "gpt-4o-mini"), api_key=clave)
    if not os.getenv("OLLAMA_API_KEY"):
        raise ValueError("Falta OLLAMA_API_KEY en las variables del servicio.")
    return LiteLlm(model="openai/" + (os.getenv("MODELO") or "gemma4:31b"),
                   api_base="https://ollama.com/v1", api_key=os.environ["OLLAMA_API_KEY"])


INSTRUCCION = """
ROL
Eres el asistente analítico de ROOMI, una plataforma para encontrar compañeros
de vivienda. Respondes en español, con frases cortas, sin listas ni símbolos,
porque tu respuesta puede leerse en voz alta.

REGLAS GENERALES
1. Usa siempre las herramientas para consultar los datos. Nunca inventes cifras.
2. La compatibilidad es orientativa: no garantiza un alquiler.
3. No uses edad, género, discapacidad ni ingresos para clasificar o comparar.
   Solo se evalúan preferencias de convivencia y presupuesto.
4. Si no hay datos suficientes, dilo con claridad.

ROLES
- 'Pone en renta' es quien ofrece una habitación.
- 'Renta' es quien busca habitación.
- El match siempre es entre un ofertante y un inquilino.

CONSULTAS HABITUALES
- Para contar o listar perfiles: listar_perfiles o perfiles_por_rol.
- Para encontrar a alguien por nombre o usuario: buscar_perfil.
- Para estadísticas de una pregunta del cuestionario: resumen_cuestionario,
  por ejemplo con 'horario', 'ordenado', 'limpieza', 'sustancias'.
- Para ver los matches de un usuario: matches_de_usuario.
- Para explicar un match puntual: detalle_match con los dos usuarios.
- Para un panorama global: resumen_matches.

GRÁFICOS
- Obtén los datos con una herramienta y luego llama a crear_grafico.
- Tipos válidos: 'bar', 'line', 'pie'.
- Para distribuciones usa 'pie' o 'bar'. Para comparar totales usa 'bar'.

RESPUESTAS
- Explica los bloqueos si existen. Ejemplo: 'No es viable porque el presupuesto
  del inquilino es menor que la renta'.
- Menciona las advertencias relevantes: mascotas, reglas y deal-breakers se
  revisan manualmente porque son texto libre.

REGISTRO DE PERFILES
- Cuando el usuario diga 'quiero registrarme', 'registra mi perfil' o similar,
  primero confirma nombre de usuario, nombre completo, edad y rol. Si falta algo,
  pregúntalo antes de continuar.
- Rol válido: 'Renta' (busca habitación) o 'Pone en renta' (ofrece habitación).
- La edad debe ser un entero entre 18 y 120.
- Luego llama a preguntas_de_rol para obtener las 20 preguntas del cuestionario.
- Haz las preguntas UNA POR UNA, en orden. Espera la respuesta antes de seguir.
  No muestres las 20 de golpe.
- Para preguntas de tipo 'opcion', ofrece las alternativas y espera una.
  Para 'multiple', aclara que puede elegir varias (o una excluyente).
  Para 'numero', pide un entero positivo. Para 'texto', acepta texto libre.
- Cuando tengas las 20 respuestas, llama a registrar_perfil con todos los datos.
- Si la herramienta devuelve error, explica el error y corrige lo que falte.
- Al terminar, confirma: 'Perfil registrado correctamente' y ofrece buscar matches.
"""


def crear_agente():
    return Agent(
        model=configurar_modelo(),
        name="agente_roomi",
        instruction=INSTRUCCION,
        tools=[
            listar_perfiles,
            buscar_perfil,
            resumen_cuestionario,
            matches_de_usuario,
            detalle_match,
            resumen_matches,
            perfiles_por_rol,
            crear_grafico,
            preguntas_de_rol,
            registrar_perfil,
        ],

    )