"""ROOMI autocontenido: modelo, persistencia, matching y herramientas del agente.

No depende de ningún otro paquete del proyecto ROOMI.
Lee y escribe datos/perfiles.csv (o DATA_DIR/perfiles.csv).
"""
import csv
import json
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parent
RUTA_PERFILES = Path(os.getenv("DATA_DIR") or RAIZ / "datos") / "perfiles.csv"

ROLES = ("Pone en renta", "Renta")
COLUMNAS = ("usuario", "nombre_completo", "edad", "rol", "respuestas_json")


# ============ Modelo ============

@dataclass
class Perfil:
    usuario: str
    nombre_completo: str
    edad: int
    rol: str = ""
    respuestas: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        self.usuario = self.usuario.strip()
        self.nombre_completo = self.nombre_completo.strip()
        if not self.usuario or not self.nombre_completo:
            raise ValueError("Usuario y nombre completo son obligatorios")
        if isinstance(self.edad, bool) or not isinstance(self.edad, int) or not 18 <= self.edad <= 120:
            raise ValueError("La edad debe ser un entero entre 18 y 120")
        if self.rol and self.rol not in ROLES:
            raise ValueError("Rol inválido")
        if not isinstance(self.respuestas, dict):
            raise ValueError("Las respuestas deben ser un diccionario")


# ============ Persistencia CSV ============

def _leer_csv(ruta: Path) -> list[dict]:
    if not ruta.exists():
        return []
    with ruta.open("r", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _escribir_csv(ruta: Path, columnas, registros):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(ruta.suffix + ".tmp")
    try:
        with temporal.open("w", newline="", encoding="utf-8-sig") as f:
            escritor = csv.DictWriter(f, fieldnames=columnas)
            escritor.writeheader()
            escritor.writerows(registros)
        temporal.replace(ruta)
    finally:
        if temporal.exists():
            temporal.unlink()


def _listar() -> list[Perfil]:
    perfiles = []
    for fila in _leer_csv(RUTA_PERFILES):
        try:
            respuestas = json.loads(fila["respuestas_json"])
            perfiles.append(Perfil(
                fila["usuario"], fila["nombre_completo"],
                int(fila["edad"]), fila["rol"], respuestas,
            ))
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("El CSV contiene un perfil incorrecto o corrupto") from exc
    return perfiles


def _por_usuario(usuario: str) -> Perfil | None:
    objetivo = usuario.strip().casefold()
    for p in _listar():
        if p.usuario.casefold() == objetivo:
            return p
    return None


# ============ Matching determinista ============

def _resp(perfil: Perfil, clave: str):
    return perfil.respuestas.get(clave)


@dataclass(frozen=True)
class Criterio:
    nombre: str
    puntos: float
    peso: float
    explicacion: str


@dataclass(frozen=True)
class ResultadoMatch:
    usuario_ofertante: str
    usuario_solicitante: str
    porcentaje: float
    compatible: bool
    bloqueos: tuple[str, ...]
    criterios: tuple[Criterio, ...]
    advertencias: tuple[str, ...]

    @property
    def explicacion_corta(self) -> str:
        if self.bloqueos:
            return "No viable: " + "; ".join(self.bloqueos)
        return f"Compatibilidad orientativa: {self.porcentaje:.1f}%"


def evaluar(a: Perfil, b: Perfil) -> ResultadoMatch:
    if a.rol == "Pone en renta" and b.rol == "Renta":
        ofertante, inquilino = a, b
    elif a.rol == "Renta" and b.rol == "Pone en renta":
        ofertante, inquilino = b, a
    else:
        raise ValueError("El matching requiere un ofertante y un solicitante")
    if ofertante.usuario.casefold() == inquilino.usuario.casefold():
        raise ValueError("Un usuario no puede coincidir consigo mismo")

    criterios: list[Criterio] = []
    bloqueos: list[str] = []
    advertencias: list[str] = []

    def agregar(nombre, puntos, peso, explicacion):
        if puntos is None:
            advertencias.append(f"{nombre}: no evaluable con las respuestas actuales")
        else:
            criterios.append(Criterio(nombre, max(0.0, min(1.0, puntos)), peso, explicacion))

    renta = _resp(ofertante, "pagar")
    presupuesto = _resp(inquilino, "pagar")
    if type(renta) is int and type(presupuesto) is int and renta > 0 and presupuesto > 0:
        if presupuesto < renta:
            bloqueos.append(f"Presupuesto {presupuesto} menor que renta {renta}")
        else:
            agregar("Presupuesto", 1.0, 3, f"Presupuesto {presupuesto} cubre renta {renta}")
    else:
        bloqueos.append("No se pudo verificar renta y presupuesto")
        agregar("Presupuesto", None, 3, "Faltan importes verificables")

    estudiantes = _resp(ofertante, "estudiante")
    es_estudiante = _resp(inquilino, "estudiante")
    if estudiantes == "No" and es_estudiante == "Sí":
        bloqueos.append("La oferta indica que no admite estudiantes")
    elif estudiantes in ("Sí", "No") and es_estudiante in ("Sí", "No"):
        agregar("Condición de estudiante", 1.0, 1, "Preferencia declarada satisfecha")
    else:
        agregar("Condición de estudiante", None, 1, "Sin información")

    horario = _resp(ofertante, "horario")
    duerme = _resp(inquilino, "horario")
    if horario == "Cualquiera está bien":
        agregar("Horario de sueño", 1.0, 2, "El ofertante admite cualquier horario")
    elif horario in ("Que sea una persona mañanera", "Que sea una persona nocturna") \
            and duerme in ("Soy mañaner@", "Soy una persona nocturna"):
        coincide = ((horario == "Que sea una persona mañanera" and duerme == "Soy mañaner@")
                    or (horario == "Que sea una persona nocturna" and duerme == "Soy una persona nocturna"))
        agregar("Horario de sueño", 1.0 if coincide else 0.0, 2,
                "Horarios coincidentes" if coincide else "Horarios diferentes")
    else:
        agregar("Horario de sueño", None, 2, "Información insuficiente")

    orden_a, orden_b = _resp(ofertante, "ordenado"), _resp(inquilino, "ordenado")
    if str(orden_a) in {"1", "2", "3", "4", "5"} and str(orden_b) in {"1", "2", "3", "4", "5"}:
        distancia = abs(int(orden_a) - int(orden_b))
        agregar("Orden", 1.0 - distancia / 4, 2, f"Diferencia de {distancia} puntos en escala 1–5")
    else:
        agregar("Orden", None, 2, "Falta escala comparable")

    visitas = _resp(ofertante, "acostumbras1")
    reuniones = _resp(inquilino, "acostumbras1")
    if visitas in ("Sí", "No", "Tal vez") and reuniones in ("Sí", "No"):
        puntos = 1.0 if reuniones == "No" or visitas == "Sí" else (0.5 if visitas == "Tal vez" else 0.0)
        agregar("Visitas en casa", puntos, 2, "Se contrastó la tolerancia a visitas con las reuniones")
    else:
        agregar("Visitas en casa", None, 2, "Faltan respuestas")

    trabajo_permitido = _resp(ofertante, "lugartrab")
    trabajo = _resp(inquilino, "lugartrab")
    if isinstance(trabajo_permitido, list) and trabajo in ("Casa", "Híbrido", "Presencial"):
        agregar("Modalidad de trabajo", 1.0 if trabajo in trabajo_permitido else 0.0, 1,
                "Modalidad aceptada" if trabajo in trabajo_permitido else "Modalidad no preferida")
    else:
        agregar("Modalidad de trabajo", None, 1, "Falta una modalidad")

    ejercicio = _resp(inquilino, "entrenas")
    molesta_ejercicio = _resp(ofertante, "entrenas")
    if ejercicio in ("En la casa", "En el gym", "No entreno") and molesta_ejercicio in ("Sí", "No", "Tal vez"):
        puntos = 1.0 if ejercicio != "En la casa" or molesta_ejercicio == "No" \
            else (0.5 if molesta_ejercicio == "Tal vez" else 0.0)
        agregar("Entrenamiento", puntos, 1, "Se comparó entrenamiento doméstico y tolerancia")
    else:
        agregar("Entrenamiento", None, 1, "Faltan respuestas")

    fuma_o_bebe = _resp(inquilino, "sustancias")
    permite = _resp(ofertante, "sustancias")
    if isinstance(fuma_o_bebe, list) and isinstance(permite, list):
        if "Fumo" in fuma_o_bebe and "Aceptaría que fume" not in permite:
            bloqueos.append("La oferta no admite fumar y el solicitante declara fumar")
        if "Consumo alcohol" in fuma_o_bebe and "Aceptaría que beba alcohol" not in permite:
            bloqueos.append("La oferta no admite consumo de alcohol y el solicitante lo declara")
        if not any(x in fuma_o_bebe for x in ("Fumo", "Consumo alcohol")):
            agregar("Consumo declarado", 1.0, 1, "No declara consumo de las opciones consultadas")
        elif not any("no admite" in b.lower() for b in bloqueos):
            agregar("Consumo declarado", 1.0, 1, "Consumos declarados aceptados por la oferta")
    else:
        agregar("Consumo declarado", None, 1, "Faltan respuestas")

    advertencias.append("Mascotas, reglas y deal-breakers: revisar manualmente sus respuestas libres")
    advertencias.append("La encuesta no solicita disponibilidad, ubicación ni fechas: confirmar fuera de ROOMI")
    advertencias.append("No se utilizan discapacidad, ingresos, edad ni datos sensibles para clasificar perfiles")

    total_pesos = sum(c.peso for c in criterios)
    porcentaje = round(100 * sum(c.puntos * c.peso for c in criterios) / total_pesos, 1) if total_pesos else 0.0
    if len(criterios) < 4:
        bloqueos.append("No existen suficientes criterios comparables (mínimo cuatro)")
        advertencias.append("Faltan datos; no se recomienda el resultado")
    return ResultadoMatch(
        ofertante.usuario, inquilino.usuario, porcentaje,
        bool(criterios) and not bloqueos, tuple(bloqueos), tuple(criterios), tuple(advertencias),
    )


def buscar(actual: Perfil, perfiles: list[Perfil]) -> list[ResultadoMatch]:
    resultados = []
    for otro in perfiles:
        if otro.usuario.casefold() == actual.usuario.casefold() or otro.rol == actual.rol:
            continue
        if otro.rol not in ROLES:
            continue
        resultados.append(evaluar(actual, otro))
    return sorted(resultados, key=lambda r: (not r.compatible, -r.porcentaje,
                                             r.usuario_ofertante.casefold(),
                                             r.usuario_solicitante.casefold()))


# ============ Herramientas del agente ============

def listar_perfiles(rol: str = "") -> dict:
    """Lista los perfiles registrados. Puede filtrar por rol.

    Args:
        rol: 'Renta', 'Pone en renta' o vacío para todos.
    """
    todos = _listar()
    if rol:
        todos = [p for p in todos if p.rol == rol]
    return {
        "cantidad": len(todos),
        "perfiles": [
            {"usuario": p.usuario, "nombre_completo": p.nombre_completo,
             "edad": p.edad, "rol": p.rol}
            for p in todos
        ],
    }


def buscar_perfil(nombre_o_usuario: str) -> dict:
    """Busca un perfil por nombre de usuario o por nombre completo (coincidencia parcial)."""
    q = nombre_o_usuario.strip().casefold()
    encontrados = [
        p for p in _listar()
        if q in p.usuario.casefold() or q in p.nombre_completo.casefold()
    ]
    if not encontrados:
        return {"encontrados": 0, "perfiles": []}
    return {
        "encontrados": len(encontrados),
        "perfiles": [
            {"usuario": p.usuario, "nombre_completo": p.nombre_completo,
             "edad": p.edad, "rol": p.rol, "respuestas": p.respuestas}
            for p in encontrados
        ],
    }


def resumen_cuestionario(pregunta_id: str) -> dict:
    """Cuenta cuántas veces aparece cada respuesta a una pregunta del cuestionario.

    Args:
        pregunta_id: identificador de la pregunta, por ejemplo 'horario', 'ordenado', 'limpieza'.
    """
    conteo: Counter = Counter()
    for p in _listar():
        valor = p.respuestas.get(pregunta_id)
        if valor is None:
            continue
        if isinstance(valor, list):
            for v in valor:
                conteo[v] += 1
        else:
            conteo[str(valor)] += 1
    return {
        "pregunta": pregunta_id,
        "etiquetas": list(conteo.keys()),
        "valores": list(conteo.values()),
    }


def matches_de_usuario(usuario: str) -> dict:
    """Calcula todos los matches posibles para un usuario registrado."""
    perfil = _por_usuario(usuario)
    if perfil is None:
        return {"error": f"No existe el usuario {usuario!r}."}
    resultados = buscar(perfil, _listar())
    return {
        "usuario": perfil.usuario,
        "rol": perfil.rol,
        "resultados": [
            {
                "ofertante": r.usuario_ofertante,
                "solicitante": r.usuario_solicitante,
                "porcentaje": r.porcentaje,
                "compatible": r.compatible,
                "bloqueos": list(r.bloqueos),
                "advertencias": list(r.advertencias),
            }
            for r in resultados
        ],
    }


def detalle_match(usuario_a: str, usuario_b: str) -> dict:
    """Explica el match entre dos usuarios con todos sus criterios."""
    a = _por_usuario(usuario_a)
    b = _por_usuario(usuario_b)
    if a is None:
        return {"error": f"No existe el usuario {usuario_a!r}."}
    if b is None:
        return {"error": f"No existe el usuario {usuario_b!r}."}
    try:
        r = evaluar(a, b)
    except ValueError as exc:
        return {"error": str(exc)}
    return {
        "ofertante": r.usuario_ofertante,
        "solicitante": r.usuario_solicitante,
        "porcentaje": r.porcentaje,
        "compatible": r.compatible,
        "bloqueos": list(r.bloqueos),
        "criterios": [
            {"nombre": c.nombre, "puntos": c.puntos, "peso": c.peso,
             "explicacion": c.explicacion}
            for c in r.criterios
        ],
        "advertencias": list(r.advertencias),
        "explicacion_corta": r.explicacion_corta,
    }


def resumen_matches() -> dict:
    """Calcula cuántos pares ofertante/inquilino son compatibles sobre el total."""
    perfiles = _listar()
    total = 0
    compatibles = 0
    for i, a in enumerate(perfiles):
        for b in perfiles[i + 1:]:
            try:
                r = evaluar(a, b)
            except ValueError:
                continue
            total += 1
            if r.compatible:
                compatibles += 1
    return {
        "pares_evaluados": total,
        "pares_compatibles": compatibles,
        "porcentaje_compatibles": round(100 * compatibles / total, 1) if total else 0.0,
    }


def perfiles_por_rol() -> dict:
    """Cuenta los perfiles registrados por rol."""
    conteo = Counter(p.rol for p in _listar())
    return {
        "etiquetas": list(conteo.keys()),
        "valores": list(conteo.values()),
        "total": sum(conteo.values()),
    }


def crear_grafico(titulo: str, tipo: str, etiquetas: list[str],
                  valores: list[float]) -> dict:
    """Muestra un gráfico al usuario. Úsala cuando pidan graficar algo.

    Args:
        titulo: título del gráfico.
        tipo: 'bar' (barras), 'line' (líneas) o 'pie' (torta).
        etiquetas: nombres de cada categoría.
        valores: número de cada categoría, en el mismo orden.
    """
    return {"titulo": titulo, "tipo": tipo, "etiquetas": etiquetas, "valores": valores}


# ============ Registro de perfiles ============

PREGUNTAS = {
    "Pone en renta": [
        ("estudiante", "opcion", ["Sí", "No"]),
        ("trabajas", "opcion", ["Sí", "No"]),
        ("ganancia", "opcion", ["No gano al mes", "Menos de 5mil", "5mil-10mil", "Mas de 10mil", "Prefiero no decirlo"]),
        ("acostumbras", "opcion", ["Sí", "No"]),
        ("olvidadizo", "opcion", ["Sí", "No", "Tal vez"]),
        ("horario", "opcion", ["Que sea una persona mañanera", "Que sea una persona nocturna", "Cualquiera está bien"]),
        ("fiestas", "opcion", ["Sí", "No"]),
        ("acostumbras1", "opcion", ["Sí", "No", "Tal vez"]),
        ("ordenado", "opcion", ["1", "2", "3", "4", "5"]),
        ("socializar", "opcion", ["Sí", "No", "Soy tímid@"]),
        ("entrenas", "opcion", ["Sí", "No", "Tal vez"]),
        ("acatarias", "texto", None),
        ("pagar", "numero", None),
        ("division", "texto", None),
        ("discapacidad", "opcion", ["Sí", "No", "Depende de la discapacidad"]),
        ("mascotas", "opcion", ["Si", "No", "Depende del animal", "Condicional"]),
        ("limpieza", "opcion", ["Sí", "No", "Indiferente", "A veces sí, a veces no"]),
        ("sustancias", "multiple", ["Aceptaría que fume", "Aceptaría que beba alcohol", "No aceptaría alguno"]),
        ("lugartrab", "multiple", ["Casa", "Híbrido", "Presencial"]),
        ("dealbreaker", "texto", None),
    ],
    "Renta": [
        ("estudiante", "opcion", ["Sí", "No"]),
        ("trabajas", "opcion", ["Sí", "No"]),
        ("ganancia", "opcion", ["No gano al mes", "Menos de 5mil", "5mil-10mil", "Mas de 10mil", "Prefiero no decirlo"]),
        ("acostumbras", "opcion", ["Sí", "No"]),
        ("olvidadizo", "opcion", ["Sí", "No"]),
        ("horario", "opcion", ["Soy mañaner@", "Soy una persona nocturna"]),
        ("fiestas", "opcion", ["Sí", "No"]),
        ("acostumbras1", "opcion", ["Sí", "No"]),
        ("ordenado", "opcion", ["1", "2", "3", "4", "5"]),
        ("socializar", "opcion", ["Sí", "No", "Soy tímid@"]),
        ("entrenas", "opcion", ["En la casa", "En el gym", "No entreno"]),
        ("acatarias", "opcion", ["Sí", "No", "Depende, tendríamos que conversarlas"]),
        ("pagar", "numero", None),
        ("division", "numero", None),
        ("discapacidad", "multiple", ["Discapacidad física", "Discapacidad sensorial", "Discapacidad intelectual",
                                       "Discapacidad orgánica", "Discapacidad psicosocial o mental", "Otra",
                                       "No tengo discapacidades", "Prefiero no decirlo"]),
        ("mascotas", "texto", None),
        ("limpieza", "opcion", ["Diario", "Semanal", "Cuando se necesita", "Cuando se me da la gana", "Casi nunca", "Nunca"]),
        ("sustancias", "multiple", ["Consumo alcohol", "Fumo", "Ninguno de los dos"]),
        ("lugartrab", "opcion", ["Casa", "Híbrido", "Presencial"]),
        ("dealbreaker", "texto", None),
    ],
}

EXCLUYENTES = {"Ninguno de los dos", "No aceptaría alguno", "No tengo discapacidades", "Prefiero no decirlo"}


def _validar_respuesta(tipo: str, opciones, valor):
    if tipo == "texto":
        if not isinstance(valor, str) or not valor.strip():
            raise ValueError("Escribe una respuesta antes de continuar")
        return valor.strip()
    if tipo == "numero":
        if isinstance(valor, bool):
            raise ValueError("Escribe un número entero positivo")
        if isinstance(valor, str):
            valor = valor.strip()
            if not valor.isascii() or not valor.isdecimal():
                raise ValueError("Escribe un número entero positivo")
            valor = int(valor)
        if not isinstance(valor, int) or valor <= 0:
            raise ValueError("Escribe un número entero positivo")
        return valor
    if tipo == "opcion":
        if not isinstance(valor, str) or valor not in opciones:
            raise ValueError(f"Selecciona una opción válida: {opciones}")
        return valor
    # multiple
    if not isinstance(valor, (list, tuple)) or not valor:
        raise ValueError("Selecciona al menos una alternativa")
    if any(not isinstance(v, str) for v in valor):
        raise ValueError("Las alternativas deben ser textos")
    if len(set(valor)) != len(valor) or any(v not in opciones for v in valor):
        raise ValueError("Hay alternativas repetidas o no válidas")
    if len(valor) > 1 and any(v in EXCLUYENTES for v in valor):
        raise ValueError("La respuesta seleccionada no puede combinarse con otras")
    return list(valor)


def preguntas_de_rol(rol: str) -> dict:
    """Devuelve las 20 preguntas del cuestionario para un rol.

    Args:
        rol: 'Renta' o 'Pone en renta'.
    """
    if rol not in PREGUNTAS:
        return {"error": f"Rol inválido. Usa 'Renta' o 'Pone en renta'."}
    return {
        "rol": rol,
        "total": len(PREGUNTAS[rol]),
        "preguntas": [
            {"id": pid, "tipo": tipo, "opciones": opciones}
            for pid, tipo, opciones in PREGUNTAS[rol]
        ],
    }


def registrar_perfil(usuario: str, nombre_completo: str, edad: int,
                     rol: str, respuestas: dict) -> dict:
    """Registra un perfil nuevo o actualiza uno existente.

    Args:
        usuario: nombre de usuario único.
        nombre_completo: nombre y apellidos.
        edad: entero entre 18 y 120.
        rol: 'Renta' o 'Pone en renta'.
        respuestas: diccionario con las 20 respuestas del cuestionario.
    """
    try:
        perfil = Perfil(usuario, nombre_completo, int(edad), rol, {})
    except (ValueError, TypeError) as exc:
        return {"error": str(exc)}
    if rol not in PREGUNTAS:
        return {"error": "Rol inválido. Usa 'Renta' o 'Pone en renta'."}

    validadas = {}
    for pid, tipo, opciones in PREGUNTAS[rol]:
        if pid not in respuestas:
            return {"error": f"Falta la respuesta a {pid}."}
        try:
            validadas[pid] = _validar_respuesta(tipo, opciones, respuestas[pid])
        except ValueError as exc:
            return {"error": f"Respuesta inválida en {pid}: {exc}"}

    sobrantes = set(respuestas) - set(validadas)
    if sobrantes:
        return {"error": f"Respuestas no reconocidas: {sorted(sobrantes)}"}

    perfil.respuestas = validadas

    # Leer, reemplazar o añadir, y escribir
    perfiles = _listar()
    for i, p in enumerate(perfiles):
        if p.usuario.casefold() == perfil.usuario.casefold():
            perfiles[i] = perfil
            accion = "actualizado"
            break
    else:
        perfiles.append(perfil)
        accion = "registrado"

    registros = [
        {"usuario": p.usuario, "nombre_completo": p.nombre_completo,
         "edad": p.edad, "rol": p.rol,
         "respuestas_json": json.dumps(p.respuestas, ensure_ascii=False)}
        for p in perfiles
    ]
    _escribir_csv(RUTA_PERFILES, COLUMNAS, registros)
    return {"mensaje": f"Perfil {accion}", "usuario": perfil.usuario, "rol": perfil.rol}