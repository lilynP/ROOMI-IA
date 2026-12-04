"""Servidor FastAPI del agente ROOMI (autocontenido)."""
import logging
import os
import secrets
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Annotated
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

RAIZ = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(RAIZ, ".env"))

seguridad = HTTPBasic(auto_error=False)
APP_NAME = "agente_roomi"


def acceso(credenciales: Annotated[HTTPBasicCredentials | None, Depends(seguridad)]):
    clave = os.getenv("APP_PASSWORD")
    if not clave:
        if os.getenv("RENDER"):
            raise HTTPException(503, "Configura APP_PASSWORD en Render.")
        return
    if (not credenciales or credenciales.username != "admin"
            or not secrets.compare_digest(credenciales.password.encode(), clave.encode())):
        raise HTTPException(
            401, "Se requiere acceso al agente.",
            headers={"WWW-Authenticate": 'Basic realm="ROOMI"'},
        )


@asynccontextmanager
async def ciclo(app):
    yield


app = FastAPI(lifespan=ciclo, docs_url=None, redoc_url=None, openapi_url=None)


@lru_cache(maxsize=1)
def obtener_ejecutor():
    from google.adk.runners import InMemoryRunner
    from agente import crear_agente
    return InMemoryRunner(agent=crear_agente(), app_name=APP_NAME)


@app.get("/healthz")
def salud():
    return {"status": "ok"}


@app.get("/vendor/chart.umd.js", dependencies=[Depends(acceso)])
def biblioteca_graficos():
    return FileResponse(
        os.path.join(RAIZ, "static/vendor/chart.umd.js"),
        media_type="application/javascript",
    )


@app.get("/", dependencies=[Depends(acceso)])
def mostrar_pagina():
    return FileResponse(
        os.path.join(RAIZ, "static/index.html"),
        headers={"Cache-Control": "no-store"},
    )


class Pregunta(BaseModel):
    texto: str = Field(min_length=1, max_length=3000)


@app.post("/chat", dependencies=[Depends(acceso)])
async def chat(pregunta: Pregunta, request: Request, response: Response):
    texto = pregunta.texto.strip()
    if not texto:
        raise HTTPException(422, "Escribe una pregunta.")

    try:
        ejecutor = obtener_ejecutor()
    except ValueError as error:
        logging.warning("Configuración del agente inválida (%s).", type(error).__name__)
        raise HTTPException(503, "Revisa PROVEEDOR y la clave API.") from None
    except ImportError:
        raise HTTPException(503, "Revisa la instalación de dependencias.") from None

    from google.genai import types
    servicio = ejecutor.session_service

    token = request.cookies.get("roomi_chat", "")
    sesion = None
    if len(token) == 32 and token.isalnum():
        sesion = await servicio.get_session(
            app_name=APP_NAME, user_id=token, session_id=token
        )
    if sesion is None:
        token = uuid4().hex
        await servicio.create_session(
            app_name=APP_NAME, user_id=token, session_id=token
        )
        response.set_cookie(
            "roomi_chat", token, httponly=True, samesite="strict",
            secure=bool(os.getenv("RENDER")) or request.url.scheme == "https",
        )

    respuesta, grafico = "", None
    mensaje = types.Content(role="user", parts=[types.Part(text=texto)])
    try:
        async for evento in ejecutor.run_async(
            user_id=token, session_id=token, new_message=mensaje
        ):
            for resultado in evento.get_function_responses():
                if resultado.name == "crear_grafico":
                    grafico = resultado.response
            if evento.is_final_response() and evento.content:
                partes = evento.content.parts or []
                ultimo = " ".join(
                    p.text for p in partes
                    if p.text and not getattr(p, "thought", False)
                )
                if ultimo:
                    respuesta = ultimo
    except Exception as error:
        codigo = getattr(error, "status_code", None) or getattr(error, "code", None)
        logging.warning(
            "Fallo de la consulta (%s, código %s).",
            type(error).__name__,
            codigo if isinstance(codigo, int) else "-",
        )
        if str(codigo) == "429":
            raise HTTPException(429, "El proveedor alcanzó su cuota.") from None
        raise HTTPException(502, "La consulta falló. Revisa el modelo y la clave.") from None

    if not respuesta and not grafico:
        raise HTTPException(502, "El proveedor terminó sin una respuesta visible.")
    return {"respuesta": respuesta or "Aquí tienes el gráfico.", "grafico": grafico}