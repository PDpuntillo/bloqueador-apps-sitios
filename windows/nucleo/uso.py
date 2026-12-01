"""Uso diario e historial de las apps y los sitios que están en tus listas o en algún límite.

Se guarda en uso.json, junto a config.json: el tiempo en primer plano y las aperturas de cada día
(los últimos 56 días), qué límites se agotaron y cuáles bloquearon algo. Solo se mide lo que está
en las listas de bloqueo o en algún límite diario: no se registran otras apps ni las páginas
visitadas. Lo de "hoy" se usa para los límites: cada día es otra entrada, así que vuelven a cero
a las 00:00.

El tiempo cuenta mientras la app o el sitio está en primer plano. En el navegador, un sitio, una
dirección con ruta o una parte (YouTube Shorts...) se reconoce por la dirección de la pestaña
activa (ver direccion.py). Si no se puede leer, los sitios se reconocen por el título de la
pestaña, que casi siempre lleva el nombre del sitio ("Inicio • Instagram", "Video - YouTube",
"Inicio / X"); las rutas y las partes, en ese caso, no se pueden ver.

Formato (segundos):
  {"desde": "2026-12-01", "mejor_racha": 5,
   "dias": {"2026-12-01": {"s": {"app:discord.exe": 123.4, "grupo:Redes": 400.0},
                           "aperturas": {"app:discord.exe": 3, "grupo:Redes": 5},
                           "agotados": ["grupo:Redes"], "choques": ["sitio:x.com"], "pausas": 0,
                           "total": 400.0}}}
"total" es el tiempo en que algo medido estuvo a la vista, contado una vez aunque coincidan varios
objetivos (youtube.com/shorts es de sitio:youtube.com y de parte:youtube_shorts). Los días guardados
antes de que existiera no lo tienen: para ellos se usa la suma de los objetivos.
También se lee el formato viejo {"fecha": "2026-11-20", "segundos": {...}} como ese día.

Las pausas conscientes en curso son estado, no ajustes: van aquí, con la hora en que terminan
(las vencidas se borran), y "pausas" de cada día cuenta las que se usaron:
  "pausas_activas": {"app:discord.exe": "2026-12-01T18:05:00"}
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable

from .config import Limite, app_de, dominio_de
from .direccion import objetivo_coincide, separar_url

NAVEGADORES = frozenset({
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe",
    "chromium.exe", "iexplore.exe", "waterfox.exe", "librewolf.exe", "floorp.exe", "zen.exe",
    "arc.exe", "thorium.exe", "yandex.exe", "browser.exe",
})
AVISO_ANTES_S = 5 * 60    # se avisa cuando quedan 5 minutos
PAUSA_APERTURA_S = 60     # volver antes de este tiempo fuera de primer plano es la misma apertura
DIAS_HISTORIAL = 56       # días que se guardan (8 semanas)
# Penúltima parte de dominios como bbc.co.uk o mercadolibre.com.ar: no es el nombre del sitio.
_SEGUNDO_NIVEL = {"com", "co", "org", "net", "gob", "gov", "edu", "ac", "or", "ne", "go"}
_SEPARADOR = r"[/|•·:\-–—]"


def _fecha(texto: str) -> date | None:
    try:
        return date.fromisoformat(texto)
    except (TypeError, ValueError):
        return None


def _claves(valor) -> list[str]:
    return sorted({str(v) for v in valor}) if isinstance(valor, list) else []


@dataclass
class Dia:
    """Lo medido en un día. Las claves son de objetivos ("app:discord.exe") o de límites
    compartidos ("grupo:Redes")."""
    s: dict[str, float] = field(default_factory=dict)          # segundos en primer plano
    aperturas: dict[str, int] = field(default_factory=dict)    # veces que pasó a primer plano
    agotados: list[str] = field(default_factory=list)          # límites con cupo que se acabaron
    choques: list[str] = field(default_factory=list)           # límites que bloquearon algo
    pausas: int = 0                                            # pausas conscientes usadas (fase 3)
    total: float | None = None   # segundos con algo medido a la vista (None: día de antes de que existiera)

    def suma_objetivos(self) -> float:
        """El total como se calculaba antes: la suma de los objetivos (sin los grupos, que repetirían
        el mismo tiempo). Cuenta dos veces lo que coincide con dos objetivos a la vez."""
        return sum(v for k, v in self.s.items() if not k.startswith("grupo:"))

    def tiempo_total(self) -> float:
        return self.suma_objetivos() if self.total is None else self.total

    def a_dict(self) -> dict:
        d = {"s": {k: round(v, 1) for k, v in sorted(self.s.items())},
             "aperturas": dict(sorted(self.aperturas.items())),
             "agotados": sorted(self.agotados), "choques": sorted(self.choques), "pausas": self.pausas}
        if self.total is not None:
            d["total"] = round(self.total, 1)
        return d

    @classmethod
    def desde_dict(cls, d) -> "Dia":
        if not isinstance(d, dict):
            return cls()
        s, aperturas = {}, {}
        for k, v in dict(d.get("s") or {}).items():
            try:
                if float(v) > 0:
                    s[str(k)] = float(v)
            except (TypeError, ValueError):
                continue
        for k, v in dict(d.get("aperturas") or {}).items():
            try:
                if int(v) > 0:
                    aperturas[str(k)] = int(v)
            except (TypeError, ValueError):
                continue
        try:
            pausas = max(0, int(d.get("pausas") or 0))
        except (TypeError, ValueError):
            pausas = 0
        try:
            total = None if d.get("total") is None else max(0.0, float(d["total"]))
        except (TypeError, ValueError):
            total = None
        return cls(s, aperturas, _claves(d.get("agotados")), _claves(d.get("choques")), pausas, total)


@dataclass
class Uso:
    fecha: str = ""                                     # hoy ("AAAA-MM-DD"): el día del último paso
    dias: dict[str, Dia] = field(default_factory=dict)  # "AAAA-MM-DD" -> lo de ese día
    desde: str = ""                                     # primer día con historial (para no inventar rachas)
    mejor_racha: int = 0                                # la mejor racha de días completos
    # Pausas conscientes en curso: objetivo ("app:discord.exe") -> cuándo termina su pausa.
    pausas_activas: dict[str, datetime] = field(default_factory=dict)
    # En memoria, no se guardan: el momento del último paso y la última vez que cada clave estuvo
    # en primer plano (para saber si una vuelta es una apertura nueva).
    ahora: datetime | None = field(default=None, compare=False, repr=False)
    vista: dict[str, datetime] = field(default_factory=dict, compare=False, repr=False)

    # ------------------------------------------------------------- el día de hoy
    def al_dia(self, ahora: date | datetime) -> bool:
        """Pasa al día de `ahora` (si cambió, empieza una entrada nueva y borra lo de hace más de
        56 días). True si cambió el día."""
        if isinstance(ahora, datetime):
            self.ahora = ahora
            hoy = ahora.date()
        else:
            hoy = ahora
        if self.fecha == hoy.isoformat():
            return False
        self.fecha = hoy.isoformat()
        if not self.desde:
            self.desde = self.fecha
        self.dias.setdefault(self.fecha, Dia())
        self.podar(hoy)
        self.actualizar_mejor(hoy)
        return True

    def dia(self) -> date:
        """La fecha de hoy según el último paso."""
        return _fecha(self.fecha) or date.today()

    @property
    def hoy(self) -> Dia:
        if not self.fecha:
            return Dia()
        return self.dias.setdefault(self.fecha, Dia())

    def segundos(self, clave: str) -> float:
        return self.hoy.s.get(clave, 0.0)

    def usados(self, limite: Limite) -> float:
        """Segundos usados hoy de lo que cubre el límite."""
        return self.segundos(limite.clave)

    def abiertas(self, limite: Limite) -> int:
        """Aperturas de hoy de lo que cubre el límite."""
        return self.hoy.aperturas.get(limite.clave, 0)

    def restantes(self, limite: Limite) -> float | None:
        """Segundos que le quedan hoy, o None si hoy no tiene tope de tiempo."""
        minutos = limite.minutos_del_dia(self.dia())
        return None if minutos is None else max(0.0, minutos * 60 - self.usados(limite))

    def aperturas_restantes(self, limite: Limite) -> int | None:
        tope = limite.aperturas_del_dia(self.dia())
        return None if tope is None else max(0, tope - self.abiertas(limite))

    def en_apertura(self, clave: str) -> bool:
        """True si `clave` estuvo en primer plano hace menos de 60 s (la apertura sigue en curso)."""
        ultima = self.vista.get(clave)
        return (ultima is not None and self.ahora is not None
                and 0 <= (self.ahora - ultima).total_seconds() < PAUSA_APERTURA_S)

    def agotado(self, limite: Limite) -> bool:
        """True si hoy el límite bloquea sus objetivos: tiene 0 minutos, se acabó su tiempo, o usó
        todas sus aperturas y lleva al menos 60 s fuera de primer plano."""
        restantes = self.restantes(limite)
        if restantes is not None and restantes <= 0:
            return True
        quedan = self.aperturas_restantes(limite)
        return quedan == 0 and not self.en_apertura(limite.clave)

    def se_puede_aflojar(self, limite: Limite) -> bool:
        """Subir o quitar un límite solo se puede si hoy no se agotó ni bloqueó nada (los de 0 minutos
        que no bloquearon nada sí se pueden quitar). Lo del bloqueo activo se revisa aparte."""
        hoy = self.hoy
        if limite.clave in hoy.agotados or limite.clave in hoy.choques:
            return False
        return not (limite.con_cupo(self.dia()) and self.agotado(limite))

    # ------------------------------------------------------------- registrar
    def sumar(self, limite: Limite | str, segundos: float) -> None:
        clave = limite if isinstance(limite, str) else limite.clave
        self.hoy.s[clave] = self.hoy.s.get(clave, 0.0) + segundos

    def registrar(self, claves: Iterable[str], ahora: datetime, segundos: float,
                  sin_apertura: Iterable[str] = ()) -> set[str]:
        """Las `claves` estuvieron en primer plano los últimos `segundos` y siguen ahí en `ahora`:
        les suma el tiempo y, a las que vuelven después de 60 s o más fuera (o por primera vez en el
        día), una apertura. Al total del día le suma los `segundos` una sola vez, aunque sean varias
        claves. Devuelve las claves con una apertura nueva.

        A las de `sin_apertura` (límites agotados que se ven por una pausa consciente) solo les suma
        el tiempo: ni una apertura ni la marca de "a la vista", para que la pausa no las desagote."""
        hoy, nuevas = self.hoy, set()
        claves, sin_apertura = set(claves), set(sin_apertura)
        if claves and segundos > 0:
            # Un día empezado antes de que existiera el total sigue desde la suma de antes.
            hoy.total = (hoy.suma_objetivos() if hoy.total is None else hoy.total) + segundos
        for clave in claves:
            if segundos > 0:
                hoy.s[clave] = hoy.s.get(clave, 0.0) + segundos
            if clave in sin_apertura:
                continue
            ultima = self.vista.get(clave)
            if (hoy.aperturas.get(clave, 0) == 0 or ultima is None
                    or not 0 <= (ahora - ultima).total_seconds() < PAUSA_APERTURA_S):
                hoy.aperturas[clave] = hoy.aperturas.get(clave, 0) + 1
                nuevas.add(clave)
            self.vista[clave] = ahora
        return nuevas

    def marcar(self, lista: str, clave: str) -> bool:
        """Agrega `clave` a la lista "agotados" o "choques" de hoy. True si no estaba."""
        claves = getattr(self.hoy, lista)
        if clave in claves:
            return False
        claves.append(clave)
        return True

    def heredar_hoy(self, vieja: str, nueva: str) -> None:
        """Un límite cambió de clave (uno simple pasó a ser compartido): el nuevo empieza el día con
        lo que ya llevaba el viejo, para que el cambio no regale tiempo ni aperturas."""
        hoy = self.hoy
        if vieja in hoy.s:
            hoy.s[nueva] = max(hoy.s.get(nueva, 0.0), hoy.s[vieja])
        if vieja in hoy.aperturas:
            hoy.aperturas[nueva] = max(hoy.aperturas.get(nueva, 0), hoy.aperturas[vieja])
        for lista in (hoy.agotados, hoy.choques):
            if vieja in lista and nueva not in lista:
                lista.append(nueva)
        if vieja in self.vista:
            self.vista[nueva] = max(self.vista.get(nueva, self.vista[vieja]), self.vista[vieja])

    def renombrar(self, vieja: str, nueva: str) -> None:
        """Un grupo cambió de nombre: su historial pasa al nombre nuevo (renombrar no afloja)."""
        for dia in self.dias.values():
            if vieja in dia.s:
                dia.s[nueva] = dia.s.get(nueva, 0.0) + dia.s.pop(vieja)
            if vieja in dia.aperturas:
                dia.aperturas[nueva] = dia.aperturas.get(nueva, 0) + dia.aperturas.pop(vieja)
            for lista in (dia.agotados, dia.choques):
                if vieja in lista:
                    lista.remove(vieja)
                    if nueva not in lista:
                        lista.append(nueva)
        if vieja in self.vista:
            self.vista[nueva] = self.vista.pop(vieja)

    # ------------------------------------------------------------- pausas conscientes
    def pausas_hoy(self) -> int:
        """Las pausas conscientes usadas hoy."""
        return self.hoy.pausas

    def pausados(self, ahora: datetime) -> set[str]:
        """Los objetivos con una pausa en curso en `ahora`."""
        return {clave for clave, fin in self.pausas_activas.items() if fin > ahora}

    def pausar(self, clave: str, ahora: datetime, minutos: int, juntos: Iterable[str] = ()) -> datetime:
        """Empieza una pausa de `minutos` para `clave` (y, con el mismo fin, para `juntos`: los otros
        dominios del mismo servicio) y la cuenta en el día como una sola. Devuelve cuándo termina.
        Si un objetivo ya tenía una pausa, la nueva la reemplaza (la interfaz no lo ofrece)."""
        self.al_dia(ahora)
        fin = (ahora + timedelta(minutes=minutos)).replace(microsecond=0)
        for c in (clave, *juntos):
            self.pausas_activas[c] = fin
        self.hoy.pausas += 1
        return fin

    def terminar_pausas(self, ahora: datetime) -> list[str]:
        """Borra las pausas que ya terminaron. Devuelve sus objetivos (vuelven a estar bloqueados)."""
        vencidas = sorted(clave for clave, fin in self.pausas_activas.items() if fin <= ahora)
        for clave in vencidas:
            del self.pausas_activas[clave]
        return vencidas

    def se_puede_aflojar_pausa(self) -> bool:
        """Activar la pausa o darle más pausas o minutos solo se puede en un día en que no se agotó ni
        bloqueó nada ni se usó ninguna pausa (y sin una en curso). Lo del bloqueo activo se revisa aparte."""
        hoy = self.hoy
        return not (hoy.agotados or hoy.choques or hoy.pausas or self.pausas_activas)

    # ------------------------------------------------------------- historial
    def podar(self, hoy: date) -> None:
        """Borra los días de hace más de 56 días. Si alguno de esos cortó la racha, `desde` pasa al
        día siguiente: así la racha no crece por días que ya no están en el historial."""
        primero = hoy - timedelta(days=DIAS_HISTORIAL - 1)
        for clave in list(self.dias):
            d = _fecha(clave)
            if d is None or d < primero:
                dia = self.dias.pop(clave)
                if d is not None and dia.agotados:
                    siguiente = (d + timedelta(days=1)).isoformat()
                    self.desde = max(self.desde, siguiente) if self.desde else siguiente

    def racha(self, hoy: date) -> int:
        """Días seguidos, hasta `hoy` inclusive, sin agotar ningún límite con cupo. Hoy cuenta
        mientras no se agote nada."""
        inicio = _fecha(self.desde) or hoy
        for clave, dia in self.dias.items():
            d = _fecha(clave)
            if d is not None and d <= hoy and dia.agotados:
                inicio = max(inicio, d + timedelta(days=1))
        return max(0, (hoy - inicio).days + 1)

    def actualizar_mejor(self, hoy: date) -> None:
        """Guarda como mejor racha la que llega hasta ayer, si es mayor (ayer ya terminó)."""
        self.mejor_racha = max(self.mejor_racha, self.racha(hoy - timedelta(days=1)))

    def mejor(self, hoy: date) -> int:
        """La mejor racha, contando la de ahora."""
        return max(self.mejor_racha, self.racha(hoy))

    def totales(self, hoy: date, n: int = 7) -> list[tuple[date, float, bool]]:
        """(día, segundos con algo medido a la vista, si cortó la racha) de los últimos `n` días,
        hasta hoy. Usa el "total" de cada día; los días viejos sin él, la suma de los objetivos."""
        filas = []
        for i in range(n - 1, -1, -1):
            d = hoy - timedelta(days=i)
            dia = self.dias.get(d.isoformat()) or Dia()
            filas.append((d, dia.tiempo_total(), bool(dia.agotados)))
        return filas

    def promedio(self, clave: str, hoy: date, n: int = 7) -> float:
        """Segundos por día de `clave` en los últimos `n` días, hasta hoy (sin contar los días
        anteriores al comienzo del historial)."""
        desde = _fecha(self.desde) or hoy
        dias = [hoy - timedelta(days=i) for i in range(n)]
        dias = [d for d in dias if d >= desde] or [hoy]
        return sum((self.dias.get(d.isoformat()) or Dia()).s.get(clave, 0.0) for d in dias) / len(dias)

    # ------------------------------------------------------------- disco
    def a_dict(self) -> dict:
        return {"desde": self.desde, "mejor_racha": self.mejor_racha,
                "dias": {k: v.a_dict() for k, v in sorted(self.dias.items())},
                "pausas_activas": {k: v.isoformat(timespec="seconds")
                                   for k, v in sorted(self.pausas_activas.items())}}

    @classmethod
    def desde_dict(cls, d: dict) -> "Uso":
        if "dias" not in d and "segundos" in d:   # formato viejo: solo el uso de un día
            fecha = str(d.get("fecha", ""))
            if _fecha(fecha) is None:
                return cls()
            return cls(dias={fecha: Dia.desde_dict({"s": d.get("segundos")})})
        dias = {}
        for k, v in dict(d.get("dias") or {}).items():
            if _fecha(str(k)) is not None:
                dias[str(k)] = Dia.desde_dict(v)
        try:
            mejor = max(0, int(d.get("mejor_racha") or 0))
        except (TypeError, ValueError):
            mejor = 0
        desde = str(d.get("desde") or "")
        pausas = {}
        activas = d.get("pausas_activas")
        for k, v in (activas.items() if isinstance(activas, dict) else ()):
            try:
                fin = datetime.fromisoformat(v)
            except (TypeError, ValueError):
                continue
            pausas[str(k)] = fin.astimezone().replace(tzinfo=None) if fin.tzinfo else fin
        return cls(dias=dias, desde=desde if _fecha(desde) else "", mejor_racha=mejor, pausas_activas=pausas)


class AlmacenUso:
    """Lee y guarda el uso y el historial en disco."""

    def __init__(self, ruta: str):
        self.ruta = ruta
        self.datos = self._cargar()

    def _cargar(self) -> Uso:
        try:
            with open(self.ruta, encoding="utf-8") as f:
                return Uso.desde_dict(json.load(f))
        except (OSError, ValueError, TypeError, AttributeError):
            return Uso()

    def guardar(self) -> None:
        tmp = self.ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.datos.a_dict(), f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.ruta)


def palabra_clave(dominio: str) -> str:
    """El nombre del sitio: 'instagram.com' -> 'instagram', 'mercadolibre.com.ar' -> 'mercadolibre'."""
    partes = dominio.split(".")[:-1]
    if len(partes) > 1 and partes[-1] in _SEGUNDO_NIVEL:
        partes = partes[:-1]
    return partes[-1] if partes else dominio


def titulo_coincide(dominio: str, titulo: str) -> bool:
    """True si el título de la ventana del navegador parece ser del sitio `dominio`."""
    t = titulo.lower()
    if re.search(rf"(?<![\w.-]){re.escape(dominio)}(?![\w-])", t):   # páginas sin título muestran la dirección
        return True
    nombre = palabra_clave(dominio)
    clave = re.escape(nombre)
    if len(nombre) >= 3:
        return re.search(rf"(?<!\w){clave}(?!\w)", t) is not None
    # Un nombre corto (x.com) se confunde fácil: tiene que ir suelto entre separadores, como en
    # "Inicio / X - Google Chrome". Edge agrega " y 3 páginas más" cuando hay varias pestañas.
    return re.search(rf"(^|{_SEPARADOR})\s*{clave}(?=\s*($|{_SEPARADOR})|\s+\S{{1,3}}\s+\d+\s)", t) is not None


def objetivos_a_la_vista(objetivos: Iterable[str], programa: str, titulo: str,
                         direccion: str | None = None) -> set[str]:
    """Cuáles de `objetivos` corresponden a la ventana en primer plano: las apps por el programa y,
    en un navegador, los sitios, las direcciones con ruta y las partes por la `direccion` de la
    pestaña activa. Si no se pudo leer (o no es una página web), los sitios se reconocen por el
    título de la pestaña, y las rutas y las partes no se ven.
    Una ruta o una parte también hace ver su sitio: youtube.com/shorts es de "sitio:youtube.com"."""
    vista = set()
    navegador = programa in NAVEGADORES
    url = separar_url(direccion) if navegador else None
    for clave in objetivos:
        if app_de(clave) == programa:
            vista.add(clave)
        elif not navegador:
            continue
        elif url is not None:
            if objetivo_coincide(clave, *url):
                vista.add(clave)
        else:
            dominio = dominio_de(clave)
            if dominio and titulo_coincide(dominio, titulo):
                vista.add(clave)
    return vista


def limites_en_uso(limites: list[Limite], programa: str, titulo: str,
                   direccion: str | None = None) -> list[Limite]:
    """Los límites con algún objetivo en la ventana en primer plano."""
    vista = objetivos_a_la_vista({o for l in limites for o in l.objetivos}, programa, titulo, direccion)
    return [l for l in limites if vista.intersection(l.objetivos)]


def claves_a_contar(limites: list[Limite], libres: set[str]) -> set[str]:
    """A qué claves se les suma el uso de este momento: los objetivos a la vista que no están
    bloqueados y los límites compartidos que tienen alguno de ellos (una sola vez por grupo, aunque
    varios de sus objetivos estén a la vista a la vez)."""
    return set(libres) | {l.clave for l in limites if l.compartido and libres.intersection(l.objetivos)}
