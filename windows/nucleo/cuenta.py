"""Cuenta regresiva flotante: cuánto le queda hoy a la app, al sitio o al grupo con límite que
está a la vista (o cuántas aperturas lleva, si su límite es solo de aperturas), a la fase del
Pomodoro ("Enfoque 12:34", "Descanso 3:21") y a cada pausa consciente ("discord   Pausa 4:12").

Es una ventanita siempre encima, en una esquina de la pantalla donde está la ventana activa.
No recibe el foco ni los clics: pasan a lo que está debajo.
"""
from __future__ import annotations

import ctypes
import math
import re
import tkinter as tk
import tkinter.font as tkfont
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime

from .config import AjustesCuenta, FasePomodoro, Limite, app_de, nombre_objetivo
from .uso import AVISO_ANTES_S, Uso

AVISO_PAUSA_S = 60   # una pausa se pone roja en su último minuto

NOMBRES_TAMANO = {"chico": "Chico", "mediano": "Mediano", "grande": "Grande"}
NOMBRES_POSICION = {
    "arriba_izq": "Arriba a la izquierda",
    "arriba_der": "Arriba a la derecha",
    "abajo_izq": "Abajo a la izquierda",
    "abajo_der": "Abajo a la derecha",
}
PUNTOS = {"chico": 10, "mediano": 14, "grande": 20}   # tamaño de la letra de cada tamaño
MARGEN = 12              # distancia al borde de la pantalla (px a 100 % de escala)
FONDO = "#202124"
FONDO_AVISO = "#B3261E"  # en los últimos 5 minutos
TEXTO = "#FFFFFF"
OPACIDAD = 0.9


def texto_restante(segundos: float) -> str:
    """'12:34', '1:02:03' o '0:05'. Redondea hacia arriba: muestra 0:01 hasta el último segundo."""
    s = max(0, math.ceil(round(segundos, 3)))
    h, resto = divmod(s, 3600)
    m, s = divmod(resto, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


@dataclass(frozen=True)
class Aperturas:
    """Lo que se muestra de un límite que solo tiene tope de aperturas: '3/10 aperturas'."""
    usadas: int
    tope: int

    def __str__(self) -> str:
        return f"{self.usadas}/{self.tope} {'apertura' if self.tope == 1 else 'aperturas'}"


@dataclass(frozen=True)
class Temporizador:
    """Lo que se muestra del Pomodoro o de una pausa: 'Enfoque 12:34', 'Pausa 4:12'. No se pone
    rojo como un límite; una pausa, solo en su último minuto (`aviso_s`)."""
    etiqueta: str
    segundos: float
    aviso_s: float = 0.0

    def __str__(self) -> str:
        return f"{self.etiqueta} {texto_restante(self.segundos)}"


Linea = tuple[str, "float | Aperturas | Temporizador"]   # (nombre, lo que le queda); nombre "" = sin nombre


def nombre_cuenta(limite: Limite) -> str:
    """'instagram.com', 'discord' (el programa, sin el .exe) o el nombre del grupo."""
    if not limite.compartido:
        return nombre_corto(limite.clave)
    return limite.nombre


def nombre_corto(clave: str) -> str:
    """El nombre de un objetivo para la cuenta: 'instagram.com', 'discord', 'YouTube Shorts'."""
    nombre = nombre_objetivo(clave)
    return nombre[:-4] if app_de(clave) and nombre.endswith(".exe") else nombre


def lineas_temporizadores(fase: FasePomodoro | None, pausas: dict[str, datetime], ahora: datetime) -> list[Linea]:
    """La fase del Pomodoro ('Enfoque 12:34') y cada pausa en curso ('discord   Pausa 4:12'),
    la que termina antes primero."""
    lineas: list[Linea] = []
    if fase is not None:
        lineas.append(("", Temporizador(fase.nombre, (fase.fin - ahora).total_seconds())))
    for clave, fin in sorted(pausas.items(), key=lambda kv: kv[1]):
        restante = (fin - ahora).total_seconds()
        if restante > 0:
            lineas.append((nombre_corto(clave), Temporizador("Pausa", restante, AVISO_PAUSA_S)))
    return lineas


def lineas_cuenta(limites: list[Limite], uso: Uso) -> list[Linea]:
    """(nombre, lo que le queda hoy) de cada límite, el más urgente primero: los que tienen tope de
    tiempo muestran los segundos que quedan; los que solo tienen aperturas, cuántas van."""
    tiempos, aperturas = [], []
    for l in limites:
        restantes = uso.restantes(l)
        tope = l.aperturas_del_dia(uso.dia())
        if restantes is not None:
            tiempos.append((nombre_cuenta(l), restantes))
        elif tope is not None:
            aperturas.append((nombre_cuenta(l), Aperturas(uso.abiertas(l), tope)))
    return (sorted(tiempos, key=lambda x: x[1])
            + sorted(aperturas, key=lambda x: x[1].usadas - x[1].tope, reverse=True))


def texto_valor(valor: float | Aperturas | Temporizador) -> str:
    return str(valor) if isinstance(valor, (Aperturas, Temporizador)) else texto_restante(valor)


def texto_cuenta(lineas: list[Linea]) -> str:
    """'instagram.com   12:34', 'Redes   3/10 aperturas' o 'Enfoque 12:34', una por línea."""
    return "\n".join(f"{nombre}   {texto_valor(valor)}" if nombre else texto_valor(valor)
                     for nombre, valor in lineas)


def con_cifra(texto: str, cifra: str) -> str:
    """`texto` con todas las cifras cambiadas por `cifra` (para medir el ancho más grande)."""
    return re.sub(r"\d", cifra, texto)


def en_aviso(lineas: list[Linea]) -> bool:
    """True si a algún límite le quedan 5 minutos o menos, o está en su última apertura, o a una
    pausa le queda un minuto (la cuenta se pone roja)."""
    def aviso(v) -> bool:
        if isinstance(v, Aperturas):
            return v.usadas >= v.tope
        if isinstance(v, Temporizador):
            return v.aviso_s > 0 and v.segundos <= v.aviso_s
        return v <= AVISO_ANTES_S
    return any(aviso(v) for _, v in lineas)


def posicion_en_area(area: tuple[int, int, int, int], ancho: int, alto: int, posicion: str,
                     margen: int) -> tuple[int, int]:
    """Esquina superior izquierda de la cuenta dentro de `area` (izq, arriba, der, abajo)."""
    izq, arriba, der, abajo = area
    x = izq + margen if posicion.endswith("_izq") else der - ancho - margen
    y = arriba + margen if posicion.startswith("arriba") else abajo - alto - margen
    return max(izq, x), max(arriba, y)


# ----------------------------------------------------------------- Windows
_u32 = ctypes.WinDLL("user32", use_last_error=True)


class _RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", _RECT), ("rcWork", _RECT),
                ("dwFlags", wintypes.DWORD)]


_u32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
_u32.MonitorFromWindow.restype = wintypes.HANDLE
_u32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
_u32.GetMonitorInfoW.restype = wintypes.BOOL
_u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.GetWindowLongW.restype = wintypes.LONG
_u32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
_u32.SetWindowLongW.restype = wintypes.LONG
_u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, wintypes.UINT]
_u32.SetWindowPos.restype = wintypes.BOOL
_u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.ShowWindow.restype = wintypes.BOOL

_MONITOR_DEFAULTTOPRIMARY = 1
_MONITOR_DEFAULTTONEAREST = 2
_GWL_EXSTYLE = -20
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TRANSPARENT = 0x00000020     # los clics pasan a la ventana de abajo
_WS_EX_TOOLWINDOW = 0x00000080      # no aparece en la barra de tareas ni en Alt+Tab
_WS_EX_LAYERED = 0x00080000
_WS_EX_NOACTIVATE = 0x08000000      # nunca recibe el foco
_HWND_TOPMOST = -1
_SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOACTIVATE, _SWP_SHOWWINDOW = 0x0001, 0x0002, 0x0010, 0x0040
_SW_HIDE = 0


def area_trabajo(hwnd: int | None) -> tuple[int, int, int, int] | None:
    """Área útil (sin la barra de tareas) de la pantalla donde está `hwnd`, o de la principal."""
    flags = _MONITOR_DEFAULTTONEAREST if hwnd else _MONITOR_DEFAULTTOPRIMARY
    monitor = _u32.MonitorFromWindow(hwnd or None, flags)
    if not monitor:
        return None
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(_MONITORINFO)
    if not _u32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return None
    r = info.rcWork
    return r.left, r.top, r.right, r.bottom


class CuentaFlotante:
    """La ventanita de la cuenta regresiva. Se crea oculta y solo cambia de texto, lugar y
    visibilidad sin activarse, para no quitarle nunca el foco a lo que estás usando."""

    def __init__(self, raiz: tk.Tk, escala: float = 1.0):
        self.escala = escala
        self.visible = False
        self._fuentes: dict[int, tuple[tkfont.Font, str]] = {}   # puntos -> (fuente, su cifra más ancha)
        self.t = tk.Toplevel(raiz)
        self.t.overrideredirect(True)
        self.t.geometry("+-32000+-32000")
        try:
            self.t.attributes("-alpha", OPACIDAD)
        except tk.TclError:
            pass
        self.lbl = tk.Label(self.t, bg=FONDO, fg=TEXTO, justify="left", anchor="w")
        self.lbl.pack(fill="both", expand=True)
        self.t.update_idletasks()
        try:
            self.hwnd = int(self.t.wm_frame(), 16)
        except (tk.TclError, ValueError):
            self.hwnd = 0
        if self.hwnd:
            estilo = _u32.GetWindowLongW(self.hwnd, _GWL_EXSTYLE)
            _u32.SetWindowLongW(self.hwnd, _GWL_EXSTYLE, estilo | _WS_EX_LAYERED | _WS_EX_TRANSPARENT
                                | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE | _WS_EX_TOPMOST)
            _u32.ShowWindow(self.hwnd, _SW_HIDE)
        else:
            self.t.withdraw()

    def _px(self, n: float) -> int:
        return int(round(n * self.escala))

    def mostrar(self, lineas: list[Linea], ajustes: AjustesCuenta, cerca_de: int | None) -> None:
        """Muestra `lineas` en la esquina elegida de la pantalla donde está la ventana `cerca_de`."""
        fondo = FONDO_AVISO if en_aviso(lineas) else FONDO
        puntos = PUNTOS.get(ajustes.tamano, PUNTOS["mediano"])
        fuente, cifra = self._fuente(puntos)
        texto = texto_cuenta(lineas)
        self.t.configure(bg=fondo)
        self.lbl.configure(text=texto, bg=fondo, font=fuente,
                           padx=self._px(puntos * 0.9), pady=self._px(puntos * 0.4))
        self.t.update_idletasks()
        # Las cifras no miden todas lo mismo: el cuadro se calcula con la más ancha, para que no
        # cambie de ancho (ni se mueva su borde) cada segundo.
        lineas_texto = texto.splitlines() or [""]
        extra = (max(fuente.measure(con_cifra(l, cifra)) for l in lineas_texto)
                 - max(fuente.measure(l) for l in lineas_texto))
        ancho, alto = self.t.winfo_reqwidth() + max(0, extra), self.t.winfo_reqheight()
        area = area_trabajo(cerca_de) or (0, 0, self.t.winfo_screenwidth(), self.t.winfo_screenheight())
        x, y = posicion_en_area(area, ancho, alto, ajustes.posicion, self._px(MARGEN))
        self.t.geometry(f"{ancho}x{alto}+{x}+{y}")
        self.t.update_idletasks()
        if self.hwnd:
            # Encima de todo, sin activarla: Tk la activaría al mostrarla.
            _u32.SetWindowPos(self.hwnd, _HWND_TOPMOST, 0, 0, 0, 0,
                              _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_SHOWWINDOW)
        elif not self.visible:
            self.t.deiconify()
            self.t.attributes("-topmost", True)
        self.visible = True

    def _fuente(self, puntos: int) -> tuple[tkfont.Font, str]:
        if puntos not in self._fuentes:
            fuente = tkfont.Font(root=self.t, family="Segoe UI Semibold", size=puntos)
            self._fuentes[puntos] = (fuente, max("0123456789", key=fuente.measure))
        return self._fuentes[puntos]

    def ocultar(self) -> None:
        if not self.visible:
            return
        if self.hwnd:
            _u32.ShowWindow(self.hwnd, _SW_HIDE)
        else:
            self.t.withdraw()
        self.visible = False

    def alto(self) -> int:
        return self.t.winfo_height() if self.visible else 0
