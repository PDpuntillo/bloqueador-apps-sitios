"""Configuración del bloqueador: perfiles, horarios, sesión, Pomodoro, límites diarios, pausa
consciente y cuenta regresiva.

Las listas de bloqueo están en perfiles: cada perfil tiene "sitios" (dominios, o direcciones con
ruta como "reddit.com/r/popular"), "apps" ("discord.exe") y "partes" (partes fijas de un sitio,
sin prefijo: "youtube_shorts"). La sesión, cada horario y el Pomodoro bloquean un perfil; lo
bloqueado es la unión de los perfiles de todo lo que está activo. Los límites son de todos.

  {"perfiles": [{"nombre": "Principal", "sitios": [...], "apps": [...], "partes": [...]}],
   "horarios": [{"dias": [0, 1, 2, 3, 4], "inicio": "07:00", "fin": "19:00", "perfil": "Principal"}],
   "sesion_fin": "2026-12-01T18:00:00", "sesion_perfil": "Principal",
   "pomodoro": {"inicio": null, "enfoque": 25, "descanso": 5, "descanso_largo": 15, "ciclos": 4,
                "perfil": "Principal"},
   "pausa": {"activa": true, "por_dia": 3, "minutos": 5}, "limites": [...], ...}

Un config de antes de los perfiles tiene "sitios", "apps" y "partes" arriba: pasan al perfil
"Principal" (y ya no se escriben arriba).

Formato de un límite diario (también se lee el viejo {"tipo", "nombre", "minutos"}):
  {"objetivos": ["sitio:instagram.com", "app:discord.exe"], "grupo": "Redes", "minutos": 30,
   "minutos_finde": 60, "aperturas": 10, "aperturas_finde": null}

Se guarda como JSON en %PROGRAMDATA%\\Bloqueador\\config.json.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, time, timedelta

DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]  # índice = datetime.weekday()
_HORA = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_DIA = 24 * 60
_SEMANA = 7 * _DIA   # minutos de una semana
PRINCIPAL = "Principal"   # el perfil que se crea con las listas de antes
MAX_PERFIL = 30           # largo máximo del nombre de un perfil
# Por qué está bloqueado algo de las listas (Estado.perfiles). Lo que bloquea el enfoque del
# Pomodoro no se puede pausar; lo de la sesión o un horario, sí.
SESION, HORARIO, POMODORO = "sesión", "horario", "Pomodoro"


def carpeta_datos() -> str:
    """Carpeta donde se guardan la configuración y el registro de errores."""
    base = os.environ.get("BLOQUEADOR_DATOS") or os.path.join(
        os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Bloqueador")
    os.makedirs(base, exist_ok=True)
    return base


def registrar_error(texto: str) -> None:
    """Agrega un error al archivo error.log (el programa no tiene consola)."""
    try:
        with open(os.path.join(carpeta_datos(), "error.log"), "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}\n{texto}\n")
    except OSError:
        pass


def normalizar_hora(texto: str) -> str | None:
    """'9:00' -> '09:00'. Devuelve None si el texto no es una hora HH:MM válida."""
    m = _HORA.match(texto.strip())
    if not m:
        return None
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _minutos(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


@dataclass
class Horario:
    dias: list[int]   # 0 = lunes ... 6 = domingo
    inicio: str       # "HH:MM"
    fin: str          # "HH:MM". Si fin <= inicio, termina al día siguiente.
    perfil: str = PRINCIPAL   # el perfil que bloquea (si no existe, el primero)

    def fin_actual(self, ahora: datetime) -> datetime | None:
        """Si el horario está activo en `ahora`, devuelve cuándo termina; si no, None."""
        ini, fin = _minutos(self.inicio), _minutos(self.fin)
        m = ahora.hour * 60 + ahora.minute
        hoy = ahora.weekday()
        medianoche = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
        if ini < fin:
            if hoy in self.dias and ini <= m < fin:
                return medianoche + timedelta(minutes=fin)
            return None
        # Cruza la medianoche (ej. 22:00 -> 07:00), o dura 24 h si inicio == fin.
        if hoy in self.dias and m >= ini:
            return medianoche + timedelta(days=1, minutes=fin)
        if (hoy - 1) % 7 in self.dias and m < fin:
            return medianoche + timedelta(minutes=fin)
        return None

    def proximo_inicio(self, ahora: datetime) -> datetime | None:
        h, m = map(int, self.inicio.split(":"))
        for d in range(8):
            dia = ahora.date() + timedelta(days=d)
            if dia.weekday() in self.dias:
                inicio = datetime.combine(dia, time(h, m))
                if inicio > ahora:
                    return inicio
        return None

    def describir(self) -> str:
        dias = sorted(set(self.dias))
        if dias == list(range(7)):
            texto_dias = "Todos los días"
        elif dias == [0, 1, 2, 3, 4]:
            texto_dias = "Lun a Vie"
        elif dias == [5, 6]:
            texto_dias = "Sáb y Dom"
        else:
            texto_dias = ", ".join(DIAS[d] for d in dias)
        if self.inicio == self.fin == "00:00":
            horas = "todo el día"
        elif self.inicio == self.fin:
            horas = f"24 h desde las {self.inicio}"
        elif _minutos(self.fin) < _minutos(self.inicio):
            horas = f"{self.inicio} → {self.fin} del día siguiente"
        else:
            horas = f"{self.inicio} → {self.fin}"
        return f"{texto_dias}  ·  {horas}"


# ----------------------------------------------------------------- objetivos
# Lo que se puede bloquear, limitar y medir se identifica con una clave de texto:
#   "app:discord.exe"             un programa (el ejecutable, en minúsculas)
#   "sitio:instagram.com"         un sitio (incluye sus subdominios)
#   "sitio:reddit.com/r/popular"  una dirección con ruta (se reconoce por la dirección de la pestaña)
#   "parte:youtube_shorts"        una parte fija de un sitio (ídem; ver direccion.REGLAS_PARTES)
TIPOS_OBJETIVO = ("app", "sitio", "parte")
PARTES = {
    "youtube_shorts": "YouTube Shorts",
    "instagram_reels": "Instagram Reels",
    "facebook_reels": "Facebook Reels",
}
# Los sitios para agregar con un clic, agrupados por servicio. Un servicio puede tener varios
# dominios: pausar uno pausa también los demás (ver pausa.del_mismo_servicio).
SITIOS_RAPIDOS = [
    ("YouTube", ["youtube.com"]),
    ("Instagram", ["instagram.com"]),
    ("TikTok", ["tiktok.com"]),
    ("Facebook", ["facebook.com"]),
    ("X / Twitter", ["x.com", "twitter.com"]),
    ("Reddit", ["reddit.com"]),
    ("Netflix", ["netflix.com"]),
    ("Twitch", ["twitch.tv"]),
]
_DOMINIO = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
_INVALIDOS_APP = set('<>:"/\\|?*')


def objetivo(tipo: str, nombre: str) -> str:
    """("app", "discord.exe") -> "app:discord.exe"."""
    return f"{tipo}:{nombre}"


def separar_objetivo(clave: str) -> tuple[str, str]:
    """"app:discord.exe" -> ("app", "discord.exe")."""
    tipo, _, nombre = clave.partition(":")
    return tipo, nombre


def normalizar_objetivo(clave) -> str | None:
    """La clave en su forma normal ("Sitio:Instagram.com/" -> "sitio:instagram.com"), o None si no vale."""
    if not isinstance(clave, str) or ":" not in clave:
        return None
    tipo, nombre = separar_objetivo(clave.strip())
    tipo, nombre = tipo.strip().lower(), nombre.strip().lower()
    if tipo == "app":   # como en procesos.normalizar_app: puede tener espacios ("league of legends.exe")
        if nombre and not any(c in _INVALIDOS_APP for c in nombre):
            return objetivo("app", nombre)
        return None
    if tipo == "sitio":
        sitio = limpiar_sitio(nombre)
        return objetivo("sitio", sitio) if sitio else None
    if tipo == "parte" and nombre in PARTES:
        return objetivo("parte", nombre)
    return None


def limpiar_sitio(texto) -> str | None:
    """Un sitio guardado en la lista o en un límite, en su forma normal: "Reddit.com/r/Popular/?x=1"
    -> "reddit.com/r/popular" (la ruta en minúsculas, sin "?", "#" ni "/" al final). None si no vale.
    Lo que escribe el usuario (con "https://", etc.) se entiende con direccion.normalizar_sitio."""
    if not isinstance(texto, str):
        return None
    dominio, _, ruta = texto.strip().lower().partition("/")
    if dominio.startswith("www."):
        dominio = dominio[4:]
    if not _DOMINIO.match(dominio):
        return None
    ruta = re.split(r"[?#]", ruta, maxsplit=1)[0].strip().strip("/")
    return f"{dominio}/{ruta}" if ruta else dominio


def nombre_objetivo(clave: str) -> str:
    """Para mostrar: "discord.exe", "instagram.com" o "YouTube Shorts"."""
    tipo, nombre = separar_objetivo(clave)
    return PARTES.get(nombre, nombre) if tipo == "parte" else nombre


def dominio_de(clave: str) -> str | None:
    """El dominio de un objetivo "sitio:dominio" (sin ruta), o None si es otra cosa. Solo esos
    van al archivo hosts: una dirección con ruta no debe bloquear el sitio entero."""
    tipo, nombre = separar_objetivo(clave)
    return nombre if tipo == "sitio" and "/" not in nombre else None


def app_de(clave: str) -> str | None:
    """El programa de un objetivo "app:programa.exe", o None si es otra cosa."""
    tipo, nombre = separar_objetivo(clave)
    return nombre if tipo == "app" else None


# ----------------------------------------------------------------- límites diarios
MAX_MINUTOS_LIMITE = 24 * 60 - 1   # un límite de 24 h no limitaría nada
MAX_APERTURAS = 999
MAX_GRUPO = 40                     # largo máximo del nombre de un límite compartido
_UN_LUNES, _UN_SABADO = date(2026, 11, 16), date(2026, 11, 21)   # para comparar semana y finde


def es_finde(dia: date) -> bool:
    """Sábado o domingo."""
    return dia.weekday() >= 5


def _menor(a: int | None, b: int | None) -> int | None:
    """El más estricto de dos topes (None = sin tope)."""
    if a is None:
        return b
    return a if b is None else min(a, b)


def _mayor(nuevo: int | None, viejo: int | None) -> bool:
    """True si el tope `nuevo` da más margen que `viejo` (None = sin tope = infinito)."""
    if nuevo is None:
        return viejo is not None
    return viejo is not None and nuevo > viejo


@dataclass
class Limite:
    """Tiempo y aperturas permitidos por día de uno o varios objetivos ("app:discord.exe",
    "sitio:instagram.com").

    Con un objetivo es un límite simple; con varios es un límite compartido (un grupo con nombre)
    que suma el tiempo y las aperturas de todos. minutos == 0 deja los objetivos bloqueados todo el
    día. Los valores "_finde" son los del sábado y el domingo (None = igual que de lunes a viernes).
    """
    objetivos: list[str]
    grupo: str | None = None              # nombre del límite compartido; None si es simple
    minutos: int | None = None            # de lunes a viernes; None = sin tope de tiempo
    minutos_finde: int | None = None
    aperturas: int | None = None          # veces por día; None = sin tope de aperturas
    aperturas_finde: int | None = None

    @property
    def compartido(self) -> bool:
        return len(self.objetivos) > 1

    @property
    def clave(self) -> str:
        """Identifica el límite en el registro de uso: la de su objetivo ("app:discord.exe") o,
        si es compartido, "grupo:Redes"."""
        return f"grupo:{self.grupo}" if self.compartido else self.objetivos[0]

    @property
    def nombre(self) -> str:
        """Para mostrar: el nombre del grupo, o el de su objetivo ("instagram.com")."""
        return str(self.grupo) if self.compartido else nombre_objetivo(self.objetivos[0])

    def minutos_del_dia(self, dia: date) -> int | None:
        if es_finde(dia) and self.minutos_finde is not None:
            return self.minutos_finde
        return self.minutos

    def aperturas_del_dia(self, dia: date) -> int | None:
        if es_finde(dia) and self.aperturas_finde is not None:
            return self.aperturas_finde
        return self.aperturas

    def con_cupo(self, dia: date) -> bool:
        """True si ese día es un cupo que se puede agotar (tiempo > 0 o aperturas). Uno de 0 minutos
        es una prohibición: bloquea todo el día pero no corta la racha."""
        return self.minutos_del_dia(dia) != 0

    def distinto_finde(self) -> bool:
        return self.minutos_finde is not None or self.aperturas_finde is not None

    def a_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def desde_dict(cls, d) -> "Limite | None":
        """Lee un límite del formato nuevo o del viejo ({"tipo", "nombre", "minutos"}). None si no vale."""
        if not isinstance(d, dict):
            return None
        try:
            if "objetivos" not in d:   # formato viejo: un límite simple de tiempo
                clave = normalizar_objetivo(f"{d['tipo']}:{d['nombre']}")
                minutos = _numero(d["minutos"], 1, MAX_MINUTOS_LIMITE)
                if clave is None or not clave.startswith(("app:", "sitio:")) or minutos is None:
                    return None
                return cls([clave], minutos=minutos)
            objetivos = sorted({o for o in map(normalizar_objetivo, d["objetivos"]) if o})
            grupo = d.get("grupo")
            grupo = str(grupo).strip() if grupo is not None else ""
            limite = cls(objetivos, grupo or None,
                         _numero(d.get("minutos"), 0, MAX_MINUTOS_LIMITE),
                         _numero(d.get("minutos_finde"), 0, MAX_MINUTOS_LIMITE),
                         _numero(d.get("aperturas"), 1, MAX_APERTURAS),
                         _numero(d.get("aperturas_finde"), 1, MAX_APERTURAS))
        except (KeyError, TypeError, ValueError):
            return None
        return limite.normalizado()

    def normalizado(self) -> "Limite | None":
        """El mismo límite con los valores del finde en None si son iguales a los de la semana,
        y sin nombre de grupo si es simple. None si no es válido."""
        if not self.objetivos or (self.compartido and not self.grupo):
            return None
        if self.minutos is None and self.aperturas is None:
            return None
        return replace(self, objetivos=sorted(set(self.objetivos)),
                       grupo=self.grupo if self.compartido else None,
                       minutos_finde=None if self.minutos_finde == self.minutos else self.minutos_finde,
                       aperturas_finde=None if self.aperturas_finde == self.aperturas else self.aperturas_finde)


def _numero(valor, minimo: int, maximo: int) -> int | None:
    """None si `valor` es None; si no, un entero entre `minimo` y `maximo` (ValueError si no lo es)."""
    if valor is None:
        return None
    if isinstance(valor, bool):
        raise ValueError(valor)
    n = int(valor)
    if not minimo <= n <= maximo:
        raise ValueError(valor)
    return n


def mas_estricto(a: Limite, b: Limite) -> Limite:
    """Une dos límites con la misma clave dejando, en cada valor, el más estricto."""
    def finde(l: Limite, semana: str, fin: str) -> int | None:
        v = getattr(l, fin)
        return getattr(l, semana) if v is None else v
    return Limite(sorted(set(a.objetivos) | set(b.objetivos)), a.grupo,
                  _menor(a.minutos, b.minutos),
                  _menor(finde(a, "minutos", "minutos_finde"), finde(b, "minutos", "minutos_finde")),
                  _menor(a.aperturas, b.aperturas),
                  _menor(finde(a, "aperturas", "aperturas_finde"), finde(b, "aperturas", "aperturas_finde"))
                  ).normalizado() or a


def afloja(antes: Limite | None, despues: Limite | None) -> bool:
    """True si pasar de `antes` a `despues` da más margen: borrar el límite, quitarle objetivos o
    subir, para la semana o para el finde, los minutos o las aperturas (None = sin tope).
    Crear un límite, bajarlo, agregarle objetivos o renombrar el grupo no afloja."""
    if antes is None:
        return False
    if despues is None or set(antes.objetivos) - set(despues.objetivos):
        return True
    return any(_mayor(despues.minutos_del_dia(dia), antes.minutos_del_dia(dia))
               or _mayor(despues.aperturas_del_dia(dia), antes.aperturas_del_dia(dia))
               for dia in (_UN_LUNES, _UN_SABADO))


def orden_limite(limite: Limite) -> tuple:
    """Primero los compartidos; después, por clave (apps, partes y sitios)."""
    return (0 if limite.compartido else 1, limite.clave.lower())


TAMANOS_CUENTA = ("chico", "mediano", "grande")
POSICIONES_CUENTA = ("arriba_izq", "arriba_der", "abajo_izq", "abajo_der")


@dataclass
class AjustesCuenta:
    """La cuenta regresiva flotante que muestra cuánto le queda a lo que tiene límite y está a la vista."""
    visible: bool = True
    tamano: str = "mediano"        # uno de TAMANOS_CUENTA
    posicion: str = "abajo_der"    # una de POSICIONES_CUENTA (siempre una esquina de la pantalla)

    @classmethod
    def desde_dict(cls, d) -> "AjustesCuenta":
        if not isinstance(d, dict):
            return cls()
        tamano, posicion = d.get("tamano"), d.get("posicion")
        return cls(
            visible=bool(d.get("visible", True)),
            tamano=tamano if tamano in TAMANOS_CUENTA else cls.tamano,
            posicion=posicion if posicion in POSICIONES_CUENTA else cls.posicion,
        )


# ----------------------------------------------------------------- perfiles
def normalizar_perfil(texto) -> str | None:
    """El nombre de un perfil sin espacios de más ("  Trabajo   tarde " -> "Trabajo tarde"), o None
    si queda vacío o pasa de 30 caracteres."""
    if not isinstance(texto, str):
        return None
    nombre = " ".join(texto.split())
    return nombre if 0 < len(nombre) <= MAX_PERFIL else None


def mismo_perfil(a: str | None, b: str | None) -> bool:
    """Los nombres de los perfiles no distinguen mayúsculas."""
    return isinstance(a, str) and isinstance(b, str) and a.casefold() == b.casefold()


def _lista(valor) -> list:
    return valor if isinstance(valor, list) else []


ERROR_NOMBRE_PERFIL = f"El nombre del perfil tiene que tener entre 1 y {MAX_PERFIL} caracteres."


@dataclass
class Perfil:
    """Unas listas de bloqueo con nombre ("Principal", "Trabajo", "Noche")."""
    nombre: str
    sitios: list[str] = field(default_factory=list)   # "instagram.com" o, con ruta, "reddit.com/r/popular"
    apps: list[str] = field(default_factory=list)     # "discord.exe"
    partes: list[str] = field(default_factory=list)   # claves de PARTES, sin prefijo: "youtube_shorts"

    def objetivos(self) -> set[str]:
        """Sus sitios, apps y partes como objetivos ("sitio:x.com", "app:discord.exe", "parte:...")."""
        return ({objetivo("sitio", s) for s in self.sitios} | {objetivo("app", a) for a in self.apps}
                | {objetivo("parte", p) for p in self.partes})

    def vacio(self) -> bool:
        return not (self.sitios or self.apps or self.partes)

    def a_dict(self) -> dict:
        return {"nombre": self.nombre, "sitios": list(self.sitios), "apps": list(self.apps),
                "partes": list(self.partes)}

    @classmethod
    def con_listas(cls, nombre: str, d: dict) -> "Perfil":
        """Un perfil con las listas "sitios", "apps" y "partes" de `d`, limpias y ordenadas."""
        partes = {str(p).strip().lower() for p in _lista(d.get("partes"))}
        return cls(nombre,
                   sitios=sorted({s for s in map(limpiar_sitio, _lista(d.get("sitios"))) if s}),
                   apps=sorted({str(a).strip().lower() for a in _lista(d.get("apps")) if str(a).strip()}),
                   partes=sorted(partes & PARTES.keys()))


def _leer_perfiles(d: dict) -> list[Perfil]:
    """Los perfiles del config. Uno de antes de los perfiles tiene las listas arriba: pasan al perfil
    "Principal". Dos con el mismo nombre (sin distinguir mayúsculas) se juntan; sin nombre válido,
    se llama "Perfil N". Siempre hay al menos uno."""
    perfiles: list[Perfil] = []
    for i, p in enumerate(_lista(d.get("perfiles"))):
        if not isinstance(p, dict):
            continue
        nuevo = Perfil.con_listas(normalizar_perfil(p.get("nombre")) or f"Perfil {i + 1}", p)
        igual = next((q for q in perfiles if mismo_perfil(q.nombre, nuevo.nombre)), None)
        if igual is None:
            perfiles.append(nuevo)
        else:   # juntar es lo más estricto: no se pierde nada de lo que bloqueaba
            igual.sitios = sorted(set(igual.sitios) | set(nuevo.sitios))
            igual.apps = sorted(set(igual.apps) | set(nuevo.apps))
            igual.partes = sorted(set(igual.partes) | set(nuevo.partes))
    return perfiles or [Perfil.con_listas(PRINCIPAL, d)]


def unir(palabras: list[str]) -> str:
    """'a', 'a y b' o 'a, b y c'."""
    if len(palabras) < 2:
        return "".join(palabras)
    return ", ".join(palabras[:-1]) + " y " + palabras[-1]


# ----------------------------------------------------------------- Pomodoro
RANGOS_POMODORO = {"enfoque": (5, 180), "descanso": (1, 60), "descanso_largo": (1, 60), "ciclos": (1, 12)}
LARGO_CADA = 4   # cada 4 enfoques, si quedan más, el descanso es el largo


@dataclass(frozen=True)
class FasePomodoro:
    enfoque: bool   # True en un enfoque; False en un descanso
    numero: int     # el número del enfoque (1..ciclos); en un descanso, el del enfoque que acaba de terminar
    ciclos: int
    largo: bool     # un descanso largo
    fin: datetime   # cuándo termina esta fase

    @property
    def nombre(self) -> str:
        return "Enfoque" if self.enfoque else "Descanso"


@dataclass
class Pomodoro:
    """Enfoques y descansos que se alternan. Durante un enfoque bloquea su perfil; en los descansos
    no bloquea nada por sí mismo. La fase se calcula desde `inicio`, así que sobrevive a reinicios.
    Los ajustes quedan guardados como los últimos usados."""
    inicio: str | None = None   # fecha y hora ISO en que empezó; None si no está corriendo
    enfoque: int = 25           # minutos de cada enfoque
    descanso: int = 5           # minutos de cada descanso
    descanso_largo: int = 15
    ciclos: int = 4             # cuántos enfoques
    perfil: str = PRINCIPAL

    def momento_inicio(self) -> datetime | None:
        """El inicio como hora local (sin zona, como sesion_fin), o None."""
        if not self.inicio:
            return None
        try:
            inicio = datetime.fromisoformat(self.inicio)
        except (TypeError, ValueError):
            return None
        return inicio.astimezone().replace(tzinfo=None) if inicio.tzinfo else inicio

    def fases(self) -> list[tuple[bool, int, int, bool]]:
        """(enfoque, número, minutos, largo) de cada fase, en orden. Termina con el último enfoque."""
        fases = []
        for n in range(1, self.ciclos + 1):
            fases.append((True, n, self.enfoque, False))
            if n < self.ciclos:
                largo = n % LARGO_CADA == 0
                fases.append((False, n, self.descanso_largo if largo else self.descanso, largo))
        return fases

    def duracion(self) -> int:
        """Minutos desde el primer enfoque hasta el final del último."""
        return sum(minutos for _, _, minutos, _ in self.fases())

    def fin(self) -> datetime | None:
        inicio = self.momento_inicio()
        return None if inicio is None else inicio + timedelta(minutes=self.duracion())

    def fase(self, ahora: datetime) -> FasePomodoro | None:
        """La fase en `ahora`, o None si no está corriendo o ya terminó. Si el reloj quedó antes del
        inicio (lo atrasaron), cuenta como el primer enfoque."""
        momento = self.momento_inicio()
        if momento is None:
            return None
        for enfoque, numero, minutos, largo in self.fases():
            momento += timedelta(minutes=minutos)
            if ahora < momento:
                return FasePomodoro(enfoque, numero, self.ciclos, largo, momento)
        return None

    def corriendo(self, ahora: datetime) -> bool:
        return self.fase(ahora) is not None

    def se_puede_parar(self, ahora: datetime) -> bool:
        """Solo en un descanso: un enfoque no se puede cortar (como una sesión)."""
        fase = self.fase(ahora)
        return fase is not None and not fase.enfoque

    @classmethod
    def desde_dict(cls, d) -> "Pomodoro":
        """Lee el Pomodoro; un valor que falta o se sale de su rango vuelve al de siempre."""
        if not isinstance(d, dict):
            return cls()
        valores = {}
        for nombre, (minimo, maximo) in RANGOS_POMODORO.items():
            try:
                valor = _numero(d.get(nombre), minimo, maximo)
            except (TypeError, ValueError):
                valor = None
            if valor is not None:
                valores[nombre] = valor
        inicio, perfil = d.get("inicio"), d.get("perfil")
        p = cls(inicio=inicio if isinstance(inicio, str) else None,
                perfil=perfil if isinstance(perfil, str) else PRINCIPAL, **valores)
        if p.momento_inicio() is None:
            p.inicio = None
        return p


# ----------------------------------------------------------------- pausa consciente
RANGOS_PAUSA = {"por_dia": (1, 10), "minutos": (1, 15)}


@dataclass
class AjustesPausa:
    """La pausa consciente: deja usar un rato algo que bloquea una sesión, un horario o un límite
    (no el enfoque del Pomodoro)."""
    activa: bool = True
    por_dia: int = 3     # pausas por día
    minutos: int = 5     # cuánto dura cada una

    @classmethod
    def desde_dict(cls, d) -> "AjustesPausa":
        if not isinstance(d, dict):
            return cls()
        valores = {}
        for nombre, (minimo, maximo) in RANGOS_PAUSA.items():
            try:
                valor = _numero(d.get(nombre), minimo, maximo)
            except (TypeError, ValueError):
                valor = None
            if valor is not None:
                valores[nombre] = valor
        activa = d.get("activa", True)
        return cls(activa=activa if isinstance(activa, bool) else True, **valores)


def afloja_pausa(antes: AjustesPausa, despues: AjustesPausa) -> bool:
    """True si el cambio da más margen: activar la pausa o, con la pausa activa, subir las pausas por
    día o sus minutos. Desactivarla o bajar los valores no afloja."""
    if not despues.activa:
        return False
    if not antes.activa:
        return True
    return despues.por_dia > antes.por_dia or despues.minutos > antes.minutos


# ----------------------------------------------------------------- estado y configuración
@dataclass
class Estado:
    activo: bool
    hasta: datetime | None   # cuándo termina el bloqueo actual (None si no hay o si es permanente)
    motivo: str              # "sesión", "horario", "Pomodoro" o varios: "sesión y horario"
    permanente: bool = False  # los horarios cubren toda la semana: el bloqueo no termina nunca
    # Los perfiles bloqueados ahora y por qué: {"Trabajo": ["sesión"], "Principal": ["horario"]}.
    perfiles: dict[str, list[str]] = field(default_factory=dict)


def perfil_en_uso(estado: Estado, nombre: str) -> bool:
    """True si el perfil está bloqueando ahora: durante un bloqueo no se le puede quitar nada."""
    return any(mismo_perfil(n, nombre) for n in estado.perfiles)


def sin_pausa(horarios: list[Horario]) -> bool:
    """True si los horarios cubren todos los minutos de la semana (el bloqueo no terminaría nunca)."""
    if not horarios:
        return False
    cubierto = bytearray(_SEMANA)
    for h in horarios:
        ini, fin = _minutos(h.inicio), _minutos(h.fin)
        largo = fin - ini if ini < fin else _DIA - ini + fin   # inicio == fin: 24 h
        for d in set(h.dias):
            a = d * _DIA + ini
            b = a + largo
            if b <= _SEMANA:
                cubierto[a:b] = b"\x01" * largo
            else:   # el domingo sigue en el lunes
                cubierto[a:] = b"\x01" * (_SEMANA - a)
                cubierto[:b - _SEMANA] = b"\x01" * (b - _SEMANA)
    return 0 not in cubierto


@dataclass
class Config:
    perfiles: list[Perfil] = field(default_factory=lambda: [Perfil(PRINCIPAL)])   # al menos uno
    horarios: list[Horario] = field(default_factory=list)
    sesion_fin: str | None = None      # fecha y hora ISO en que termina la sesión
    sesion_perfil: str | None = None   # el perfil de la sesión (o de la última); None = el primero
    autoinicio: bool = False
    limites: list[Limite] = field(default_factory=list)   # límites diarios, en el orden de orden_limite
    cuenta: AjustesCuenta = field(default_factory=AjustesCuenta)
    pomodoro: Pomodoro = field(default_factory=Pomodoro)
    pausa: AjustesPausa = field(default_factory=AjustesPausa)

    def __post_init__(self):
        if not self.perfiles:
            self.perfiles = [Perfil(PRINCIPAL)]

    def limite(self, clave: str) -> Limite | None:
        """El límite con esa clave ("app:discord.exe", "grupo:Redes"), o None."""
        return next((l for l in self.limites if l.clave == clave), None)

    # ------------------------------------------------------------- perfiles
    def buscar_perfil(self, nombre: str | None) -> Perfil | None:
        """El perfil con ese nombre (sin distinguir mayúsculas), o None."""
        return next((p for p in self.perfiles if mismo_perfil(p.nombre, nombre)), None)

    def perfil(self, nombre: str | None) -> Perfil:
        """El perfil con ese nombre o, si no existe, el primero."""
        return self.buscar_perfil(nombre) or self.perfiles[0]

    def nombres_perfiles(self) -> list[str]:
        return [p.nombre for p in self.perfiles]

    def objetivos_de_listas(self, perfiles=None) -> set[str]:
        """Los sitios, las apps y las partes de las listas de esos perfiles (de todos, si es None)."""
        elegidos = self.perfiles if perfiles is None else {id(p): p for p in map(self.perfil, perfiles)}.values()
        objetivos: set[str] = set()
        for p in elegidos:
            objetivos |= p.objetivos()
        return objetivos

    def dominios_de_listas(self, perfiles=None) -> list[str]:
        """Los sitios de esas listas que van al archivo hosts: solo los que no tienen ruta (una dirección
        con ruta o una parte se bloquea cerrando la pestaña, no el sitio entero)."""
        return sorted({d for d in map(dominio_de, self.objetivos_de_listas(perfiles)) if d})

    def objetivos_medidos(self) -> set[str]:
        """Lo que está en las listas de algún perfil o en algún límite: solo de eso se mide el uso."""
        medidos = self.objetivos_de_listas()
        for l in self.limites:
            medidos.update(l.objetivos)
        return medidos

    def usos_de_perfil(self, nombre: str) -> list[str]:
        """Qué usa ese perfil: 'el horario Lun a Vie · 09:00 → 17:00', 'la sesión', 'el Pomodoro'."""
        perfil = self.buscar_perfil(nombre)
        if perfil is None:
            return []
        usos = [f"el horario {h.describir()}" for h in self.horarios if self.perfil(h.perfil) is perfil]
        if self.fin_sesion() and self.perfil(self.sesion_perfil) is perfil:
            usos.append("la sesión")
        if self.pomodoro.inicio and self.perfil(self.pomodoro.perfil) is perfil:
            usos.append("el Pomodoro")
        return usos

    def cambio_de_perfil_afloja(self, antes: str | None, despues: str | None) -> bool:
        """True si pasar algo que bloquea (un horario) del perfil `antes` a `despues` afloja: el nuevo
        no tiene todos los sitios, apps y partes del anterior. Pasar a uno con lo mismo o más endurece."""
        return not self.perfil(antes).objetivos() <= self.perfil(despues).objetivos()

    def se_puede_cambiar_perfil(self, h: Horario, nuevo: str | None, ahora: datetime) -> bool:
        """True si se puede pasar el horario `h` al perfil `nuevo` en `ahora`: si no está en curso,
        siempre; en curso (hay un bloqueo activo), solo a un perfil con todo lo del actual."""
        return h.fin_actual(ahora) is None or not self.cambio_de_perfil_afloja(h.perfil, nuevo)

    def agregar_perfil(self, nombre: str) -> tuple[Perfil | None, str | None]:
        """Agrega un perfil vacío (siempre se puede). Devuelve (el perfil, None) o (None, qué está mal)."""
        limpio = normalizar_perfil(nombre)
        if limpio is None:
            return None, ERROR_NOMBRE_PERFIL
        if self.buscar_perfil(limpio):
            return None, f"Ya hay un perfil llamado «{self.buscar_perfil(limpio).nombre}»."
        perfil = Perfil(limpio)
        self.perfiles.append(perfil)
        return perfil, None

    def renombrar_perfil(self, viejo: str, nuevo: str) -> str | None:
        """Cambia el nombre de un perfil y de lo que lo usa (horarios, sesión, Pomodoro). Renombrar no
        afloja nada. Devuelve qué está mal, o None."""
        perfil = self.buscar_perfil(viejo)
        limpio = normalizar_perfil(nuevo)
        if perfil is None:
            return f"No existe el perfil «{viejo}»."
        if limpio is None:
            return ERROR_NOMBRE_PERFIL
        otro = self.buscar_perfil(limpio)
        if otro is not None and otro is not perfil:
            return f"Ya hay un perfil llamado «{otro.nombre}»."
        # Las referencias se resuelven antes de cambiar el nombre (una que no existe es del primero).
        for h in self.horarios:
            if self.perfil(h.perfil) is perfil:
                h.perfil = limpio
        if self.sesion_perfil is not None and self.perfil(self.sesion_perfil) is perfil:
            self.sesion_perfil = limpio
        if self.perfil(self.pomodoro.perfil) is perfil:
            self.pomodoro.perfil = limpio
        perfil.nombre = limpio
        return None

    def borrar_perfil(self, nombre: str) -> str | None:
        """Borra un perfil; lo que lo usaba pasa al primero de los que quedan. Devuelve qué está mal, o
        None. Que no esté en uso durante un bloqueo lo revisa la interfaz (perfil_en_uso)."""
        perfil = self.buscar_perfil(nombre)
        if perfil is None:
            return f"No existe el perfil «{nombre}»."
        if len(self.perfiles) == 1:
            return "Siempre tiene que haber al menos un perfil."
        horarios = [h for h in self.horarios if self.perfil(h.perfil) is perfil]
        sesion = self.sesion_perfil is not None and self.perfil(self.sesion_perfil) is perfil
        pomodoro = self.perfil(self.pomodoro.perfil) is perfil
        self.perfiles = [p for p in self.perfiles if p is not perfil]
        primero = self.perfiles[0].nombre
        for h in horarios:
            h.perfil = primero
        if sesion:
            self.sesion_perfil = primero
        if pomodoro:
            self.pomodoro.perfil = primero
        return None

    # ------------------------------------------------------------- estado
    def hay_cupos(self) -> bool:
        """True si algún límite tiene un cupo que se puede agotar (hace falta para tener racha)."""
        return any(l.con_cupo(dia) for l in self.limites for dia in (_UN_LUNES, _UN_SABADO))

    def fin_sesion(self) -> datetime | None:
        if not self.sesion_fin:
            return None
        try:
            return datetime.fromisoformat(self.sesion_fin)
        except ValueError:
            return None

    def estado(self, ahora: datetime | None = None, perfil: str | None = None) -> Estado:
        """Si hay un bloqueo activo: hasta cuándo, por qué y qué perfiles bloquea (los de la sesión, los
        horarios activos y el enfoque del Pomodoro). Con `perfil`, solo cuenta lo que bloquea ese
        perfil (para saber hasta cuándo sigue bloqueado él)."""
        ahora = ahora or datetime.now()
        solo = None if perfil is None else self.perfil(perfil)

        def cuenta(nombre: str | None) -> bool:
            return solo is None or self.perfil(nombre) is solo

        horarios = [h for h in self.horarios if cuenta(h.perfil)]
        finales, motivos, perfiles = [], [], {}

        def anotar(nombre: str | None, motivo: str, fin: datetime) -> None:
            finales.append(fin)
            for lista in (motivos, perfiles.setdefault(self.perfil(nombre).nombre, [])):
                if motivo not in lista:
                    lista.append(motivo)

        fin = self.fin_sesion()
        if fin and fin > ahora and cuenta(self.sesion_perfil):
            anotar(self.sesion_perfil, SESION, fin)
        for h in horarios:
            f = h.fin_actual(ahora)
            if f:
                anotar(h.perfil, HORARIO, f)
        fase = self.pomodoro.fase(ahora)
        if fase and fase.enfoque and cuenta(self.pomodoro.perfil):
            anotar(self.pomodoro.perfil, POMODORO, fase.fin)
        if not finales:
            return Estado(False, None, "")
        if sin_pausa(horarios):
            # Siempre hay algún horario activo: no existe un minuto en que termine.
            return Estado(True, None, unir(motivos), permanente=True, perfiles=perfiles)
        # Encadenar: si al terminar empieza o sigue otro horario sin pausa, el fin es el de ese.
        # Como queda al menos un minuto libre en la semana, la cadena acaba antes de 7 días;
        # el límite es solo una protección.
        hasta = max(finales)
        limite = hasta + timedelta(days=8)
        while hasta < limite:
            siguientes = [f for f in (h.fin_actual(hasta) for h in horarios) if f]
            if not siguientes or max(siguientes) <= hasta:
                break
            hasta = max(siguientes)
            if HORARIO not in motivos:
                motivos.append(HORARIO)
        return Estado(True, hasta, unir(motivos), perfiles=perfiles)

    def horarios_sin_pausa(self) -> bool:
        """True si los horarios cubren todos los minutos de la semana (el bloqueo no terminaría nunca)."""
        return sin_pausa(self.horarios)

    def proximo_inicio(self, ahora: datetime) -> datetime | None:
        inicios = [i for i in (h.proximo_inicio(ahora) for h in self.horarios) if i]
        return min(inicios) if inicios else None

    # ------------------------------------------------------------- disco
    def a_dict(self) -> dict:
        """Los nombres de perfil que usan los horarios, la sesión y el Pomodoro se escriben ya
        resueltos (uno que no existe es el primero)."""
        nombre = lambda n: self.perfil(n).nombre   # noqa: E731
        return {
            "perfiles": [p.a_dict() for p in self.perfiles],
            "horarios": [{"dias": list(h.dias), "inicio": h.inicio, "fin": h.fin, "perfil": nombre(h.perfil)}
                         for h in self.horarios],
            "sesion_fin": self.sesion_fin,
            "sesion_perfil": None if self.sesion_perfil is None else nombre(self.sesion_perfil),
            "autoinicio": self.autoinicio,
            "limites": [l.a_dict() for l in self.limites],
            "cuenta": asdict(self.cuenta),
            "pomodoro": {**asdict(self.pomodoro), "perfil": nombre(self.pomodoro.perfil)},
            "pausa": asdict(self.pausa),
        }

    @classmethod
    def desde_dict(cls, d: dict) -> "Config":
        perfiles = _leer_perfiles(d)

        def nombre(valor) -> str:
            """El nombre del perfil al que se refiere `valor` (sin él o si no existe, el primero)."""
            return next((p.nombre for p in perfiles if mismo_perfil(p.nombre, valor)), perfiles[0].nombre)

        horarios = []
        for h in _lista(d.get("horarios")):
            try:
                inicio, fin = normalizar_hora(h["inicio"]), normalizar_hora(h["fin"])
                dias = sorted({int(x) for x in h["dias"] if 0 <= int(x) <= 6})
                perfil = nombre(h.get("perfil"))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if inicio and fin and dias:
                horarios.append(Horario(dias, inicio, fin, perfil))
        limites: dict[str, Limite] = {}
        for l in _lista(d.get("limites")):
            nuevo = Limite.desde_dict(l)
            if nuevo is None:
                continue
            # Si está repetido, queda el más estricto.
            anterior = limites.get(nuevo.clave)
            limites[nuevo.clave] = nuevo if anterior is None else mas_estricto(anterior, nuevo)
        sesion_perfil = d.get("sesion_perfil")
        pomodoro = Pomodoro.desde_dict(d.get("pomodoro"))
        pomodoro.perfil = nombre(pomodoro.perfil)
        return cls(
            perfiles=perfiles,
            horarios=horarios,
            sesion_fin=d.get("sesion_fin") or None,
            sesion_perfil=nombre(sesion_perfil) if isinstance(sesion_perfil, str) else None,
            autoinicio=bool(d.get("autoinicio", False)),
            limites=sorted(limites.values(), key=orden_limite),
            cuenta=AjustesCuenta.desde_dict(d.get("cuenta")),
            pomodoro=pomodoro,
            pausa=AjustesPausa.desde_dict(d.get("pausa")),
        )


class Almacen:
    """Lee y guarda la configuración en disco."""

    def __init__(self, ruta: str | None = None):
        self.ruta = ruta or os.path.join(carpeta_datos(), "config.json")
        self.cfg = self._cargar()

    def _cargar(self) -> Config:
        try:
            with open(self.ruta, encoding="utf-8") as f:
                return Config.desde_dict(json.load(f))
        except FileNotFoundError:
            return Config()
        except (OSError, ValueError, TypeError, AttributeError):
            # Archivo dañado: se guarda una copia aparte y se empieza de cero.
            try:
                os.replace(self.ruta, self.ruta + ".danado")
            except OSError:
                pass
            return Config()

    def guardar(self) -> None:
        tmp = self.ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.cfg.a_dict(), f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.ruta)
