"""Ventana principal del Bloqueador (hecha con tkinter, que viene incluido con Python)."""
from __future__ import annotations

import copy
import math
import os
import time
import tkinter as tk
import traceback
from dataclasses import replace
from datetime import date, datetime, timedelta
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import autoinicio, direccion, pausa, procesos
from .config import (DIAS, ERROR_NOMBRE_PERFIL, HORARIO, MAX_APERTURAS, MAX_GRUPO, MAX_MINUTOS_LIMITE, PARTES,
                     POMODORO, RANGOS_PAUSA, RANGOS_POMODORO, SESION, SITIOS_RAPIDOS, AjustesCuenta, AjustesPausa,
                     Almacen, Config, Estado, Horario, Limite, Perfil, Pomodoro, afloja, afloja_pausa, es_finde,
                     mismo_perfil, nombre_objetivo, normalizar_hora, objetivo, orden_limite, perfil_en_uso,
                     registrar_error, unir)
from .cuenta import (NOMBRES_POSICION, NOMBRES_TAMANO, CuentaFlotante, lineas_cuenta, lineas_temporizadores,
                     texto_restante)
from .motor import Motor
from .uso import Dia, Uso

HORAS = [f"{h:02d}:{m:02d}" for h in range(24) for m in (0, 30)]
LIBRE = ("#E7F4EA", "#1E6B34")        # (fondo, texto)
BLOQUEADO = ("#FBE9E7", "#B3261E")
AVISO = ("#FFF4E5", "#8A4B00")
GRIS = "#6B6B6B"
BARRA = "#3A6EA5"     # barras del historial (en rojo, los días que cortaron la racha)
INTERVALO_MS = 1000
VISTA_PREVIA_S = 4   # cuánto se ve la cuenta regresiva al cambiar su tamaño o su posición
HISTORIAL_S = 5      # cada cuánto se actualiza la pestaña Historial mientras está a la vista
MAX_MINUTOS_SESION = 24 * 60
SIN_PAUSA = "Con este horario el bloqueo no terminaría nunca: deja al menos un rato libre en la semana."
AYUDA_SIN_FIN = ("Tus horarios cubren toda la semana sin pausa. Quita alguno en la pestaña "
                 "Horarios para que el bloqueo pueda terminar.")
ERROR_TIEMPO = ("Elige entre 0 minutos (bloqueado todo el día) y 23 horas y 59 minutos por día "
                "(los minutos van de 0 a 59).")
ERROR_APERTURAS = f"Las aperturas por día van de 1 a {MAX_APERTURAS}."
ORIGENES = {SESION: "Sesión de concentración", HORARIO: "Horario programado", POMODORO: "Pomodoro"}
ERROR_POMODORO = ("Revisa los valores: enfoque de 5 a 180 minutos, descansos de 1 a 60 minutos "
                  "y de 1 a 12 ciclos.")
ERROR_PAUSA = "Elige de 1 a 10 pausas por día, de 1 a 15 minutos cada una."
COMO_FUNCIONA = (
    "•  Los sitios se bloquean en todos los navegadores usando el archivo hosts de Windows. Las partes "
    "de un sitio (YouTube Shorts, Reels) y las direcciones con ruta, cerrando la pestaña: se reconocen "
    "por la dirección de la pestaña activa, que no se guarda.\n\n"
    "•  Las aplicaciones bloqueadas se cierran en cuanto se abren.\n\n"
    "•  Tus listas están en perfiles. La sesión, cada horario y el Pomodoro bloquean un perfil; si hay "
    "varios activos, se bloquea todo lo de esos perfiles.\n\n"
    "•  Durante un bloqueo puedes agregar sitios, apps, horarios o perfiles, pero no quitar nada de un "
    "perfil en uso, ni borrarlo, ni cerrar el programa.\n\n"
    "•  Con un límite diario, la app o el sitio se bloquea al acabarse su tiempo o sus aperturas, hasta "
    "las 00:00 (con 0 minutos, todo el día). Mientras tanto el programa tampoco se puede cerrar.\n\n"
    "•  El Pomodoro alterna enfoques (bloquean su perfil) y descansos. Un enfoque no se puede parar; un "
    "descanso, sí.\n\n"
    "•  La pausa consciente deja usar un rato algo que bloquea una sesión, un horario o un límite (no el "
    "enfoque del Pomodoro), después de esperar 30 segundos y escribir una frase.\n\n"
    "•  El historial solo mide lo que está en tus listas o en algún límite, y guarda 8 semanas.\n\n"
    "•  Si una página ya estaba abierta, puede tardar un poco en bloquearse: recárgala.")


def cuando(momento: datetime, ahora: datetime) -> str:
    """'hoy a las 15:30', 'mañana a las 07:00' o 'el Lun 24/11 a las 09:00'."""
    dias = (momento.date() - ahora.date()).days
    if dias == 0:
        return f"hoy a las {momento:%H:%M}"
    if dias == 1:
        return f"mañana a las {momento:%H:%M}"
    return f"el {DIAS[momento.weekday()]} {momento:%d/%m} a las {momento:%H:%M}"


def hasta_texto(estado: Estado, ahora: datetime) -> str:
    """Hasta cuándo dura el bloqueo: 'hasta hoy a las 15:30', o 'sin fin' si es permanente."""
    if estado.permanente or estado.hasta is None:
        return "sin fin"
    return f"hasta {cuando(estado.hasta, ahora)}"


def duracion(delta: timedelta) -> str:
    s = max(0, int(delta.total_seconds()))
    h, resto = divmod(s, 3600)
    m, s = divmod(resto, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min {s:02d} s"


def plural(n: int, singular: str, varios: str) -> str:
    return f"{n} {singular if n == 1 else varios}"


def texto_minutos(total: int) -> str:
    """'2 horas y 30 minutos', '1 hora' o '45 minutos'."""
    h, m = divmod(total, 60)
    partes = [plural(h, "hora", "horas")] if h else []
    if m or not h:
        partes.append(plural(m, "minuto", "minutos"))
    return " y ".join(partes)


def minutos_corto(total: int) -> str:
    """'45 min', '2 h' o '1 h 30 min'."""
    h, m = divmod(total, 60)
    if not h:
        return f"{m} min"
    return f"{h} h {m} min" if m else f"{h} h"


def minutos_elegidos(horas: str, minutos: str, maximo: int = MAX_MINUTOS_SESION, minimo: int = 1) -> int | None:
    """Minutos con lo escrito en las casillas de horas y minutos (vacía cuenta como 0).
    None si no vale: los minutos van de 0 a 59 y el total, de `minimo` a `maximo`."""
    try:
        h = int(horas.strip() or 0)
        m = int(minutos.strip() or 0)
    except ValueError:
        return None
    if not (0 <= h <= 24 and 0 <= m <= 59):
        return None
    total = h * 60 + m
    return total if minimo <= total <= maximo else None


def aperturas_elegidas(texto: str) -> int | None:
    """Las aperturas por día escritas en la casilla (de 1 a 999), o None si no vale."""
    try:
        n = int(texto.strip())
    except ValueError:
        return None
    return n if 1 <= n <= MAX_APERTURAS else None


def tiempo_corto(segundos: float) -> str:
    """'0 min', '< 1 min', '45 min' o '1 h 30 min' (para el historial)."""
    if 0 < segundos < 60:
        return "< 1 min"
    return minutos_corto(int(segundos // 60))


def texto_aperturas(usadas: int, tope: int) -> str:
    """'3 de 10 aperturas' o '1 de 1 apertura'."""
    return f"{usadas} de {tope} {'apertura' if tope == 1 else 'aperturas'}"


def tope_texto(minutos: int | None, aperturas: int | None) -> str:
    """'30 min', '10 aperturas' o '1 h y 10 aperturas'."""
    partes = [minutos_corto(minutos)] if minutos is not None else []
    if aperturas is not None:
        partes.append(plural(aperturas, "apertura", "aperturas"))
    return " y ".join(partes)


def valor_limite(limite: Limite, hoy: date) -> str:
    """El tope de hoy: '30 min por día', o si el finde es distinto, '30 min de lun a vie (1 h el finde)'
    (o al revés, si hoy es sábado o domingo)."""
    texto = tope_texto(limite.minutos_del_dia(hoy), limite.aperturas_del_dia(hoy))
    if not limite.distinto_finde():
        return f"{texto} por día"
    # Otro día del otro tipo: el sábado que viene, o el lunes que viene.
    otro = hoy + timedelta(days=(7 - hoy.weekday()) if es_finde(hoy) else (5 - hoy.weekday()))
    otro_texto = tope_texto(limite.minutos_del_dia(otro), limite.aperturas_del_dia(otro))
    if es_finde(hoy):
        return f"{texto} el finde ({otro_texto} de lun a vie)"
    return f"{texto} de lun a vie ({otro_texto} el finde)"


def nombre_con_objetivos(limite: Limite) -> str:
    """'instagram.com', o en un compartido 'Redes: instagram.com, x.com'."""
    if not limite.compartido:
        return limite.nombre
    return f"{limite.nombre}: " + ", ".join(nombre_objetivo(o) for o in limite.objetivos)


def describir_limite(limite: Limite, uso: Uso) -> str:
    """'instagram.com  ·  30 min por día  ·  hoy 12 min, quedan 18 min', o con aperturas
    '…  ·  hoy 3 de 10 aperturas'. Los compartidos muestran sus objetivos."""
    hoy = uso.dia()
    texto = f"{nombre_con_objetivos(limite)}  ·  {valor_limite(limite, hoy)}  ·  "
    if limite.minutos_del_dia(hoy) == 0:
        return texto + "bloqueado todo el día"
    if uso.agotado(limite):
        return texto + "se acabó por hoy"
    partes = []
    restantes = uso.restantes(limite)
    if restantes is not None:
        partes.append(f"{minutos_corto(int(uso.usados(limite) // 60))}, "
                      f"quedan {minutos_corto(math.ceil(restantes / 60))}")
    tope = limite.aperturas_del_dia(hoy)
    if tope is not None:
        partes.append(texto_aperturas(uso.abiertas(limite), tope))
    return texto + "hoy " + ", ".join(partes)


def aviso_agotado(limite: Limite, uso: Uso) -> tuple[str, str]:
    """Título y texto del aviso cuando un límite bloquea algo."""
    hoy = uso.dia()
    minutos = limite.minutos_del_dia(hoy)
    if minutos == 0:
        return f"{limite.nombre} está bloqueado todo el día", "Su límite de hoy es de 0 minutos."
    restantes = uso.restantes(limite)
    if minutos is not None and restantes is not None and restantes <= 0:
        return (f"Se acabó el tiempo de {limite.nombre}",
                f"Usaste los {minutos_corto(minutos)} de hoy. Vuelve a estar disponible mañana.")
    tope = limite.aperturas_del_dia(hoy) or 0
    usadas = "la única apertura" if tope == 1 else f"las {tope} aperturas"
    return (f"Se acabaron las aperturas de {limite.nombre}",
            f"Usaste {usadas} de hoy. Vuelve a estar disponible mañana.")


def limite_que_bloquea(limites: list[Limite], clave: str) -> Limite | None:
    """El primero de `limites` que incluye el objetivo `clave`."""
    return next((l for l in limites if clave in l.objetivos), None)


def aviso_pestana(clave: str, agotados: list[Limite], estado: Estado, de_listas: set[str], uso: Uso,
                  ahora: datetime) -> tuple[str, str]:
    """Título y texto del aviso cuando se cierra la pestaña de `clave` ("sitio:x.com", "parte:...").
    Si lo bloquea un límite (y no la lista durante un bloqueo), explica el límite."""
    limite = limite_que_bloquea(agotados, clave)
    if limite and not (estado.activo and clave in de_listas):
        return aviso_agotado(limite, uso)
    titulo = f"{nombre_objetivo(clave)} está bloqueado"
    if estado.activo:
        return titulo, f"El bloqueo sigue {hasta_texto(estado, ahora)}."
    return titulo, "Vuelve a estar disponible mañana."


def texto_listas(perfil: Perfil) -> str:
    """'3 sitios y 1 aplicación' o, si hay partes, '3 sitios, 1 aplicación y 2 partes de sitios'."""
    partes = [plural(len(perfil.sitios), "sitio", "sitios"), plural(len(perfil.apps), "aplicación", "aplicaciones")]
    if perfil.partes:
        partes.append(plural(len(perfil.partes), "parte de un sitio", "partes de sitios"))
    return ", ".join(partes[:-1]) + " y " + partes[-1]


def texto_horario(h: Horario, cfg: Config) -> str:
    """'Lun a Vie  ·  09:00 → 17:00' y, si hay varios perfiles, '  ·  perfil Trabajo'."""
    if len(cfg.perfiles) > 1:
        return f"{h.describir()}  ·  perfil {cfg.perfil(h.perfil).nombre}"
    return h.describir()


def texto_pausas_historial(cfg: Config, uso: Uso) -> str:
    """'Pausas conscientes hoy: 1 de 3.'"""
    usadas = uso.pausas_hoy()
    if not cfg.pausa.activa and not usadas:
        return "La pausa consciente está desactivada."
    return f"Pausas conscientes hoy: {usadas} de {cfg.pausa.por_dia}."


def del_perfil(cfg: Config, nombre: str) -> str:
    """' del perfil «Trabajo»' si hay varios perfiles; con uno solo, nada (no hace falta decirlo)."""
    return f" del perfil «{cfg.perfil(nombre).nombre}»" if len(cfg.perfiles) > 1 else ""


def origen_bloqueo(estado: Estado) -> str:
    """'Sesión de concentración', 'Horario programado', 'Pomodoro' o, si son varios, 'Sesión y horario'."""
    if estado.motivo in ORIGENES:
        return ORIGENES[estado.motivo]
    return estado.motivo[:1].upper() + estado.motivo[1:]


def texto_perfiles_activos(estado: Estado) -> str:
    """'Trabajo (sesión), Principal (horario y Pomodoro)'."""
    return ", ".join(f"{nombre} ({unir(motivos)})" for nombre, motivos in estado.perfiles.items())


def texto_pomodoro(p: Pomodoro, ahora: datetime, cfg: Config | None = None) -> str:
    """Lo que dice el recuadro del Pomodoro (en una línea): sus ajustes si no está corriendo, o la
    fase y cuánto le queda ('Enfoque 2 de 4 · quedan 12:34 · no se puede parar')."""
    fase = p.fase(ahora)
    if fase is None:
        texto = (f"{plural(p.ciclos, 'enfoque', 'enfoques')} de {minutos_corto(p.enfoque)}, descansos de "
                 f"{minutos_corto(p.descanso)}")
        if p.ciclos > 4:
            texto += f" (largo: {minutos_corto(p.descanso_largo)})"
        if cfg is not None and len(cfg.perfiles) > 1:
            texto += f" · {cfg.perfil(p.perfil).nombre}"
        return texto
    queda = texto_restante((fase.fin - ahora).total_seconds())
    if fase.enfoque:
        fin = "es el último" if fase.numero == fase.ciclos else "no se puede parar"
        return f"Enfoque {fase.numero} de {fase.ciclos} · quedan {queda} · {fin}"
    nombre = "Descanso largo" if fase.largo else "Descanso"
    return f"{nombre} · quedan {queda} · después, enfoque {fase.numero + 1} de {fase.ciclos}"


def pomodoro_elegido(enfoque: str, descanso: str, descanso_largo: str, ciclos: str, perfil: str,
                     antes: Pomodoro) -> tuple[Pomodoro | None, str | None]:
    """El Pomodoro (sin empezar) con los valores del formulario, o (None, qué está mal)."""
    valores = {}
    for nombre, texto in (("enfoque", enfoque), ("descanso", descanso), ("descanso_largo", descanso_largo),
                          ("ciclos", ciclos)):
        minimo, maximo = RANGOS_POMODORO[nombre]
        try:
            n = int(texto.strip())
        except ValueError:
            return None, ERROR_POMODORO
        if not minimo <= n <= maximo:
            return None, ERROR_POMODORO
        valores[nombre] = n
    return replace(antes, inicio=None, perfil=perfil, **valores), None


def pausa_elegida(activa: bool, por_dia: str, minutos: str) -> tuple[AjustesPausa | None, str | None]:
    """Los ajustes de la pausa consciente del formulario, o (None, qué está mal)."""
    try:
        valores = {"por_dia": int(por_dia.strip()), "minutos": int(minutos.strip())}
    except ValueError:
        return None, ERROR_PAUSA
    if any(not RANGOS_PAUSA[k][0] <= v <= RANGOS_PAUSA[k][1] for k, v in valores.items()):
        return None, ERROR_PAUSA
    return AjustesPausa(activa, **valores), None


def texto_pausas(cfg: Config, uso: Uso) -> str:
    """'Te quedan 2 de 3 pausas hoy' (o que no quedan, o que están desactivadas)."""
    if not cfg.pausa.activa:
        return "La pausa consciente está desactivada (puedes activarla en Ajustes)."
    quedan = pausa.quedan(cfg, uso)
    if quedan == 0:
        return f"Ya usaste las {plural(cfg.pausa.por_dia, 'pausa', 'pausas')} de hoy."
    return f"Te {'queda' if quedan == 1 else 'quedan'} {quedan} de {plural(cfg.pausa.por_dia, 'pausa', 'pausas')} hoy."


def no_se_puede_aflojar_pausa(cfg: Config, uso: Uso, ahora: datetime) -> str | None:
    """Por qué ahora no se puede activar la pausa ni darle más pausas o minutos, o None si se puede:
    hace falta que no haya un bloqueo activo y que hoy nada se haya agotado ni te haya bloqueado y no
    hayas usado pausas (un límite de 0 minutos que no bloqueó nada no cuenta)."""
    if cfg.estado(ahora).activo:
        return ("No puedes activar la pausa consciente ni darle más pausas o minutos mientras el bloqueo "
                "está activo. Espera a que termine.")
    if not uso.se_puede_aflojar_pausa():
        return ("Hoy ya se agotó o te bloqueó algo, o usaste una pausa: podrás activarla o darle más "
                "margen mañana. Bajarla o desactivarla sí se puede.")
    return None


def con_pausa(texto: str | None, cfg: Config, uso: Uso) -> str:
    """El texto de un aviso de bloqueo con la mención de la pausa consciente (si se puede pausar)."""
    extra = (f"Si de verdad lo necesitas: «Pausa consciente…» en el Bloqueador "
             f"({pausa.quedan(cfg, uso)} de {cfg.pausa.por_dia} hoy).")
    return f"{texto}\n{extra}" if texto else extra


def objetivo_elegido(tipo: str, texto: str) -> tuple[str | None, str | None]:
    """La clave del sitio, la parte o la app elegidos en el formulario ("sitio:instagram.com",
    "sitio:reddit.com/r/popular", "parte:youtube_shorts"), o (None, qué está mal)."""
    if tipo == "parte":
        t = texto.strip().lower()
        clave = next((c for c, nombre in PARTES.items() if t in (c, nombre.lower())), None)
        if clave is None:
            return None, f"Elige una parte de la lista: {', '.join(PARTES.values())}."
        return objetivo("parte", clave), None
    if tipo == "sitio":
        sitio = direccion.normalizar_sitio(texto)
        if not sitio:
            return None, (f"«{texto.strip()}» no parece una dirección web. "
                          "Ejemplos: instagram.com, reddit.com/r/popular")
        return objetivo("sitio", sitio), None
    nombre, error = procesos.normalizar_app(texto)
    if error or not nombre:
        return None, error or "Nombre no válido."
    return objetivo("app", nombre), None


def limite_elegido(objetivos: list[str], grupo: str, con_tiempo: bool, horas: str, minutos: str,
                   con_aperturas: bool, aperturas: str, distinto_finde: bool = False, horas_finde: str = "",
                   minutos_finde: str = "", aperturas_finde: str = "") -> tuple[Limite | None, str | None]:
    """El límite que describe el formulario, o (None, qué está mal). Los valores del finde solo
    cuentan con `distinto_finde`, y solo para lo que está marcado (tiempo o aperturas)."""
    grupo = " ".join(grupo.split())
    if not objetivos:
        return None, "Agrega al menos un sitio o una aplicación."
    if len(objetivos) > 1 and not grupo:
        return None, ("Con varios sitios o aplicaciones el límite es compartido: ponle un nombre "
                      "(por ejemplo «Redes»).")
    if len(objetivos) > 1 and len(grupo) > MAX_GRUPO:
        return None, f"El nombre del grupo puede tener hasta {MAX_GRUPO} letras."
    if not con_tiempo and not con_aperturas:
        return None, "Marca un máximo de tiempo, de aperturas o los dos."
    semana_m = finde_m = semana_a = finde_a = None
    if con_tiempo:
        semana_m = minutos_elegidos(horas, minutos, MAX_MINUTOS_LIMITE, minimo=0)
        if distinto_finde:
            finde_m = minutos_elegidos(horas_finde, minutos_finde, MAX_MINUTOS_LIMITE, minimo=0)
        if semana_m is None or (distinto_finde and finde_m is None):
            return None, ERROR_TIEMPO
    if con_aperturas:
        semana_a = aperturas_elegidas(aperturas)
        if distinto_finde:
            finde_a = aperturas_elegidas(aperturas_finde)
        if semana_a is None or (distinto_finde and finde_a is None):
            return None, ERROR_APERTURAS
    return Limite(list(objetivos), grupo if len(objetivos) > 1 else None,
                  semana_m, finde_m, semana_a, finde_a).normalizado(), None


def texto_racha(cfg: Config, uso: Uso, hoy: date) -> tuple[str, str]:
    """(racha actual, mejor racha) para el historial, o por qué todavía no hay racha."""
    if not cfg.hay_cupos():
        return ("Todavía no tienes racha",
                "Para tener una racha necesitas al menos un límite diario con tiempo o con aperturas "
                "(los de 0 minutos no cuentan).")
    racha = uso.racha(hoy)
    titulo = f"Racha: {plural(racha, 'día', 'días')} sin agotar ningún límite"
    if racha == 0:
        titulo += " (hoy se agotó alguno)"
    return titulo, f"Mejor racha: {plural(uso.mejor(hoy), 'día', 'días')}."


def etiqueta_dia(dia: date, hoy: date) -> str:
    """'Hoy' o 'Lun 24'."""
    return "Hoy" if dia == hoy else f"{DIAS[dia.weekday()]} {dia.day}"


def filas_historial(cfg: Config, uso: Uso, hoy: date) -> list[tuple[str, str, str, str]]:
    """(nombre, tiempo de hoy, promedio de 7 días, aperturas de hoy) de cada app y sitio medido y de
    cada límite compartido, lo más usado hoy primero."""
    nombres = {l.clave: f"{l.nombre} (grupo)" for l in cfg.limites if l.compartido}
    for clave in cfg.objetivos_medidos():
        nombres[clave] = nombre_objetivo(clave)
    dia = uso.dias.get(hoy.isoformat()) or Dia()
    orden = sorted(nombres.items(), key=lambda kv: (-dia.s.get(kv[0], 0.0), kv[1].lower()))
    return [(nombre, tiempo_corto(dia.s.get(clave, 0.0)), tiempo_corto(uso.promedio(clave, hoy)),
             str(dia.aperturas.get(clave, 0))) for clave, nombre in orden]


def icono(raiz: tk.Misc, tam: int = 32) -> tk.PhotoImage:
    """Dibuja un ícono de 'prohibido' (círculo rojo con barra blanca)."""
    img = tk.PhotoImage(master=raiz, width=tam, height=tam)
    c, r = (tam - 1) / 2, tam / 2 - 0.5
    for y in range(tam):
        for x in range(tam):
            if (x - c) ** 2 + (y - c) ** 2 <= r * r:
                barra = abs(y - c) <= tam * 0.1 and abs(x - c) <= r * 0.6
                img.put("#FFFFFF" if barra else BLOQUEADO[1], (x, y))
    return img


class Lista(ttk.Frame):
    """Lista con barra de desplazamiento y un texto cuando está vacía."""

    def __init__(self, padre: tk.Misc, texto_vacio: str):
        super().__init__(padre)
        self.texto_vacio = texto_vacio
        self.vacia = True
        self.lb = tk.Listbox(self, height=6, selectmode="extended", activestyle="none",
                             relief="solid", borderwidth=1, highlightthickness=0,
                             font=("Segoe UI", 10), selectbackground="#CCE4F7",
                             selectforeground="#000000")
        barra = ttk.Scrollbar(self, orient="vertical", command=self.lb.yview)
        self.lb.configure(yscrollcommand=barra.set)
        self.lb.grid(row=0, column=0, sticky="nsew")
        barra.grid(row=0, column=1, sticky="ns")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

    def mostrar(self, elementos: list[str], conservar: bool = False) -> None:
        """Muestra `elementos`. Con `conservar`, mantiene la selección y el desplazamiento."""
        seleccion = self.seleccion() if conservar else []
        arriba = self.lb.yview()[0]
        self.lb.delete(0, "end")
        self.vacia = not elementos
        if self.vacia:
            self.lb.insert("end", "  " + self.texto_vacio)
            fondo = self.lb.cget("background")
            self.lb.itemconfig(0, foreground=GRIS, selectforeground=GRIS, selectbackground=fondo)
        for e in elementos:
            self.lb.insert("end", "  " + e)
        if conservar:
            for i in seleccion:
                if i < len(elementos):
                    self.lb.selection_set(i)
            self.lb.yview_moveto(arriba)

    def seleccion(self) -> list[int]:
        return [] if self.vacia else [int(i) for i in self.lb.curselection()]


class DialogoLimite(tk.Toplevel):
    """Ventana para agregar o cambiar un límite diario: uno o varios sitios (o direcciones con ruta),
    partes de sitios y apps (con varios es compartido y lleva nombre), minutos y/o aperturas por día,
    y otros valores para el fin de semana."""

    def __init__(self, app: "App", antes: Limite | None):
        super().__init__(app)
        self.app, self.antes = app, antes
        self.objetivos: list[str] = list(antes.objetivos) if antes else []
        self.withdraw()
        self.title("Cambiar límite diario" if antes else "Agregar límite diario")
        self.transient(app)
        self.resizable(False, False)
        cuerpo = ttk.Frame(self, padding=16)
        cuerpo.pack(fill="both", expand=True)
        cuerpo.columnconfigure(0, weight=1)
        ancho = app.px(440)

        ttk.Label(cuerpo, text="Qué limitar", style="Titulo.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        tipos = ttk.Frame(cuerpo)
        tipos.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.var_tipo = tk.StringVar(value="sitio")
        for texto, valor in (("Un sitio web", "sitio"), ("Una parte de un sitio", "parte"),
                             ("Una aplicación", "app")):
            ttk.Radiobutton(tipos, text=texto, value=valor, variable=self.var_tipo,
                            command=self._cambiar_tipo).pack(side="left", padx=(0, 12))
        self.cmb = ttk.Combobox(cuerpo, postcommand=self._cargar_opciones)
        self.cmb.grid(row=2, column=0, sticky="ew", pady=(6, 0), ipady=2)
        self.cmb.bind("<Return>", lambda _e: self._agregar_objetivo())
        ttk.Button(cuerpo, text="Agregar", command=self._agregar_objetivo
                   ).grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=(6, 0))
        self.lb = tk.Listbox(cuerpo, height=4, activestyle="none", relief="solid", borderwidth=1,
                             highlightthickness=0, font=("Segoe UI", 10), selectbackground="#CCE4F7",
                             selectforeground="#000000")
        self.lb.grid(row=3, column=0, sticky="nsew", pady=(6, 0))
        ttk.Button(cuerpo, text="Quitar", command=self._quitar_objetivo
                   ).grid(row=3, column=1, sticky="new", padx=(8, 0), pady=(6, 0))
        ttk.Label(cuerpo, style="Ayuda.TLabel", justify="left", wraplength=ancho,
                  text="Con varios, el límite es compartido: suma el tiempo y las aperturas de todos. "
                       "Las partes (YouTube Shorts, Reels) y las direcciones con ruta, como "
                       "reddit.com/r/popular, solo se reconocen en el navegador."
                  ).grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))
        fila = ttk.Frame(cuerpo)
        fila.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Label(fila, text="Nombre del grupo").pack(side="left")
        self.var_grupo = tk.StringVar(value=antes.grupo if antes and antes.grupo else "")
        self.ent_grupo = ttk.Entry(fila, textvariable=self.var_grupo)
        self.ent_grupo.pack(side="left", fill="x", expand=True, padx=(8, 0))
        ttk.Separator(cuerpo).grid(row=6, column=0, columnspan=2, sticky="ew", pady=12)

        # Valores iniciales: los del límite que se cambia, o 30 minutos por día.
        minutos = antes.minutos if antes else 30
        aperturas = antes.aperturas if antes else None
        minutos_finde = antes.minutos_finde if antes and antes.minutos_finde is not None else minutos
        aperturas_finde = antes.aperturas_finde if antes and antes.aperturas_finde is not None else aperturas
        self.var_con_tiempo = tk.BooleanVar(value=minutos is not None)
        self.var_con_aperturas = tk.BooleanVar(value=aperturas is not None)
        self.var_distinto = tk.BooleanVar(value=bool(antes and antes.distinto_finde()))

        self.lbl_semana = ttk.Label(cuerpo, style="Titulo.TLabel")
        self.lbl_semana.grid(row=7, column=0, columnspan=2, sticky="w")
        semana = ttk.Frame(cuerpo)
        semana.grid(row=8, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Checkbutton(semana, text="Tiempo", variable=self.var_con_tiempo, command=self._actualizar
                        ).grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(semana, text="Aperturas", variable=self.var_con_aperturas, command=self._actualizar
                        ).grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.var_h, self.var_m, self.var_a, campos_semana = self._campos(semana, minutos, aperturas)
        ttk.Label(semana, text="0 min = bloqueado todo el día", style="Ayuda.TLabel"
                  ).grid(row=0, column=5, sticky="w", padx=(12, 0))
        ttk.Checkbutton(cuerpo, text="Distinto el fin de semana", variable=self.var_distinto,
                        command=self._actualizar).grid(row=9, column=0, columnspan=2, sticky="w", pady=(10, 0))
        self.marco_finde = ttk.Frame(cuerpo)
        self.marco_finde.grid(row=10, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(self.marco_finde, text="Sábado y domingo", style="Titulo.TLabel"
                  ).grid(row=0, column=0, columnspan=6, sticky="w", pady=(0, 4))
        self.lbl_finde_tiempo = ttk.Label(self.marco_finde, text="Tiempo")
        self.lbl_finde_tiempo.grid(row=1, column=0, sticky="w")
        self.lbl_finde_aperturas = ttk.Label(self.marco_finde, text="Aperturas")
        self.lbl_finde_aperturas.grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.var_hf, self.var_mf, self.var_af, campos_finde = self._campos(
            self.marco_finde, minutos_finde, aperturas_finde, primera_fila=1)
        self._tiempo = (campos_semana[:2], campos_finde[:2])
        self._aperturas = (campos_semana[2:], campos_finde[2:])
        for marco in (semana, self.marco_finde):
            marco.columnconfigure(0, minsize=app.px(100))

        botones = ttk.Frame(cuerpo)
        botones.grid(row=11, column=0, columnspan=2, sticky="e", pady=(16, 0))
        ttk.Button(botones, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(botones, text="Guardar", style="Accion.TButton", command=self._guardar
                   ).pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda _e: self.destroy())

        self._mostrar_objetivos()
        self._actualizar()
        self.update_idletasks()
        x = app.winfo_rootx() + (app.winfo_width() - self.winfo_reqwidth()) // 2
        y = app.winfo_rooty() + (app.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(0, x)}+{max(0, y)}")
        self.deiconify()
        self.grab_set()
        self.cmb.focus_set()

    def _campos(self, padre: ttk.Frame, minutos: int | None, aperturas: int | None, primera_fila: int = 0):
        """Casillas de horas, minutos y aperturas por día. Devuelve sus variables y sus Spinbox."""
        h, m = divmod(30 if minutos is None else minutos, 60)
        var_h, var_m = tk.StringVar(value=str(h)), tk.StringVar(value=str(m))
        var_a = tk.StringVar(value=str(10 if aperturas is None else aperturas))
        sh = ttk.Spinbox(padre, textvariable=var_h, from_=0, to=23, width=4)
        sh.grid(row=primera_fila, column=1, sticky="w")
        ttk.Label(padre, text="horas").grid(row=primera_fila, column=2, sticky="w", padx=(4, 10))
        sm = ttk.Spinbox(padre, textvariable=var_m, from_=0, to=55, increment=5, width=4)
        sm.grid(row=primera_fila, column=3, sticky="w")
        ttk.Label(padre, text="minutos").grid(row=primera_fila, column=4, sticky="w", padx=(4, 0))
        sa = ttk.Spinbox(padre, textvariable=var_a, from_=1, to=MAX_APERTURAS, width=4)
        sa.grid(row=primera_fila + 1, column=1, sticky="w", pady=(6, 0))
        ttk.Label(padre, text="por día").grid(row=primera_fila + 1, column=2, columnspan=3, sticky="w",
                                              padx=(4, 0), pady=(6, 0))
        return var_h, var_m, var_a, (sh, sm, sa)

    def _cargar_opciones(self) -> None:
        tipo = self.var_tipo.get()
        if tipo == "app":
            self.cmb["values"] = procesos.nombres_en_ejecucion()
        elif tipo == "parte":
            self.cmb["values"] = list(PARTES.values())
        else:
            self.cmb["values"] = [d for _, dominios in SITIOS_RAPIDOS for d in dominios]

    def _cambiar_tipo(self) -> None:
        """Las partes se eligen de la lista; los sitios y las apps también se pueden escribir."""
        self.cmb.set("")
        self.cmb.configure(state="readonly" if self.var_tipo.get() == "parte" else "normal")

    def _mostrar_objetivos(self) -> None:
        self.lb.delete(0, "end")
        for clave in self.objetivos:
            self.lb.insert("end", "  " + nombre_objetivo(clave))

    def _actualizar(self) -> None:
        """Habilita lo que corresponde a lo marcado y muestra u oculta los valores del finde."""
        distinto = self.var_distinto.get()
        self.lbl_semana.config(text="De lunes a viernes" if distinto else "Máximo por día")
        self.ent_grupo.state(["!disabled"] if len(self.objetivos) > 1 else ["disabled"])
        for marcado, (semana, finde) in ((self.var_con_tiempo.get(), self._tiempo),
                                         (self.var_con_aperturas.get(), self._aperturas)):
            for campo in semana + finde:
                campo.state(["!disabled"] if marcado else ["disabled"])
        if distinto:
            self.marco_finde.grid()
        else:
            self.marco_finde.grid_remove()

    def _agregar_objetivo(self) -> bool:
        """Agrega a la lista el sitio o la app escritos. False si no se pudo."""
        texto = self.cmb.get()
        if not texto.strip():
            self.cmb.focus_set()
            return True
        clave, error = objetivo_elegido(self.var_tipo.get(), texto)
        if error or not clave:
            messagebox.showwarning("No se puede agregar", error or "Nombre no válido.", parent=self)
            return False
        if clave not in self.objetivos:
            self.objetivos.append(clave)
        self.cmb.set("")
        self._mostrar_objetivos()
        self._actualizar()
        return True

    def _quitar_objetivo(self) -> None:
        quitar = {int(i) for i in self.lb.curselection()}
        self.objetivos = [o for i, o in enumerate(self.objetivos) if i not in quitar]
        self._mostrar_objetivos()
        self._actualizar()

    def _guardar(self) -> None:
        if self.cmb.get().strip() and not self._agregar_objetivo():
            return
        limite, error = limite_elegido(
            self.objetivos, self.var_grupo.get(), self.var_con_tiempo.get(), self.var_h.get(), self.var_m.get(),
            self.var_con_aperturas.get(), self.var_a.get(), self.var_distinto.get(),
            self.var_hf.get(), self.var_mf.get(), self.var_af.get())
        if error or limite is None:
            messagebox.showwarning("Revisa el límite", error or "El límite no es válido.", parent=self)
            return
        if self.app._guardar_limite(limite, self.antes):
            self.destroy()


def mostrar_dialogo(dialogo: tk.Toplevel, app: "App") -> None:
    """Muestra `dialogo` centrado sobre la ventana principal, sin dejar usar la principal."""
    dialogo.update_idletasks()
    x = app.winfo_rootx() + (app.winfo_width() - dialogo.winfo_reqwidth()) // 2
    y = app.winfo_rooty() + (app.winfo_height() - dialogo.winfo_reqheight()) // 3
    dialogo.geometry(f"+{max(0, x)}+{max(0, y)}")
    dialogo.deiconify()
    dialogo.grab_set()


class DialogoPomodoro(tk.Toplevel):
    """Ventana para ajustar el Pomodoro: minutos de enfoque y de descanso, ciclos y perfil."""

    FILAS = (("enfoque", "Enfoque", "minutos"), ("descanso", "Descanso", "minutos"),
             ("descanso_largo", "Descanso largo", "minutos (cada 4 enfoques, si quedan más)"),
             ("ciclos", "Ciclos", "enfoques"))

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        cfg = app.almacen.cfg
        p = cfg.pomodoro
        self.withdraw()
        self.title("Ajustar el Pomodoro")
        self.transient(app)
        self.resizable(False, False)
        cuerpo = ttk.Frame(self, padding=16)
        cuerpo.pack(fill="both", expand=True)
        self.vars: dict[str, tk.StringVar] = {}
        for i, (nombre, texto, unidad) in enumerate(self.FILAS):
            minimo, maximo = RANGOS_POMODORO[nombre]
            ttk.Label(cuerpo, text=texto).grid(row=i, column=0, sticky="w", pady=3)
            self.vars[nombre] = tk.StringVar(value=str(getattr(p, nombre)))
            ttk.Spinbox(cuerpo, textvariable=self.vars[nombre], from_=minimo, to=maximo, width=5
                        ).grid(row=i, column=1, sticky="w", padx=(10, 6), pady=3)
            ttk.Label(cuerpo, text=unidad, style="Ayuda.TLabel").grid(row=i, column=2, sticky="w")
        ttk.Label(cuerpo, text="Perfil").grid(row=4, column=0, sticky="w", pady=3)
        self.cmb_perfil = ttk.Combobox(cuerpo, state="readonly", values=cfg.nombres_perfiles(), width=24)
        self.cmb_perfil.set(cfg.perfil(p.perfil).nombre)
        self.cmb_perfil.grid(row=4, column=1, columnspan=2, sticky="w", padx=(10, 0), pady=3)
        ttk.Label(cuerpo, style="Ayuda.TLabel", justify="left", wraplength=app.px(380),
                  text="Durante cada enfoque se bloquean las listas del perfil; en los descansos, no. "
                       "Termina al acabar el último enfoque. Un enfoque no se puede parar."
                  ).grid(row=5, column=0, columnspan=3, sticky="w", pady=(8, 0))
        botones = ttk.Frame(cuerpo)
        botones.grid(row=6, column=0, columnspan=3, sticky="e", pady=(16, 0))
        ttk.Button(botones, text="Cancelar", command=self.destroy).pack(side="right")
        ttk.Button(botones, text="Guardar", style="Accion.TButton", command=self._guardar
                   ).pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda _e: self.destroy())
        mostrar_dialogo(self, app)

    def _guardar(self) -> None:
        v = self.vars
        nuevo, error = pomodoro_elegido(v["enfoque"].get(), v["descanso"].get(), v["descanso_largo"].get(),
                                        v["ciclos"].get(), self.cmb_perfil.get(), self.app.almacen.cfg.pomodoro)
        if error or nuevo is None:
            messagebox.showwarning("Revisa el Pomodoro", error or "Valores no válidos.", parent=self)
            return
        if self.app._guardar_pomodoro(nuevo):
            self.destroy()


def listo_para_pausar(transcurrido: float, frase: str, elegido: bool) -> bool:
    """Se puede confirmar la pausa: pasaron los 30 s, la frase está bien y hay algo elegido."""
    return transcurrido >= pausa.ESPERA_S and elegido and pausa.frase_correcta(frase)


class DialogoPausa(tk.Toplevel):
    """La pausa consciente: elegir qué usar, esperar 30 s con la cuenta a la vista y escribir la
    frase. La espera empieza al abrir la ventana; si se cierra antes, no se gasta ninguna pausa."""

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.inicio = time.monotonic()
        cfg, uso = app.almacen.cfg, app.motor.uso.datos
        motivos = app.motor.motivos
        self.claves = pausa.pausables(cfg, motivos, uso, datetime.now())
        fijos = sorted(c for c, m in motivos.items() if not pausa.se_puede_pausar(m))
        self.withdraw()
        self.title("Pausa consciente")
        self.transient(app)
        self.resizable(False, False)
        ancho = app.px(420)
        cuerpo = ttk.Frame(self, padding=16)
        cuerpo.pack(fill="both", expand=True)
        ttk.Label(cuerpo, text="Pausa consciente", style="Titulo.TLabel").pack(anchor="w")
        ttk.Label(cuerpo, justify="left", wraplength=ancho,
                  text=f"{texto_pausas(cfg, uso)} Cada una deja usar una sola cosa durante "
                       f"{minutos_corto(cfg.pausa.minutos)}.").pack(anchor="w", pady=(2, 8))
        self.lb = tk.Listbox(cuerpo, height=min(6, max(2, len(self.claves))), activestyle="none", relief="solid",
                             borderwidth=1, highlightthickness=0, font=("Segoe UI", 10), exportselection=False,
                             selectbackground="#CCE4F7", selectforeground="#000000")
        if self.claves:
            ttk.Label(cuerpo, text="¿Qué quieres usar?").pack(anchor="w")
            for clave in self.claves:
                self.lb.insert("end", f"  {nombre_objetivo(clave)}  ·  {pausa.texto_motivos(motivos[clave])}")
            self.lb.pack(fill="x", pady=(4, 0))
            self.lb.selection_set(0)
            self.lb.bind("<<ListboxSelect>>", lambda _e: self._revisar())
        else:
            ttk.Label(cuerpo, justify="left", wraplength=ancho, foreground=BLOQUEADO[1],
                      text="Ahora no hay nada que puedas pausar.").pack(anchor="w")
        if fijos:
            ttk.Label(cuerpo, style="Ayuda.TLabel", justify="left", wraplength=ancho,
                      text="Lo que bloquea el enfoque del Pomodoro no se puede "
                           f"pausar: {', '.join(nombre_objetivo(c) for c in fijos)}.").pack(anchor="w", pady=(4, 0))
        if not self.claves:
            # Sin nada que pausar, ni la espera ni la frase: solo se puede cerrar.
            botones = ttk.Frame(cuerpo)
            botones.pack(anchor="e", pady=(16, 0))
            ttk.Button(botones, text="Cerrar", command=self.destroy).pack(side="right")
            self.bind("<Escape>", lambda _e: self.destroy())
            mostrar_dialogo(self, app)
            return
        ttk.Separator(cuerpo).pack(fill="x", pady=10)
        self.lbl_espera = ttk.Label(cuerpo, style="Titulo.TLabel")
        self.lbl_espera.pack(anchor="w")
        ttk.Label(cuerpo, justify="left", wraplength=ancho,
                  text=f"Después, escribe: «{pausa.FRASE}»").pack(anchor="w", pady=(4, 4))
        self.var_frase = tk.StringVar()
        self.ent = ttk.Entry(cuerpo, textvariable=self.var_frase, state="disabled")
        self.ent.pack(fill="x", ipady=2)
        self.var_frase.trace_add("write", lambda *_a: self._revisar())
        botones = ttk.Frame(cuerpo)
        botones.pack(anchor="e", pady=(16, 0))
        ttk.Button(botones, text="Cancelar", command=self.destroy).pack(side="right")
        self.btn = ttk.Button(botones, text=f"Pausar {minutos_corto(cfg.pausa.minutos)}", style="Accion.TButton",
                              command=self._confirmar, state="disabled")
        self.btn.pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda _e: self.destroy())
        self.ent.bind("<Return>", lambda _e: self._confirmar())
        self._tic()
        mostrar_dialogo(self, app)

    def _transcurrido(self) -> float:
        return time.monotonic() - self.inicio

    def _tic(self) -> None:
        """La cuenta de la espera; al terminar, deja escribir la frase."""
        try:
            restante = pausa.ESPERA_S - self._transcurrido()
            if restante > 0:
                self.lbl_espera.config(text=f"Espera {texto_restante(restante)}…")
                self.after(200, self._tic)
                return
            self.lbl_espera.config(text="Ya puedes escribir la frase.")
            if self.claves:
                self.ent.state(["!disabled"])
                self.ent.focus_set()
            self._revisar()
        except tk.TclError:   # la ventana ya se cerró
            pass

    def _elegida(self) -> str | None:
        seleccion = self.lb.curselection()
        return self.claves[int(seleccion[0])] if seleccion and self.claves else None

    def _revisar(self) -> None:
        listo = listo_para_pausar(self._transcurrido(), self.var_frase.get(), self._elegida() is not None)
        self.btn.state(["!disabled"] if listo else ["disabled"])

    def _confirmar(self) -> None:
        clave = self._elegida()
        if clave is None or not listo_para_pausar(self._transcurrido(), self.var_frase.get(), True):
            return
        if self.app._pausar(clave):
            self.destroy()


class App(tk.Tk):
    def __init__(self, minimizado: bool = False, modo_prueba: bool = False):
        super().__init__()
        self.modo_prueba = modo_prueba
        self.almacen = Almacen()
        self.motor = Motor(self.almacen)
        self.estado = Estado(False, None, "")
        self.toast: tk.Toplevel | None = None
        self._avisos: dict[str, datetime] = {}
        self._ultimo_error = ""
        self._textos_limites: list[str] = []
        self._previa_hasta = 0.0
        self._historial_mostrado = 0.0
        self._filas_historial: list[tuple[str, str, str, str]] = []
        self._textos_horarios: list[str] = []
        self.escala = self.winfo_fpixels("1i") / 96
        # El perfil que se ve en las pestañas Sitios web y Aplicaciones (el mismo en las dos).
        self.var_perfil = tk.StringVar(value=self.almacen.cfg.perfiles[0].nombre)
        self.combos_perfil: list[ttk.Combobox] = []   # los desplegables de perfiles, para actualizarlos

        self.title("Bloqueador")
        self.geometry(f"{self.px(700)}x{self.px(700)}")
        self.minsize(self.px(640), self.px(620))
        self._icono = icono(self)
        self.iconphoto(True, self._icono)
        self._estilos()

        self.lbl_pie = ttk.Label(self, style="Ayuda.TLabel", anchor="w", padding=(16, 6, 16, 10))
        self.lbl_pie.pack(side="bottom", fill="x")
        self._crear_banner()
        self._crear_sesion()
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=14, pady=(10, 0))
        self._pestana_sitios()
        self._pestana_apps()
        self._pestana_horarios()
        self._pestana_limites()
        self._pestana_historial()
        self._pestana_ajustes()
        self.nb.bind("<<NotebookTabChanged>>", lambda _e: self._mostrar_historial())
        self.cuenta = CuentaFlotante(self, self.escala)

        self._refrescar_listas()
        self._sincronizar_autoinicio()
        self.protocol("WM_DELETE_WINDOW", self._al_cerrar)
        if minimizado:
            self.iconify()
        self._ciclo()

    # ------------------------------------------------------------------ armado
    def px(self, n: float) -> int:
        return int(round(n * self.escala))

    def _estilos(self) -> None:
        e = ttk.Style(self)
        if "vista" in e.theme_names():
            e.theme_use("vista")
        e.configure(".", font=("Segoe UI", 10))
        e.configure("TNotebook.Tab", padding=(14, 4))
        e.configure("Ayuda.TLabel", foreground=GRIS)
        e.configure("Titulo.TLabel", font=("Segoe UI Semibold", 11))
        e.configure("Accion.TButton", font=("Segoe UI Semibold", 10), padding=(12, 3))

    def _crear_banner(self) -> None:
        self.banner = tk.Frame(self, padx=18, pady=12)
        self.banner.pack(fill="x")
        # La pausa consciente, a la derecha: solo se ve si está activa y hay algo bloqueado.
        self.marco_pausa = tk.Frame(self.banner)
        self.btn_pausa = ttk.Button(self.marco_pausa, text="Pausa consciente…", command=self._abrir_pausa)
        self.btn_pausa.pack(anchor="e")
        self.lbl_pausas = tk.Label(self.marco_pausa, font=("Segoe UI", 8), anchor="e", fg=GRIS)
        self.lbl_pausas.pack(anchor="e", pady=(2, 0))
        self._pausa_visible = False
        self.lbl_titulo = tk.Label(self.banner, font=("Segoe UI Semibold", 16), anchor="w")
        self.lbl_titulo.pack(fill="x")
        self.lbl_detalle = tk.Label(self.banner, font=("Segoe UI", 10), anchor="w", justify="left")
        self.lbl_detalle.pack(fill="x")
        self.lbl_resumen = tk.Label(self.banner, font=("Segoe UI", 9), anchor="w", justify="left")
        self.lbl_resumen.pack(fill="x", pady=(2, 0))

    def _crear_sesion(self) -> None:
        """La sesión de concentración y el Pomodoro, en un mismo recuadro."""
        marco = ttk.LabelFrame(self, text=" Concentración ", padding=(12, 6))
        marco.pack(fill="x", padx=14, pady=(12, 0))
        marco.columnconfigure(1, weight=1)
        ttk.Label(marco, text="Sesión", style="Titulo.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 12))
        fila = ttk.Frame(marco)
        fila.grid(row=0, column=1, sticky="w")
        ttk.Label(fila, text="Bloquear").pack(side="left")
        self.var_horas = tk.StringVar(value="1")
        ttk.Spinbox(fila, textvariable=self.var_horas, from_=0, to=24, width=3).pack(side="left", padx=(6, 4))
        ttk.Label(fila, text="h").pack(side="left")
        self.var_minutos = tk.StringVar(value="0")
        ttk.Spinbox(fila, textvariable=self.var_minutos, from_=0, to=55, increment=5, width=3
                    ).pack(side="left", padx=(8, 4))
        ttk.Label(fila, text="min").pack(side="left")
        ttk.Label(fila, text="Perfil").pack(side="left", padx=(14, 6))
        cfg = self.almacen.cfg
        self.var_perfil_sesion = tk.StringVar(value=cfg.perfil(cfg.sesion_perfil).nombre)
        self.cmb_perfil_sesion = self._combo_perfil(fila, self.var_perfil_sesion, ancho=16)
        self.cmb_perfil_sesion.pack(side="left")
        self.btn_sesion = ttk.Button(marco, text="Iniciar bloqueo", style="Accion.TButton",
                                     command=self._iniciar_sesion)
        self.btn_sesion.grid(row=0, column=2, sticky="e")

        ttk.Separator(marco).grid(row=1, column=0, columnspan=3, sticky="ew", pady=5)
        ttk.Label(marco, text="Pomodoro", style="Titulo.TLabel").grid(row=2, column=0, sticky="nw", padx=(0, 12))
        self.lbl_pomodoro = ttk.Label(marco, justify="left", wraplength=self.px(420))
        self.lbl_pomodoro.grid(row=2, column=1, sticky="w")
        botones = ttk.Frame(marco)
        botones.grid(row=2, column=2, sticky="e")
        self.btn_ajustar_pomodoro = ttk.Button(botones, text="Ajustar…", command=self._ajustar_pomodoro)
        self.btn_ajustar_pomodoro.pack(side="left")
        self.btn_pomodoro = ttk.Button(botones, text="Empezar", command=self._boton_pomodoro, width=9)
        self.btn_pomodoro.pack(side="left", padx=(6, 0))

    def _combo_perfil(self, padre: tk.Misc, variable: tk.StringVar, ancho: int = 18, comando=None) -> ttk.Combobox:
        """Un desplegable con los nombres de los perfiles (se actualiza al crear, renombrar o borrar)."""
        cmb = ttk.Combobox(padre, textvariable=variable, state="readonly", width=ancho,
                           values=self.almacen.cfg.nombres_perfiles())
        if comando:
            cmb.bind("<<ComboboxSelected>>", lambda _e: comando())
        self.combos_perfil.append(cmb)
        return cmb

    def _barra_perfiles(self, tab: ttk.Frame) -> None:
        """Arriba de las listas: qué perfil se ve y los botones para crear, renombrar y borrar perfiles."""
        fila = ttk.Frame(tab)
        fila.pack(fill="x", pady=(0, 10))
        ttk.Label(fila, text="Perfil", style="Titulo.TLabel").pack(side="left")
        self._combo_perfil(fila, self.var_perfil, comando=self._refrescar_listas).pack(side="left", padx=(8, 8))
        ttk.Button(fila, text="Nuevo…", command=self._nuevo_perfil).pack(side="left")
        ttk.Button(fila, text="Renombrar…", command=self._renombrar_perfil).pack(side="left", padx=(6, 0))
        ttk.Button(fila, text="Borrar", command=self._borrar_perfil).pack(side="left", padx=(6, 0))

    def _fila_quitar(self, tab: ttk.Frame, comando, lista: "Lista") -> tuple[ttk.Button, ttk.Label]:
        """La fila "Quitar seleccionados" debajo de `lista`. Se acomoda antes que la lista para que,
        si falta lugar, se achique la lista y no desaparezca el botón."""
        abajo = ttk.Frame(tab)
        abajo.pack(side="bottom", fill="x", pady=(8, 0), before=lista)
        boton = ttk.Button(abajo, text="Quitar seleccionados", command=comando)
        boton.pack(side="left")
        cuenta = ttk.Label(abajo, style="Ayuda.TLabel")
        cuenta.pack(side="right")
        return boton, cuenta

    def _pestana_sitios(self) -> None:
        tab = ttk.Frame(self.nb, padding=12)
        self.nb.add(tab, text="Sitios web")
        self._barra_perfiles(tab)
        fila = ttk.Frame(tab)
        fila.pack(fill="x")
        self.ent_sitio = ttk.Entry(fila)
        self.ent_sitio.pack(side="left", fill="x", expand=True, ipady=2)
        self.ent_sitio.bind("<Return>", lambda _e: self._agregar_sitio())
        ttk.Button(fila, text="Agregar", command=self._agregar_sitio).pack(side="left", padx=(8, 0))
        rapidos = ttk.Menubutton(fila, text="Agregar rápido")
        menu = tk.Menu(rapidos, tearoff=False)
        for nombre, dominios in SITIOS_RAPIDOS:
            menu.add_command(label=nombre, command=lambda d=dominios: self._agregar_sitios(d))
        rapidos["menu"] = menu
        rapidos.pack(side="left", padx=(8, 0))
        ttk.Label(tab, style="Ayuda.TLabel", justify="left", wraplength=self.px(620),
                  text="Por ejemplo youtube.com (también bloquea www. y m.) o, para bloquear solo una parte "
                       "del sitio, con su ruta: reddit.com/r/popular."
                  ).pack(anchor="w", pady=(4, 8))

        partes = ttk.LabelFrame(tab, text=" Partes de sitios ", padding=(12, 8))
        partes.pack(side="bottom", fill="x", pady=(10, 0))
        casillas = ttk.Frame(partes)
        casillas.pack(fill="x")
        self.var_partes: dict[str, tk.BooleanVar] = {}
        for clave, nombre in PARTES.items():
            self.var_partes[clave] = tk.BooleanVar(value=clave in self._perfil_elegido().partes)
            ttk.Checkbutton(casillas, text=nombre, variable=self.var_partes[clave],
                            command=lambda c=clave: self._cambiar_parte(c)).pack(side="left", padx=(0, 18))
        ttk.Label(partes, style="Ayuda.TLabel", justify="left", wraplength=self.px(600),
                  text="Se bloquea solo esa parte, y solo en el navegador: si la abres, se cierra la pestaña "
                       "(igual que una dirección con ruta).").pack(anchor="w", pady=(4, 0))

        self.lista_sitios = Lista(tab, "Todavía no hay sitios en la lista.")
        self.lista_sitios.pack(fill="both", expand=True)
        self.btn_quitar_sitio, self.lbl_cuenta_sitios = self._fila_quitar(
            tab, self._quitar_sitios, self.lista_sitios)

    def _pestana_apps(self) -> None:
        tab = ttk.Frame(self.nb, padding=12)
        self.nb.add(tab, text="Aplicaciones")
        self._barra_perfiles(tab)
        fila = ttk.Frame(tab)
        fila.pack(fill="x")
        self.cmb_app = ttk.Combobox(fila, postcommand=self._cargar_procesos)
        self.cmb_app.pack(side="left", fill="x", expand=True, ipady=2)
        self.cmb_app.bind("<Return>", lambda _e: self._agregar_app())
        ttk.Button(fila, text="Examinar…", command=self._examinar_exe).pack(side="left", padx=(8, 0))
        ttk.Button(fila, text="Agregar", command=self._agregar_app).pack(side="left", padx=(8, 0))
        ttk.Label(tab, style="Ayuda.TLabel", justify="left", wraplength=self.px(620),
                  text="Despliega la lista para elegir un programa abierto, escribe su nombre "
                       "(por ejemplo discord.exe) o búscalo con Examinar…").pack(anchor="w", pady=(4, 8))
        self.lista_apps = Lista(tab, "Todavía no hay aplicaciones en la lista.")
        self.lista_apps.pack(fill="both", expand=True)
        self.btn_quitar_app, self.lbl_cuenta_apps = self._fila_quitar(
            tab, self._quitar_apps, self.lista_apps)

    def _pestana_horarios(self) -> None:
        tab = ttk.Frame(self.nb, padding=12)
        self.nb.add(tab, text="Horarios")
        form = ttk.Frame(tab)
        form.pack(fill="x")
        ttk.Label(form, text="Días").grid(row=0, column=0, sticky="w", pady=(0, 8), padx=(0, 10))
        dias = ttk.Frame(form)
        dias.grid(row=0, column=1, columnspan=5, sticky="w", pady=(0, 8))
        self.var_dias = [tk.BooleanVar(value=i < 5) for i in range(7)]
        for i, d in enumerate(DIAS):
            ttk.Checkbutton(dias, text=d, variable=self.var_dias[i]).pack(side="left", padx=(0, 8))
        ttk.Label(form, text="Desde").grid(row=1, column=0, sticky="w", padx=(0, 10))
        self.var_ini = tk.StringVar(value="09:00")
        ttk.Combobox(form, textvariable=self.var_ini, values=HORAS, width=7).grid(row=1, column=1, sticky="w")
        ttk.Label(form, text="hasta").grid(row=1, column=2, sticky="w", padx=10)
        self.var_fin = tk.StringVar(value="17:00")
        ttk.Combobox(form, textvariable=self.var_fin, values=HORAS, width=7).grid(row=1, column=3, sticky="w")
        ttk.Label(form, text="Perfil").grid(row=2, column=0, sticky="w", padx=(0, 10), pady=(8, 0))
        cfg = self.almacen.cfg
        self.var_perfil_horario = tk.StringVar(value=cfg.perfiles[0].nombre)
        self._combo_perfil(form, self.var_perfil_horario).grid(row=2, column=1, columnspan=3, sticky="w",
                                                               pady=(8, 0))
        ttk.Button(form, text="Agregar horario", command=self._agregar_horario
                   ).grid(row=2, column=4, sticky="w", padx=(14, 0), pady=(8, 0))
        ttk.Label(tab, style="Ayuda.TLabel", justify="left", wraplength=self.px(620),
                  text="Si la hora final es menor que la inicial, termina al día siguiente "
                       "(ej. 22:00 → 07:00). Si las dos horas son iguales, dura 24 horas. "
                       "Debe quedar al menos un rato libre en la semana. Cada horario bloquea las "
                       "listas de su perfil.").pack(anchor="w", pady=(8, 8))
        self.lista_horarios = Lista(tab, "No hay horarios programados.")
        self.lista_horarios.pack(fill="both", expand=True)
        self.btn_quitar_horario, self.lbl_cuenta_horarios = self._fila_quitar(
            tab, self._quitar_horarios, self.lista_horarios)
        self.btn_perfil_horario = ttk.Button(self.btn_quitar_horario.master, text="Usar el perfil elegido arriba",
                                             command=self._cambiar_perfil_horarios)
        self.btn_perfil_horario.pack(side="left", padx=(8, 0))

    def _pestana_limites(self) -> None:
        tab = ttk.Frame(self.nb, padding=12)
        self.nb.add(tab, text="Límites diarios")
        fila = ttk.Frame(tab)
        fila.pack(fill="x")
        ttk.Button(fila, text="Agregar límite…", style="Accion.TButton", command=self._nuevo_limite
                   ).pack(side="left")
        ttk.Button(fila, text="Cambiar el seleccionado…", command=self._editar_limite
                   ).pack(side="left", padx=(8, 0))
        ttk.Label(tab, style="Ayuda.TLabel", justify="left", wraplength=self.px(620),
                  text="Cuenta el tiempo y las aperturas (las veces que lo abres) de la app o el sitio "
                       "en primer plano; al acabarse, queda bloqueado hasta las 00:00 (con 0 minutos, todo "
                       "el día). Con varios sitios o apps, el límite es compartido. Un límite que hoy se "
                       "agotó o ya te bloqueó algo no se puede quitar ni aumentar hasta el día siguiente."
                  ).pack(anchor="w", pady=(8, 8))
        self._crear_opciones_cuenta(tab)
        self.lista_limites = Lista(tab, "No hay límites diarios.")
        self.lista_limites.pack(fill="both", expand=True)
        self.lista_limites.lb.bind("<Double-Button-1>", lambda _e: self._editar_limite())
        self.btn_quitar_limite, self.lbl_cuenta_limites = self._fila_quitar(
            tab, self._quitar_limites, self.lista_limites)

    def _pestana_historial(self) -> None:
        tab = ttk.Frame(self.nb, padding=12)
        self.nb.add(tab, text="Historial")
        self.tab_historial = tab
        self.lbl_racha = ttk.Label(tab, style="Titulo.TLabel", justify="left", wraplength=self.px(620))
        self.lbl_racha.pack(anchor="w")
        self.lbl_mejor_racha = ttk.Label(tab, style="Ayuda.TLabel", justify="left", wraplength=self.px(620))
        self.lbl_mejor_racha.pack(anchor="w", pady=(2, 6))
        fondo = ttk.Style(self).lookup("TFrame", "background") or "#F0F0F0"
        self.grafico = tk.Canvas(tab, height=self.px(130), highlightthickness=0, background=fondo)
        self.grafico.pack(fill="x")
        self.grafico.bind("<Configure>", lambda _e: self._dibujar_grafico())
        ttk.Label(tab, style="Ayuda.TLabel", justify="left", wraplength=self.px(620),
                  text="Tiempo por día de todo lo que se mide, los últimos 7 días. En rojo, los días en que "
                       "se agotó algún límite (cortan la racha). Debajo, las pausas conscientes de cada día."
                  ).pack(anchor="w", pady=(4, 8))
        marco = ttk.Frame(tab)
        marco.pack(fill="both", expand=True)
        self.tabla = ttk.Treeview(marco, columns=("hoy", "promedio", "aperturas"), show="tree headings",
                                  height=5, selectmode="none")
        self.tabla.heading("#0", text="App, sitio o grupo", anchor="w")
        self.tabla.column("#0", width=self.px(230), stretch=True)
        for columna, titulo in (("hoy", "Hoy"), ("promedio", "Promedio 7 días"), ("aperturas", "Aperturas hoy")):
            self.tabla.heading(columna, text=titulo)
            self.tabla.column(columna, width=self.px(105), anchor="center", stretch=False)
        barra = ttk.Scrollbar(marco, orient="vertical", command=self.tabla.yview)
        self.tabla.configure(yscrollcommand=barra.set)
        self.tabla.grid(row=0, column=0, sticky="nsew")
        barra.grid(row=0, column=1, sticky="ns")
        marco.columnconfigure(0, weight=1)
        marco.rowconfigure(0, weight=1)
        ttk.Label(tab, style="Ayuda.TLabel", justify="left", wraplength=self.px(580),
                  text="Solo se mide lo que está en tus listas o en algún límite (nada más) y se guardan "
                       "las últimas 8 semanas.").pack(anchor="w", pady=(6, 0))

    def _crear_opciones_cuenta(self, tab: ttk.Frame) -> None:
        """Opciones de la cuenta regresiva flotante (al pie de la pestaña Límites diarios)."""
        ajustes = self.almacen.cfg.cuenta
        marco = ttk.LabelFrame(tab, text=" Cuenta regresiva en pantalla ", padding=(12, 8))
        marco.pack(side="bottom", fill="x", pady=(10, 0))
        self.var_cuenta = tk.BooleanVar(value=ajustes.visible)
        ttk.Checkbutton(marco, variable=self.var_cuenta, command=self._cambiar_cuenta,
                        text="Mostrar en una esquina cuánto le queda a lo que estás usando, al Pomodoro y a "
                             "tus pausas").pack(anchor="w")
        fila = ttk.Frame(marco)
        fila.pack(fill="x", pady=(6, 0))
        ttk.Label(fila, text="Tamaño").pack(side="left")
        self.cmb_cuenta_tamano = ttk.Combobox(fila, state="readonly", width=9,
                                              values=list(NOMBRES_TAMANO.values()))
        self.cmb_cuenta_tamano.set(NOMBRES_TAMANO[ajustes.tamano])
        self.cmb_cuenta_tamano.pack(side="left", padx=(6, 14))
        ttk.Label(fila, text="Posición").pack(side="left")
        self.cmb_cuenta_posicion = ttk.Combobox(fila, state="readonly", width=21,
                                                values=list(NOMBRES_POSICION.values()))
        self.cmb_cuenta_posicion.set(NOMBRES_POSICION[ajustes.posicion])
        self.cmb_cuenta_posicion.pack(side="left", padx=(6, 0))
        for cmb in (self.cmb_cuenta_tamano, self.cmb_cuenta_posicion):
            cmb.bind("<<ComboboxSelected>>", lambda _e: self._cambiar_cuenta())
        ttk.Button(fila, text="Ver cómo queda", command=self._vista_previa_cuenta).pack(side="right")

    def _pestana_ajustes(self) -> None:
        tab = ttk.Frame(self.nb, padding=14)
        self.nb.add(tab, text="Ajustes")
        ancho = self.px(580)
        self.var_auto = tk.BooleanVar(value=self.almacen.cfg.autoinicio)
        self.chk_auto = ttk.Checkbutton(tab, text="Abrir el Bloqueador automáticamente al iniciar Windows",
                                        variable=self.var_auto, command=self._cambiar_autoinicio)
        self.chk_auto.pack(anchor="w")
        ttk.Label(tab, style="Ayuda.TLabel", justify="left", wraplength=ancho,
                  text="Recomendado: los horarios se cumplen aunque reinicies la PC "
                       "y no pide permisos cada vez.").pack(anchor="w", padx=(22, 0), pady=(2, 8))
        self._crear_ajustes_pausa(tab, ancho)
        botones = ttk.Frame(tab)
        botones.pack(fill="x", pady=(4, 0))
        ttk.Button(botones, text="Cómo funciona…", command=self._como_funciona).pack(side="left")
        self.btn_salir = ttk.Button(botones, text="Salir del Bloqueador", command=self._salir)
        self.btn_salir.pack(side="left", padx=(8, 0))
        ttk.Label(tab, style="Ayuda.TLabel", justify="left", wraplength=ancho,
                  text=f"Configuración guardada en: {self.almacen.ruta}").pack(anchor="w", pady=(12, 0))

    def _crear_ajustes_pausa(self, tab: ttk.Frame, ancho: int) -> None:
        """Ajustes de la pausa consciente: si se permite, cuántas por día y de cuántos minutos."""
        marco = ttk.LabelFrame(tab, text=" Pausa consciente ", padding=(12, 8))
        marco.pack(fill="x", pady=(0, 8))
        ajustes = self.almacen.cfg.pausa
        self.var_pausa_activa = tk.BooleanVar(value=ajustes.activa)
        ttk.Checkbutton(marco, variable=self.var_pausa_activa, command=self._guardar_pausa,
                        text="Permitir pausas conscientes").pack(anchor="w")
        fila = ttk.Frame(marco)
        fila.pack(fill="x", pady=(6, 0))
        self.var_pausa_por_dia = tk.StringVar(value=str(ajustes.por_dia))
        self.var_pausa_minutos = tk.StringVar(value=str(ajustes.minutos))
        ttk.Spinbox(fila, textvariable=self.var_pausa_por_dia, from_=RANGOS_PAUSA["por_dia"][0],
                    to=RANGOS_PAUSA["por_dia"][1], width=3).pack(side="left")
        ttk.Label(fila, text="pausas por día, de").pack(side="left", padx=(6, 6))
        ttk.Spinbox(fila, textvariable=self.var_pausa_minutos, from_=RANGOS_PAUSA["minutos"][0],
                    to=RANGOS_PAUSA["minutos"][1], width=3).pack(side="left")
        ttk.Label(fila, text="minutos cada una").pack(side="left", padx=(6, 0))
        ttk.Button(fila, text="Guardar", command=self._guardar_pausa).pack(side="right")
        ttk.Label(marco, style="Ayuda.TLabel", justify="left", wraplength=ancho - self.px(30),
                  text="Para usar un rato algo que bloquea una sesión, un horario o un límite: esperas 30 "
                       f"segundos y escribes «{pausa.FRASE}». Lo que bloquea el enfoque del Pomodoro no se "
                       "puede pausar. Activarla o darle más pausas o minutos solo se puede sin bloqueo activo y "
                       "un día en que nada se agotó ni te bloqueó y no usaste pausas.").pack(anchor="w", pady=(6, 0))

    def _como_funciona(self) -> None:
        messagebox.showinfo("Cómo funciona", COMO_FUNCIONA, parent=self)

    def _mostrar_ajustes_pausa(self) -> None:
        ajustes = self.almacen.cfg.pausa
        self.var_pausa_activa.set(ajustes.activa)
        self.var_pausa_por_dia.set(str(ajustes.por_dia))
        self.var_pausa_minutos.set(str(ajustes.minutos))

    # ------------------------------------------------------------- refresco
    def _ciclo(self, repetir: bool = True) -> None:
        ahora = datetime.now()
        cerradas: list[str] = []
        try:
            self.estado, cerradas = self.motor.paso(ahora)
        except Exception:   # el ciclo nunca debe detenerse
            detalle = traceback.format_exc()
            if detalle != self._ultimo_error:
                self._ultimo_error = detalle
                registrar_error(detalle)
        cfg, uso = self.almacen.cfg, self.motor.uso.datos
        for nombre in cerradas:
            self._avisar(nombre, ahora)
        for clave in self.motor.pestanas_cerradas:
            titulo, texto = aviso_pestana(clave, self.motor.agotados, self.estado,
                                          cfg.objetivos_de_listas(self.estado.perfiles), uso, ahora)
            self._pie(f"{ahora:%H:%M:%S} · Se cerró la pestaña de {nombre_objetivo(clave)}. {titulo}.")
            self._toast(clave, titulo, self._con_pausa(clave, texto, ahora), ahora)
        for limite in self.motor.por_agotarse:
            self._toast(f"aviso:{limite.clave}", f"Te quedan 5 minutos de {limite.nombre}",
                        "Después se bloquea hasta mañana.", ahora, colores=AVISO)
        for limite in self.motor.ultima_apertura:
            self._toast(f"ultima:{limite.clave}", f"Última apertura de hoy de {limite.nombre}",
                        "Si lo dejas más de 1 minuto, se bloquea hasta mañana.", ahora, colores=AVISO)
        for clave in self.motor.pausas_por_terminar:
            self._toast(f"pausa:{clave}", f"Te queda 1 minuto de pausa de {nombre_objetivo(clave)}",
                        "Después vuelve a estar bloqueado.", ahora, colores=AVISO)
        for clave in self.motor.pausas_terminadas:
            self._pie(f"{ahora:%H:%M:%S} · Terminó la pausa de {nombre_objetivo(clave)}.")
        self._avisar_pomodoro(ahora)
        self._actualizar_vista(ahora)
        self._actualizar_cuenta()
        if repetir:
            self.after(INTERVALO_MS, self._ciclo)

    def _avisar_pomodoro(self, ahora: datetime) -> None:
        """Avisa cuando empieza otra fase del Pomodoro o cuando termina."""
        fase, cfg = self.motor.fase_nueva, self.almacen.cfg
        if fase is not None and fase.enfoque:
            perfil = f" (perfil {cfg.perfil(cfg.pomodoro.perfil).nombre})" if len(cfg.perfiles) > 1 else ""
            self._toast("pomodoro", f"Enfoque {fase.numero} de {fase.ciclos}",
                        f"Bloqueado hasta las {fase.fin:%H:%M}{perfil}.", ahora, colores=AVISO)
        elif fase is not None:
            self._toast("pomodoro", "Descanso largo" if fase.largo else "Descanso",
                        f"Hasta las {fase.fin:%H:%M}. En el descanso puedes parar el Pomodoro.", ahora, colores=LIBRE)
        if self.motor.pomodoro_terminado:
            self._toast("pomodoro", "Terminó el Pomodoro",
                        f"Completaste {plural(cfg.pomodoro.ciclos, 'enfoque', 'enfoques')}.", ahora, colores=LIBRE)

    def _con_pausa(self, clave: str, texto: str | None, ahora: datetime) -> str | None:
        """El texto del aviso de que se cerró `clave`, con la pausa consciente si se puede pausar."""
        cfg, uso = self.almacen.cfg, self.motor.uso.datos
        if clave in pausa.pausables(cfg, self.motor.motivos, uso, ahora):
            return con_pausa(texto, cfg, uso)
        return texto

    def _actualizar_cuenta(self) -> None:
        """Muestra la cuenta regresiva (el Pomodoro, las pausas y lo que tiene límite y está a la
        vista), o la oculta."""
        ajustes, cfg = self.almacen.cfg.cuenta, self.almacen.cfg
        try:
            if time.monotonic() < self._previa_hasta:
                self.cuenta.mostrar(self._lineas_vista_previa(), ajustes, self._hwnd_propio())
                return
            ahora = datetime.now()
            uso = self.motor.uso.datos
            lineas = (lineas_temporizadores(cfg.pomodoro.fase(ahora), uso.pausas_activas, ahora)
                      + lineas_cuenta(self.motor.en_pantalla, uso))
            if ajustes.visible and lineas:
                ventana = self.motor.ventana
                self.cuenta.mostrar(lineas, ajustes, ventana.hwnd if ventana else None)
            else:
                self.cuenta.ocultar()
        except (tk.TclError, OSError):   # la cuenta es solo un aviso: no debe cortar el ciclo
            detalle = traceback.format_exc()
            if detalle != self._ultimo_error:
                self._ultimo_error = detalle
                registrar_error(detalle)

    def _lineas_vista_previa(self) -> list[tuple[str, float]]:
        """Para ver cómo queda: tu primer límite con tiempo, o uno de ejemplo."""
        uso = self.motor.uso.datos
        con_tiempo = [l for l in self.almacen.cfg.limites if not uso.agotado(l)]
        return lineas_cuenta(con_tiempo[:1], uso) or [("instagram.com", 24 * 60 + 59)]

    def _hwnd_propio(self) -> int | None:
        try:
            return int(self.wm_frame(), 16)
        except (tk.TclError, ValueError):
            return None

    def _actualizar_vista(self, ahora: datetime) -> None:
        e, cfg = self.estado, self.almacen.cfg
        uso = self.motor.uso.datos
        varios = len(cfg.perfiles) > 1
        if e.activo:
            fondo, color = BLOQUEADO
            origen = origen_bloqueo(e)
            titulo = "Bloqueo activo"
            if e.permanente or e.hasta is None:
                detalle = f"{origen} · sin fin\n{AYUDA_SIN_FIN}"
                self.title("Bloqueador · bloqueado sin fin")
            else:
                restante = duracion(e.hasta - ahora)
                detalle = f"{origen} · termina {cuando(e.hasta, ahora)} · faltan {restante}"
                self.title(f"Bloqueador · bloqueado {restante}")
            if varios and e.perfiles:
                detalle += f"\nPerfiles bloqueados: {texto_perfiles_activos(e)}."
        else:
            fondo, color = LIBRE
            titulo = "Sin bloqueo activo"
            prox = cfg.proximo_inicio(ahora)
            detalle = (f"Próximo horario: {cuando(prox, ahora)}." if prox
                       else "Inicia una sesión de concentración o programa un horario.")
            self.title("Bloqueador" + (" (modo prueba)" if self.modo_prueba else ""))
        agotados = self.motor.agotados
        hoy = uso.dia()
        con_cupo = [l.nombre for l in agotados if l.con_cupo(hoy)]
        ceros = [l.nombre for l in agotados if not l.con_cupo(hoy)]
        if con_cupo:
            detalle += f"\nSe acabó por hoy: {', '.join(con_cupo)} (bloqueado hasta las 00:00)."
        if ceros:
            detalle += f"\nBloqueado todo el día (límite de 0 minutos): {', '.join(ceros)}."
        en_pausa = sorted((fin, clave) for clave, fin in uso.pausas_activas.items() if fin > ahora)
        if en_pausa:
            detalle += "\nEn pausa: " + ", ".join(f"{nombre_objetivo(c)} hasta las {fin:%H:%M}" for fin, c in en_pausa) + "."
        if self.motor.error:
            detalle += f"\nAtención: {self.motor.error}"
        if varios:
            resumen = [plural(len(cfg.perfiles), "perfil", "perfiles")]
        else:
            unico = cfg.perfiles[0]
            resumen = [plural(len(unico.sitios), "sitio", "sitios"), plural(len(unico.apps), "aplicación", "aplicaciones")]
            if unico.partes:
                resumen.append(plural(len(unico.partes), "parte de un sitio", "partes de sitios"))
        resumen = " · ".join(resumen + [plural(len(cfg.horarios), "horario", "horarios"),
                                        plural(len(cfg.limites), "límite diario", "límites diarios")])
        self.banner.config(bg=fondo)
        self.lbl_titulo.config(text=titulo, bg=fondo, fg=color)
        self.lbl_detalle.config(text=detalle, bg=fondo, fg="#B3261E" if self.motor.error else "#2B2B2B")
        self.lbl_resumen.config(text=resumen, bg=fondo, fg=GRIS)
        self._mostrar_boton_pausa(fondo)

        # Durante un bloqueo no se puede quitar nada de un perfil en uso (de los otros, sí).
        en_uso = ["disabled"] if perfil_en_uso(e, self._perfil_elegido().nombre) else ["!disabled"]
        for boton in (self.btn_quitar_sitio, self.btn_quitar_app):
            boton.state(en_uso)
        self.btn_quitar_limite.state(["disabled"] if e.activo else ["!disabled"])
        pomodoro = cfg.pomodoro.corriendo(ahora)
        self.btn_salir.state(["disabled"] if e.activo or agotados or pomodoro else ["!disabled"])
        self._mostrar_limites()
        # Salida para configuraciones viejas sin pausa: ahí los horarios sí se pueden quitar.
        self.btn_quitar_horario.state(["disabled"] if e.activo and not e.permanente else ["!disabled"])
        self.chk_auto.state(["disabled"] if e.activo and self.var_auto.get() else ["!disabled"])
        # La sesión en curso sigue con su perfil: extenderla no puede cambiarlo (sería aflojar).
        fin = cfg.fin_sesion()
        if fin and fin > ahora:
            self.var_perfil_sesion.set(cfg.perfil(cfg.sesion_perfil).nombre)
            self.cmb_perfil_sesion.state(["disabled"])
            self.btn_sesion.config(text="Extender bloqueo")
        else:
            self.cmb_perfil_sesion.state(["!disabled"])
            self.btn_sesion.config(text="Iniciar bloqueo")
        self.lbl_pomodoro.config(text=texto_pomodoro(cfg.pomodoro, ahora, cfg))
        self.btn_pomodoro.config(text="Parar" if pomodoro else "Empezar")
        self.btn_pomodoro.state(["disabled"] if pomodoro and not cfg.pomodoro.se_puede_parar(ahora)
                                else ["!disabled"])
        self.btn_ajustar_pomodoro.state(["disabled"] if pomodoro else ["!disabled"])
        if time.monotonic() - self._historial_mostrado >= HISTORIAL_S:
            self._mostrar_historial()

    def _mostrar_boton_pausa(self, fondo: str) -> None:
        """El botón de la pausa consciente se ve si está activa y algo está bloqueado (o en pausa)."""
        cfg, uso = self.almacen.cfg, self.motor.uso.datos
        ver = cfg.pausa.activa and bool(self.motor.motivos)
        if ver != self._pausa_visible:
            self._pausa_visible = ver
            if ver:
                self.marco_pausa.pack(side="right", anchor="n", padx=(12, 0), before=self.lbl_titulo)
            else:
                self.marco_pausa.pack_forget()
        if ver:
            quedan = pausa.quedan(cfg, uso)
            self.marco_pausa.config(bg=fondo)
            self.lbl_pausas.config(text=f"quedan {quedan} de {cfg.pausa.por_dia} hoy", bg=fondo)

    def _perfil_elegido(self) -> Perfil:
        """El perfil que se ve en las pestañas Sitios web y Aplicaciones."""
        return self.almacen.cfg.perfil(self.var_perfil.get())

    def _refrescar_listas(self) -> None:
        cfg = self.almacen.cfg
        nombres = cfg.nombres_perfiles()
        for cmb in self.combos_perfil:
            cmb.configure(values=nombres)
        for var in (self.var_perfil, self.var_perfil_sesion, self.var_perfil_horario):
            var.set(cfg.perfil(var.get()).nombre)   # si ya no existe, el primero
        perfil = self._perfil_elegido()
        self.lista_sitios.mostrar(perfil.sitios)
        for clave, var in self.var_partes.items():
            var.set(clave in perfil.partes)
        self.lista_apps.mostrar(perfil.apps)
        self.lista_horarios.mostrar([texto_horario(h, cfg) for h in cfg.horarios])
        self.lbl_cuenta_sitios.config(text=plural(len(perfil.sitios), "sitio", "sitios"))
        self.lbl_cuenta_apps.config(text=plural(len(perfil.apps), "aplicación", "aplicaciones"))
        self.lbl_cuenta_horarios.config(text=plural(len(cfg.horarios), "horario", "horarios"))
        self.lbl_cuenta_limites.config(text=plural(len(cfg.limites), "límite", "límites"))
        self._mostrar_limites(forzar=True)

    def _mostrar_limites(self, forzar: bool = False) -> None:
        """Muestra los límites con el tiempo de hoy. Solo redibuja la lista si cambió algún texto."""
        textos = [describir_limite(l, self.motor.uso.datos) for l in self.almacen.cfg.limites]
        if forzar or textos != self._textos_limites:
            self._textos_limites = textos
            self.lista_limites.mostrar(textos, conservar=not forzar)

    def _mostrar_historial(self) -> None:
        """Actualiza la pestaña Historial (solo si está a la vista: la racha, el gráfico y la tabla)."""
        try:
            if self.nb.select() != str(self.tab_historial):
                return
        except (tk.TclError, AttributeError):
            return
        self._historial_mostrado = time.monotonic()
        uso, cfg = self.motor.uso.datos, self.almacen.cfg
        hoy = uso.dia()
        racha, mejor = texto_racha(cfg, uso, hoy)
        self.lbl_racha.config(text=racha)
        self.lbl_mejor_racha.config(text=f"{mejor} {texto_pausas_historial(cfg, uso)}")
        self._dibujar_grafico()
        filas = filas_historial(cfg, uso, hoy)
        if filas != self._filas_historial:
            self._filas_historial = filas
            arriba = self.tabla.yview()[0]
            self.tabla.delete(*self.tabla.get_children())
            for nombre, *valores in filas:
                self.tabla.insert("", "end", text=nombre, values=valores)
            if not filas:
                self.tabla.insert("", "end", text="Todavía no hay nada que medir: agrega sitios, apps o límites.")
            self.tabla.yview_moveto(arriba)

    def _dibujar_grafico(self) -> None:
        """Barras con el tiempo de todo lo medido en cada uno de los últimos 7 días y, debajo de cada
        día, las pausas conscientes que se usaron."""
        c = self.grafico
        ancho, alto = c.winfo_width(), c.winfo_height()
        if ancho < 50 or alto < 50:
            return
        c.delete("all")
        uso = self.motor.uso.datos
        hoy = uso.dia()
        dias = uso.totales(hoy, 7)
        arriba, abajo = self.px(16), self.px(32)    # lugar para el valor y para el día y sus pausas
        maximo = max(total for _, total, _ in dias) or 1
        paso = ancho / len(dias)
        media = min(paso * 0.3, self.px(22))
        base = alto - abajo
        for i, (dia, total, rompio) in enumerate(dias):
            x = paso * i + paso / 2
            h = (base - arriba) * total / maximo
            if total > 0:
                c.create_rectangle(x - media, base - max(h, 1), x + media, base, outline="",
                                   fill=BLOQUEADO[1] if rompio else BARRA)
                c.create_text(x, base - h - self.px(2), text=tiempo_corto(total), anchor="s",
                              font=("Segoe UI", 8), fill=GRIS)
            c.create_text(x, alto - self.px(13), text=etiqueta_dia(dia, hoy), anchor="s",
                          font=("Segoe UI Semibold" if dia == hoy else "Segoe UI", 9), fill="#2B2B2B")
            pausas = (uso.dias.get(dia.isoformat()) or Dia()).pausas
            if pausas:
                c.create_text(x, alto, text=plural(pausas, "pausa", "pausas"), anchor="s",
                              font=("Segoe UI", 8), fill=GRIS)
        c.create_line(0, base, ancho, base, fill="#C8C8C8")

    def _pie(self, texto: str) -> None:
        self.lbl_pie.config(text=texto)

    def _guardar_y_aplicar(self) -> None:
        try:
            self.almacen.guardar()
        except OSError as e:
            messagebox.showerror("No se pudo guardar", str(e), parent=self)
        self._refrescar_listas()
        self._ciclo(repetir=False)

    def _hay_bloqueo(self, permitir_permanente: bool = False) -> bool:
        e = self.almacen.cfg.estado()
        if e.activo and not (permitir_permanente and e.permanente):
            texto = "No puedes quitar elementos mientras el bloqueo está activo. Espera a que termine."
            if e.permanente:
                texto = f"El bloqueo es sin fin. {AYUDA_SIN_FIN}"
            messagebox.showwarning("Bloqueo activo", texto, parent=self)
            return True
        return False

    def _perfil_bloqueado(self, nombre: str, accion: str = "quitarle elementos") -> bool:
        """Durante un bloqueo no se puede quitar nada de un perfil en uso ni borrarlo (de los demás
        perfiles, sí). True si `nombre` está en uso (y avisa)."""
        e = self.almacen.cfg.estado()
        if not perfil_en_uso(e, nombre):
            return False
        texto = (f"El perfil «{self.almacen.cfg.perfil(nombre).nombre}» está bloqueando ahora: no puedes "
                 f"{accion} hasta que termine el bloqueo.")
        if e.permanente:
            texto += f"\n\n{AYUDA_SIN_FIN}"
        messagebox.showwarning("Bloqueo activo", texto, parent=self)
        return True

    def _ya_hay_bloqueo_mas_largo(self, actual: Estado, fin: datetime, ahora: datetime) -> bool:
        if actual.activo and (actual.permanente or actual.hasta is None or actual.hasta >= fin):
            texto = f"El bloqueo actual ya sigue {hasta_texto(actual, ahora)}."
            if actual.permanente:
                texto += f"\n\n{AYUDA_SIN_FIN}"
            messagebox.showinfo("Ya hay un bloqueo más largo", texto, parent=self)
            return True
        return False

    # ---------------------------------------------------------------- avisos
    def _avisar(self, nombre: str, ahora: datetime) -> None:
        """Se cerró la app `nombre`: por un bloqueo o porque su límite diario la bloquea."""
        clave = nombre.lower()
        app = objetivo("app", clave)
        limite = limite_que_bloquea(self.motor.agotados, app)
        de_listas = self.almacen.cfg.objetivos_de_listas(self.estado.perfiles)
        if limite and not (self.estado.activo and app in de_listas):
            titulo, texto = aviso_agotado(limite, self.motor.uso.datos)
            self._pie(f"{ahora:%H:%M:%S} · Se cerró {nombre}. {titulo}.")
            self._toast(f"app:{clave}", titulo, self._con_pausa(app, texto, ahora), ahora)
            return
        self._pie(f"{ahora:%H:%M:%S} · Se cerró {nombre} porque está bloqueado.")
        texto = f"El bloqueo sigue {hasta_texto(self.estado, ahora)}." if self.estado.activo else None
        self._toast(f"app:{clave}", f"{nombre} está bloqueado", self._con_pausa(app, texto, ahora), ahora)

    def _toast(self, clave: str, titulo: str, texto: str | None, ahora: datetime,
               colores: tuple[str, str] = BLOQUEADO) -> None:
        """Aviso flotante abajo a la derecha. El mismo aviso no se repite antes de 20 s."""
        ultimo = self._avisos.get(clave)
        if ultimo and 0 <= (ahora - ultimo).total_seconds() < 20:
            return
        self._avisos[clave] = ahora
        self._cerrar_toast(self.toast)
        fondo, color = colores
        t = tk.Toplevel(self)
        self.toast = t
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        borde = tk.Frame(t, bg=color, padx=2, pady=2)
        borde.pack()
        caja = tk.Frame(borde, bg=fondo, padx=16, pady=10)
        caja.pack()
        tk.Label(caja, text=titulo, bg=fondo, fg=color, font=("Segoe UI Semibold", 11)).pack(anchor="w")
        if texto:
            tk.Label(caja, text=texto, bg=fondo, fg="#3A3A3A", font=("Segoe UI", 10)).pack(anchor="w")
        t.update_idletasks()
        x = t.winfo_screenwidth() - t.winfo_reqwidth() - self.px(24)
        y = t.winfo_screenheight() - t.winfo_reqheight() - self.px(72)
        if self.cuenta.visible and self.almacen.cfg.cuenta.posicion == "abajo_der":
            y -= self.cuenta.alto() + self.px(8)   # encima de la cuenta regresiva, sin taparla
        t.geometry(f"+{x}+{y}")
        t.after(4500, lambda: self._cerrar_toast(t))

    def _cerrar_toast(self, t: tk.Toplevel | None) -> None:
        if t is None:
            return
        try:
            t.destroy()
        except tk.TclError:
            pass
        if self.toast is t:
            self.toast = None

    # -------------------------------------------------------------- acciones
    def _perfil_de_sesion(self, ahora: datetime) -> Perfil:
        """El perfil de la sesión: el elegido o, si ya hay una sesión, el suyo (extenderla no lo cambia:
        pasar a otro perfil dejaría libre lo que bloqueaba)."""
        cfg = self.almacen.cfg
        fin = cfg.fin_sesion()
        if fin and fin > ahora:
            return cfg.perfil(cfg.sesion_perfil)
        return cfg.perfil(self.var_perfil_sesion.get())

    def _iniciar_sesion(self) -> None:
        minutos = minutos_elegidos(self.var_horas.get(), self.var_minutos.get())
        if minutos is None:
            messagebox.showwarning("Duración no válida",
                                   "Elige entre 1 minuto y 24 horas (los minutos van de 0 a 59).", parent=self)
            return
        cfg = self.almacen.cfg
        ahora = datetime.now().replace(microsecond=0)
        perfil = self._perfil_de_sesion(ahora)
        if perfil.vacio():
            messagebox.showinfo("Nada que bloquear", "Primero agrega sitios web, partes de sitios o "
                                f"aplicaciones a las listas{del_perfil(cfg, perfil.nombre)}.", parent=self)
            return
        fin = ahora + timedelta(minutes=minutos)
        # Lo que cuenta es hasta cuándo ya está bloqueado ese perfil (otro perfil bloqueado no lo cubre).
        if self._ya_hay_bloqueo_mas_largo(cfg.estado(ahora, perfil.nombre), fin, ahora):
            return
        # Fin real: si al terminar la sesión sigue un horario sin pausa, dura hasta el fin de ese.
        previsto = replace(cfg, sesion_fin=fin.isoformat(timespec="seconds"),
                           sesion_perfil=perfil.nombre).estado(ahora, perfil.nombre)
        texto = (f"Se bloquearán {texto_listas(perfil)}{del_perfil(cfg, perfil.nombre)} durante "
                 f"{texto_minutos(minutos)}, hasta {cuando(fin, ahora)}.")
        if previsto.permanente or (previsto.hasta and previsto.hasta > fin):
            texto += (f"\nJusto después sigue un horario, así que el bloqueo durará "
                      f"{hasta_texto(previsto, ahora)}.")
        if not messagebox.askyesno(
                "Confirmar bloqueo",
                f"{texto}\n\nNo podrás detenerlo, quitar elementos de esas listas ni cerrar el programa "
                "hasta entonces.\n\n¿Empezar?", icon="warning", parent=self):
            return
        # El fin se calcula al confirmar, no al abrir el diálogo: este pudo quedar abierto un rato.
        ahora = datetime.now().replace(microsecond=0)
        fin = ahora + timedelta(minutes=minutos)
        perfil = self._perfil_de_sesion(ahora)
        if self._ya_hay_bloqueo_mas_largo(cfg.estado(ahora, perfil.nombre), fin, ahora):
            return
        cfg.sesion_fin = fin.isoformat(timespec="seconds")
        cfg.sesion_perfil = perfil.nombre
        self._guardar_y_aplicar()
        self._pie(f"Bloqueo iniciado {hasta_texto(cfg.estado(ahora, perfil.nombre), ahora)}.")

    # ----------------------------------------------------------- Pomodoro
    def _boton_pomodoro(self) -> None:
        if self.almacen.cfg.pomodoro.corriendo(datetime.now()):
            self._parar_pomodoro()
        else:
            self._empezar_pomodoro()

    def _empezar_pomodoro(self) -> None:
        """Empieza el Pomodoro con sus ajustes (empezar siempre se puede: solo endurece)."""
        cfg = self.almacen.cfg
        p = cfg.pomodoro
        ahora = datetime.now().replace(microsecond=0)
        if p.corriendo(ahora):
            return
        perfil = cfg.perfil(p.perfil)
        if perfil.vacio():
            messagebox.showinfo("Nada que bloquear", "Primero agrega sitios web, partes de sitios o aplicaciones "
                                f"a las listas{del_perfil(cfg, perfil.nombre)}, o elige otro perfil en "
                                "«Ajustar…».", parent=self)
            return
        fin = ahora + timedelta(minutes=p.duracion())
        largo = f" (cada 4 enfoques, uno de {texto_minutos(p.descanso_largo)})" if p.ciclos > 4 else ""
        texto = (f"Se bloquearán {texto_listas(perfil)}{del_perfil(cfg, perfil.nombre)} durante "
                 f"{plural(p.ciclos, 'enfoque', 'enfoques')} de {texto_minutos(p.enfoque)}, con descansos de "
                 f"{texto_minutos(p.descanso)}{largo}. Termina {cuando(fin, ahora)}.\n\n"
                 "No podrás pararlo durante un enfoque ni cerrar el programa mientras dure (en un descanso "
                 "sí puedes pararlo).\n\n¿Empezar?")
        if not messagebox.askyesno("Empezar Pomodoro", texto, icon="warning", parent=self):
            return
        ahora = datetime.now().replace(microsecond=0)   # al confirmar, como la sesión
        if p.corriendo(ahora):
            return
        p.inicio = ahora.isoformat(timespec="seconds")
        self._guardar_y_aplicar()
        self._pie(f"Pomodoro iniciado: enfoque 1 de {p.ciclos} hasta las "
                  f"{ahora + timedelta(minutes=p.enfoque):%H:%M}.")

    def _parar_pomodoro(self) -> None:
        """Parar solo se puede en un descanso (un enfoque, como una sesión, no se corta)."""
        p = self.almacen.cfg.pomodoro
        if not p.corriendo(datetime.now()):
            return
        if not p.se_puede_parar(datetime.now()):
            messagebox.showwarning("Enfoque en curso", "Un enfoque no se puede parar. Podrás parar el Pomodoro "
                                   "en el próximo descanso.", parent=self)
            return
        if not messagebox.askyesno("Parar Pomodoro", "¿Parar el Pomodoro? No se harán los enfoques que faltan.",
                                   parent=self):
            return
        if not p.se_puede_parar(datetime.now()):   # mientras preguntaba pudo empezar otro enfoque
            messagebox.showwarning("Enfoque en curso", "Ya empezó otro enfoque: no se puede parar.", parent=self)
            return
        p.inicio = None
        self._guardar_y_aplicar()
        self._pie("Pomodoro parado.")

    def _ajustar_pomodoro(self) -> None:
        if self.almacen.cfg.pomodoro.corriendo(datetime.now()):
            self._pie("Los ajustes del Pomodoro se cambian cuando no está corriendo.")
            return
        DialogoPomodoro(self)

    def _guardar_pomodoro(self, nuevo: Pomodoro) -> bool:
        """Guarda los ajustes del Pomodoro: solo sin un Pomodoro corriendo. True si se guardaron."""
        cfg = self.almacen.cfg
        if cfg.pomodoro.corriendo(datetime.now()):
            messagebox.showwarning("Pomodoro en curso", "Puedes cambiar sus ajustes cuando termine, o "
                                   "si lo paras en un descanso.", parent=self)
            return False
        cfg.pomodoro = replace(nuevo, inicio=None)
        self._guardar_y_aplicar()
        self._pie(f"Pomodoro: {texto_pomodoro(cfg.pomodoro, datetime.now(), cfg)}")
        return True

    # ---------------------------------------------------- pausa consciente
    def _abrir_pausa(self) -> None:
        if not self.almacen.cfg.pausa.activa:
            self._pie("La pausa consciente está desactivada (puedes activarla en Ajustes).")
            return
        DialogoPausa(self)

    def _pausar(self, clave: str) -> bool:
        """Pausa `clave` (ya se esperaron los 30 s y se escribió la frase). True si se pudo."""
        cfg, uso = self.almacen.cfg, self.motor.uso.datos
        ahora = datetime.now()
        fin = pausa.pausar(cfg, uso, clave, ahora)
        if fin is None:
            messagebox.showwarning("No se puede pausar", f"{nombre_objetivo(clave)} ya no se puede pausar: "
                                   "puede que ya no esté bloqueado, que lo bloquee un enfoque del Pomodoro o "
                                   "que no te queden pausas hoy.", parent=self)
            return False
        # Los otros dominios del mismo servicio (X y Twitter) se pausan junto con él.
        juntos = sorted(c for c in pausa.del_mismo_servicio(clave) if uso.pausas_activas.get(c) == fin)
        self.motor.guardar_uso()
        self._ciclo(repetir=False)
        self._pie(f"Pausa de {minutos_corto(cfg.pausa.minutos)} para "
                  f"{unir([nombre_objetivo(c) for c in [clave, *juntos]])}, hasta las {fin:%H:%M}.")
        return True

    def _guardar_pausa(self) -> None:
        """Guarda los ajustes de la pausa. Desactivarla o bajarla siempre se puede; activarla o subirla
        es aflojar (ver no_se_puede_aflojar_pausa)."""
        cfg = self.almacen.cfg
        nuevo, error = pausa_elegida(self.var_pausa_activa.get(), self.var_pausa_por_dia.get(),
                                     self.var_pausa_minutos.get())
        if error or nuevo is None:
            messagebox.showwarning("Revisa la pausa consciente", error or ERROR_PAUSA, parent=self)
            self._mostrar_ajustes_pausa()
            return
        if nuevo == cfg.pausa:
            return
        if afloja_pausa(cfg.pausa, nuevo):
            motivo = no_se_puede_aflojar_pausa(cfg, self.motor.uso.datos, datetime.now())
            if motivo:
                messagebox.showwarning("No se puede aflojar ahora", motivo, parent=self)
                self._mostrar_ajustes_pausa()
                return
        cfg.pausa = nuevo
        self._guardar_y_aplicar()
        self._pie("Pausa consciente: " + (f"{plural(nuevo.por_dia, 'pausa', 'pausas')} por día de "
                                          f"{minutos_corto(nuevo.minutos)}." if nuevo.activa else "desactivada."))

    # ------------------------------------------------------------ perfiles
    def _nuevo_perfil(self) -> None:
        nombre = simpledialog.askstring("Nuevo perfil", "Nombre del perfil (por ejemplo «Trabajo»):", parent=self)
        if nombre is None:
            return
        perfil, error = self.almacen.cfg.agregar_perfil(nombre)
        if error or perfil is None:
            messagebox.showwarning("No se puede crear el perfil", error or ERROR_NOMBRE_PERFIL, parent=self)
            return
        self.var_perfil.set(perfil.nombre)
        self._guardar_y_aplicar()
        self._pie(f"Perfil creado: {perfil.nombre}. Agrégale sitios y aplicaciones.")

    def _renombrar_perfil(self) -> None:
        """Renombrar siempre se puede (no afloja): los horarios, la sesión y el Pomodoro lo siguen usando."""
        cfg = self.almacen.cfg
        perfil = self._perfil_elegido()
        viejo = perfil.nombre
        nuevo = simpledialog.askstring("Renombrar perfil", f"Nuevo nombre para «{viejo}»:", initialvalue=viejo,
                                       parent=self)
        if nuevo is None:
            return
        error = cfg.renombrar_perfil(viejo, nuevo)
        if error:
            messagebox.showwarning("No se puede renombrar", error, parent=self)
            return
        for var in (self.var_perfil, self.var_perfil_sesion, self.var_perfil_horario):
            if mismo_perfil(var.get(), viejo):
                var.set(perfil.nombre)
        self._guardar_y_aplicar()
        self._pie(f"Perfil renombrado: {viejo} → {perfil.nombre}.")

    def _borrar_perfil(self) -> None:
        """Borrar un perfil: nunca el último, ni uno en uso durante un bloqueo. Lo que lo usaba pasa al
        primero de los que quedan."""
        cfg = self.almacen.cfg
        perfil = self._perfil_elegido()
        if len(cfg.perfiles) == 1:
            messagebox.showinfo("Borrar perfil", "Siempre tiene que haber al menos un perfil.", parent=self)
            return
        if self._perfil_bloqueado(perfil.nombre, "borrarlo"):
            return
        primero = next(p for p in cfg.perfiles if p is not perfil).nombre
        texto = f"¿Borrar el perfil «{perfil.nombre}» con sus listas ({texto_listas(perfil)})?"
        usos = cfg.usos_de_perfil(perfil.nombre)
        if usos:
            texto += f"\n\nLo usa{'n' if len(usos) > 1 else ''} {unir(usos)}: pasará{'n' if len(usos) > 1 else ''} " \
                     f"a usar «{primero}»."
        if not messagebox.askyesno("Borrar perfil", texto, icon="warning", parent=self):
            return
        if self._perfil_bloqueado(perfil.nombre, "borrarlo"):   # mientras preguntaba pudo empezar un bloqueo
            return
        error = cfg.borrar_perfil(perfil.nombre)
        if error:
            messagebox.showwarning("No se puede borrar", error, parent=self)
            return
        self.var_perfil.set(cfg.perfiles[0].nombre)
        self._guardar_y_aplicar()
        self._pie(f"Perfil borrado: {perfil.nombre}.")

    # -------------------------------------------------------------- listas
    def _agregar_sitio(self) -> None:
        texto = self.ent_sitio.get().strip()
        if not texto:
            self.ent_sitio.focus_set()
            return
        sitio = direccion.normalizar_sitio(texto)
        if not sitio:
            messagebox.showwarning("Dirección no válida", f"«{texto}» no parece una dirección web. "
                                   "Ejemplos: youtube.com, reddit.com/r/popular", parent=self)
            return
        if self._agregar_sitios([sitio]):
            self.ent_sitio.delete(0, "end")

    def _agregar_sitios(self, dominios: list[str]) -> bool:
        """Agrega sitios al perfil elegido (agregar siempre se puede)."""
        perfil = self._perfil_elegido()
        nuevos = [d for d in dominios if d not in perfil.sitios]
        if not nuevos:
            self._pie("Ese sitio ya está en la lista.")
            return False
        perfil.sitios = sorted(perfil.sitios + nuevos)
        self._guardar_y_aplicar()
        extra = ""
        if any("/" in d for d in nuevos):
            extra = " Con ruta se bloquea solo esa parte del sitio, en el navegador."
        self._pie(f"Agregado: {', '.join(nuevos)}.{extra}")
        return True

    def _cambiar_parte(self, clave: str) -> None:
        """Marcar una parte la agrega al perfil elegido (siempre se puede); desmarcarla la quita, salvo
        que el perfil esté en uso durante un bloqueo (como quitar un sitio)."""
        perfil, var = self._perfil_elegido(), self.var_partes[clave]
        if var.get():
            if clave not in perfil.partes:
                perfil.partes = sorted(perfil.partes + [clave])
                self._guardar_y_aplicar()
                self._pie(f"Agregado: {PARTES[clave]}.")
            return
        if clave not in perfil.partes:
            return
        if self._perfil_bloqueado(perfil.nombre):
            var.set(True)
            return
        perfil.partes = [p for p in perfil.partes if p != clave]
        self._guardar_y_aplicar()
        self._pie(f"Quitado: {PARTES[clave]}.")

    def _quitar_sitios(self) -> None:
        perfil = self._perfil_elegido()
        if self._perfil_bloqueado(perfil.nombre):
            return
        quitar = {perfil.sitios[i] for i in self.lista_sitios.seleccion() if i < len(perfil.sitios)}
        if not quitar:
            self._pie("Selecciona uno o más sitios para quitar.")
            return
        perfil.sitios = [s for s in perfil.sitios if s not in quitar]
        self._guardar_y_aplicar()

    def _cargar_procesos(self) -> None:
        self.cmb_app["values"] = procesos.nombres_en_ejecucion()

    def _examinar_exe(self) -> None:
        ruta = filedialog.askopenfilename(parent=self, title="Elige el programa que quieres bloquear",
                                          filetypes=[("Programas", "*.exe")],
                                          initialdir=os.environ.get("ProgramFiles", "C:\\"))
        if ruta:
            self.cmb_app.set(ruta)
            self._agregar_app()

    def _agregar_app(self) -> None:
        texto = self.cmb_app.get()
        if not texto.strip():
            self.cmb_app.focus_set()
            return
        nombre, error = procesos.normalizar_app(texto)
        if error or not nombre:
            messagebox.showwarning("No se puede agregar", error or "Nombre no válido.", parent=self)
            return
        perfil = self._perfil_elegido()
        if nombre in perfil.apps:
            self._pie(f"{nombre} ya está en la lista.")
            return
        perfil.apps = sorted(perfil.apps + [nombre])
        self.cmb_app.set("")
        self._guardar_y_aplicar()
        self._pie(f"Agregado: {nombre}.")

    def _quitar_apps(self) -> None:
        perfil = self._perfil_elegido()
        if self._perfil_bloqueado(perfil.nombre):
            return
        quitar = {perfil.apps[i] for i in self.lista_apps.seleccion() if i < len(perfil.apps)}
        if not quitar:
            self._pie("Selecciona una o más aplicaciones para quitar.")
            return
        perfil.apps = [a for a in perfil.apps if a not in quitar]
        self._guardar_y_aplicar()

    def _agregar_horario(self) -> None:
        dias = [i for i, v in enumerate(self.var_dias) if v.get()]
        if not dias:
            messagebox.showwarning("Faltan días", "Marca al menos un día.", parent=self)
            return
        ini, fin = normalizar_hora(self.var_ini.get()), normalizar_hora(self.var_fin.get())
        if not ini or not fin:
            messagebox.showwarning("Hora no válida", "Escribe las horas como HH:MM, por ejemplo 09:00.",
                                   parent=self)
            return
        cfg = self.almacen.cfg
        nuevo = Horario(dias, ini, fin, cfg.perfil(self.var_perfil_horario.get()).nombre)
        if nuevo in cfg.horarios:
            self._pie("Ese horario ya existe.")
            return
        con = replace(cfg, horarios=cfg.horarios + [nuevo])
        if con.horarios_sin_pausa():
            messagebox.showwarning("Horario no permitido", SIN_PAUSA, parent=self)
            return
        ahora = datetime.now()
        antes, despues = cfg.estado(ahora), con.estado(ahora)
        en_curso = nuevo.fin_actual(ahora) is not None
        # También avisa si el horario, aunque no esté en curso, alarga el bloqueo en marcha.
        alarga = (antes.activo and antes.hasta is not None and despues.hasta is not None
                  and despues.hasta > antes.hasta)
        if en_curso or alarga:
            if antes.activo:
                titulo = "El bloqueo se alargará" if alarga else "Bloqueo activo"
                texto = f"Con este horario el bloqueo seguirá {hasta_texto(despues, ahora)}"
            else:
                titulo = "El bloqueo empezará ahora"
                texto = (f"Este horario está en curso: el bloqueo se activará de inmediato "
                         f"{hasta_texto(despues, ahora)}")
            if not messagebox.askyesno(titulo, f"{texto} y no podrás quitarlo antes.\n\n¿Agregarlo?",
                                       icon="warning", parent=self):
                return
        cfg.horarios.append(nuevo)
        self._guardar_y_aplicar()
        self._pie(f"Horario agregado: {texto_horario(nuevo, cfg)}.")

    def _quitar_horarios(self) -> None:
        if self._hay_bloqueo(permitir_permanente=True):
            return
        cfg = self.almacen.cfg
        indices = set(self.lista_horarios.seleccion())
        if not indices:
            self._pie("Selecciona uno o más horarios para quitar.")
            return
        cfg.horarios = [h for i, h in enumerate(cfg.horarios) if i not in indices]
        self._guardar_y_aplicar()

    def _cambiar_perfil_horarios(self) -> None:
        """Les pone a los horarios elegidos el perfil del formulario. A uno en curso, solo si el perfil
        nuevo tiene todo lo del actual (eso endurece): si no, dejaría libre algo bloqueado."""
        cfg = self.almacen.cfg
        indices = set(self.lista_horarios.seleccion())
        if not indices:
            self._pie("Selecciona uno o más horarios para cambiarles el perfil.")
            return
        perfil = cfg.perfil(self.var_perfil_horario.get()).nombre
        elegidos = [h for i, h in enumerate(cfg.horarios) if i in indices and cfg.perfil(h.perfil).nombre != perfil]
        if not elegidos:
            self._pie(f"Esos horarios ya usan el perfil {perfil}.")
            return
        ahora = datetime.now()
        if not all(cfg.se_puede_cambiar_perfil(h, perfil, ahora) for h in elegidos):
            messagebox.showwarning("Horario en curso", "Este horario está en curso: solo puedes pasarlo a un "
                                   "perfil que tenga todo lo del actual. Para otro, espera a que termine.",
                                   parent=self)
            return
        for h in elegidos:
            h.perfil = perfil
        self._guardar_y_aplicar()
        self._pie(f"Ahora {plural(len(elegidos), 'horario usa', 'horarios usan')} el perfil {perfil}.")

    def _no_se_puede_aflojar(self, limites: list[Limite], accion: str) -> bool:
        """Quitar, aumentar o quitarle objetivos a un límite solo se puede sin bloqueo activo y si hoy
        no se agotó ni bloqueó nada. `accion`: "quitar", "aumentar" o "aflojar"."""
        if self.almacen.cfg.estado().activo:
            messagebox.showwarning("Bloqueo activo", f"No puedes {accion} límites mientras el bloqueo "
                                   "está activo. Espera a que termine.", parent=self)
            return True
        uso = self.motor.uso.datos
        usados = [l for l in limites if not uso.se_puede_aflojar(l)]
        if not usados:
            return False
        hoy, dia = uso.hoy, uso.dia()
        agotados = [l.nombre for l in usados
                    if l.clave in hoy.agotados or (l.con_cupo(dia) and uso.agotado(l))]
        choques = [l.nombre for l in usados if l.nombre not in agotados]
        partes = []
        if agotados:
            partes.append(f"Hoy ya se agotó el límite de {', '.join(agotados)}.")
        if choques:
            partes.append(f"Hoy el límite de {', '.join(choques)} ya te bloqueó algo.")
        messagebox.showwarning("Límite usado hoy", " ".join(partes) + f" Podrás {accion} su límite mañana.",
                               parent=self)
        return True

    def _nuevo_limite(self) -> None:
        DialogoLimite(self, None)

    def _editar_limite(self) -> None:
        cfg = self.almacen.cfg
        seleccion = [i for i in self.lista_limites.seleccion() if i < len(cfg.limites)]
        if len(seleccion) != 1:
            self._pie("Selecciona un límite de la lista para cambiarlo.")
            return
        DialogoLimite(self, cfg.limites[seleccion[0]])

    def _guardar_limite(self, nuevo: Limite, antes: Limite | None) -> bool:
        """Agrega `nuevo` o, si viene de cambiar `antes` (o ya hay uno con la misma clave), lo reemplaza.
        Endurecer siempre se puede; aflojar, solo sin bloqueo activo y si hoy no se usó. True si se guardó."""
        cfg = self.almacen.cfg
        cambiando = antes is not None
        antes = cfg.limite(antes.clave if antes else nuevo.clave)   # el que está ahora en la lista
        otro = next((l for l in cfg.limites if l is not antes and l.clave.lower() == nuevo.clave.lower()), None)
        if otro:
            que = f"el grupo {otro.nombre}" if otro.compartido else otro.nombre
            messagebox.showwarning("Ya existe", f"Ya hay un límite para {que}. Selecciónalo en la lista "
                                   "para cambiarlo, o elige otro nombre.", parent=self)
            return False
        if antes == nuevo:
            self._pie("No cambiaste nada." if cambiando else "Ese límite ya existe.")
            return True
        if afloja(antes, nuevo):
            quita = bool(set(antes.objetivos) - set(nuevo.objetivos))
            if self._no_se_puede_aflojar([antes], "aflojar" if quita else "aumentar"):
                return False
        uso = self.motor.uso.datos
        # Si cambia la clave y queda compartido, el límite nuevo sigue con lo que ya llevaba hoy.
        heredar = antes is not None and antes.clave != nuevo.clave and nuevo.compartido
        prueba = uso
        if heredar:
            prueba = copy.deepcopy(uso)
            self._heredar_uso(prueba, antes, nuevo)
        if prueba.agotado(nuevo) and not (antes and uso.agotado(antes)):
            if nuevo.minutos_del_dia(uso.dia()) == 0:
                texto = (f"Con 0 minutos, {nuevo.nombre} queda bloqueado desde ahora y todo el día de hoy. "
                         "Si hoy llegas a usarlo, no podrás quitar el límite hasta mañana.\n\n¿Guardarlo?")
            else:
                if prueba.restantes(nuevo) == 0:
                    texto = f"Hoy ya usaste {nuevo.nombre} {texto_minutos(int(prueba.usados(nuevo) // 60))}"
                else:
                    texto = f"Hoy ya abriste {nuevo.nombre} {plural(prueba.abiertas(nuevo), 'vez', 'veces')}"
                texto += (": con este límite se bloqueará de inmediato hasta mañana y no podrás quitarlo "
                          "hasta entonces.\n\n¿Agregarlo?")
            if not messagebox.askyesno("Se bloqueará ahora", texto, icon="warning", parent=self):
                return False
        if heredar:
            self._heredar_uso(uso, antes, nuevo)
            self.motor.guardar_uso()
        cfg.limites = sorted([l for l in cfg.limites if l is not antes] + [nuevo], key=orden_limite)
        self._guardar_y_aplicar()
        self._pie(f"Límite {'cambiado' if antes else 'agregado'}: {nuevo.nombre}, "
                  f"{valor_limite(nuevo, uso.dia())}.")
        return True

    @staticmethod
    def _heredar_uso(uso: Uso, antes: Limite, nuevo: Limite) -> None:
        if antes.compartido:
            uso.renombrar(antes.clave, nuevo.clave)   # cambió el nombre del grupo
        else:
            uso.heredar_hoy(antes.clave, nuevo.clave)   # un límite simple pasó a ser compartido

    def _quitar_limites(self) -> None:
        cfg = self.almacen.cfg
        quitar = [cfg.limites[i] for i in self.lista_limites.seleccion() if i < len(cfg.limites)]
        if not quitar:
            self._pie("Selecciona uno o más límites para quitar.")
            return
        if self._no_se_puede_aflojar(quitar, "quitar"):
            return
        claves = {l.clave for l in quitar}
        cfg.limites = [l for l in cfg.limites if l.clave not in claves]
        self._guardar_y_aplicar()

    def _cambiar_cuenta(self) -> None:
        """Guarda las opciones de la cuenta regresiva y la muestra un momento para ver cómo queda."""
        tamanos = {v: k for k, v in NOMBRES_TAMANO.items()}
        posiciones = {v: k for k, v in NOMBRES_POSICION.items()}
        cfg = self.almacen.cfg
        cfg.cuenta = AjustesCuenta(
            visible=self.var_cuenta.get(),
            tamano=tamanos.get(self.cmb_cuenta_tamano.get(), cfg.cuenta.tamano),
            posicion=posiciones.get(self.cmb_cuenta_posicion.get(), cfg.cuenta.posicion),
        )
        try:
            self.almacen.guardar()
        except OSError as e:
            messagebox.showerror("No se pudo guardar", str(e), parent=self)
        if cfg.cuenta.visible:
            self._vista_previa_cuenta()
        else:
            self._previa_hasta = 0.0
            self._actualizar_cuenta()
            self._pie("Cuenta regresiva desactivada.")

    def _vista_previa_cuenta(self) -> None:
        self._previa_hasta = time.monotonic() + VISTA_PREVIA_S
        self._actualizar_cuenta()
        texto = "Así se ve la cuenta regresiva."
        if not self.almacen.cfg.cuenta.visible:
            texto += " Está desactivada: marca la casilla para verla mientras usas algo con límite."
        self._pie(texto)

    def _sincronizar_autoinicio(self) -> None:
        if self.modo_prueba:
            return
        activo = autoinicio.esta_activo()
        if activo:
            autoinicio.activar()   # actualiza la ruta por si moviste la carpeta
        self.var_auto.set(activo)
        if self.almacen.cfg.autoinicio != activo:
            self.almacen.cfg.autoinicio = activo
            try:
                self.almacen.guardar()
            except OSError:
                pass

    def _cambiar_autoinicio(self) -> None:
        quiere = self.var_auto.get()
        if not quiere and self.almacen.cfg.estado().activo:
            self.var_auto.set(True)
            self._pie("No puedes desactivar el inicio automático durante un bloqueo.")
            return
        if self.modo_prueba:
            self._pie("Modo prueba: no se modifica el inicio de Windows.")
        else:
            error = autoinicio.activar() if quiere else autoinicio.desactivar()
            if error:
                self.var_auto.set(not quiere)
                messagebox.showerror("No se pudo cambiar el inicio automático", error, parent=self)
                return
        self.almacen.cfg.autoinicio = quiere
        self._guardar_y_aplicar()

    def _al_cerrar(self) -> None:
        estado = self.almacen.cfg.estado()
        if estado.activo:
            extra = f"\n{AYUDA_SIN_FIN}" if estado.permanente else ""
            messagebox.showinfo("Bloqueo activo",
                                f"El bloqueo sigue {hasta_texto(estado, datetime.now())}.{extra}\n"
                                "El Bloqueador se minimizará y seguirá funcionando.", parent=self)
            self.iconify()
            return
        fin_pomodoro = self.almacen.cfg.pomodoro.fin()
        if self.almacen.cfg.pomodoro.corriendo(datetime.now()) and fin_pomodoro:
            messagebox.showinfo("Pomodoro en curso",
                                f"El Pomodoro sigue hasta {cuando(fin_pomodoro, datetime.now())} (puedes pararlo en "
                                "un descanso).\nEl Bloqueador se minimizará y seguirá funcionando.", parent=self)
            self.iconify()
            return
        if self.motor.hay_agotados():
            nombres = ", ".join(l.nombre for l in self.motor.agotados)
            messagebox.showinfo("Límite diario",
                                f"Hoy tus límites diarios bloquean {nombres}.\n"
                                "El Bloqueador se minimizará y seguirá funcionando hasta las 00:00.", parent=self)
            self.iconify()
            return
        self._salir()

    def _salir(self) -> None:
        cfg = self.almacen.cfg
        if cfg.estado().activo or self.motor.hay_agotados() or cfg.pomodoro.corriendo(datetime.now()):
            return
        texto = "¿Cerrar el Bloqueador?"
        if cfg.horarios or cfg.limites:
            que = " ni ".join(x for x, hay in (("tus horarios", cfg.horarios),
                                                ("tus límites diarios", cfg.limites)) if hay)
            texto += f"\n\nMientras esté cerrado no se aplicarán {que}"
            texto += (" (volverá a abrirse cuando inicies sesión en Windows)." if self.var_auto.get() else ".")
        if not messagebox.askyesno("Salir", texto, parent=self):
            return
        try:
            self.motor.liberar()
        except OSError:
            pass
        self.destroy()

    def report_callback_exception(self, exc, val, tb) -> None:  # errores en botones
        registrar_error("".join(traceback.format_exception(exc, val, tb)))
        messagebox.showerror("Error inesperado", f"{val}\n\nLos detalles se guardaron en error.log.",
                             parent=self)
