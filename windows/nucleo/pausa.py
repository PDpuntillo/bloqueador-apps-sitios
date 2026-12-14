"""Pausa consciente: usar un rato algo bloqueado, a propósito.

Se puede pausar un objetivo que ahora está bloqueado por la sesión de concentración, por un horario
o por un límite (agotado o de 0 minutos), incluidas las partes y las direcciones con ruta. No si lo
bloquea el enfoque del Pomodoro (aunque además lo bloquee otra cosa). Para pausar hay que esperar
30 s con la cuenta a la vista y escribir la frase; entonces ese objetivo queda libre unos minutos
(solo él: en un límite compartido, los demás siguen bloqueados; pero un sitio de un servicio con
varios dominios, como X y Twitter, se pausa junto con los otros). Mientras dura no lo bloquean la
sesión, los horarios ni los límites (tampoco una sesión que empiece después); solo un enfoque del
Pomodoro manda sobre la pausa. El tiempo que se usa en la pausa se mide igual. Las pausas en curso y
las usadas en el día van en uso.json.
"""
from __future__ import annotations

import unicodedata
from datetime import datetime

from .config import HORARIO, POMODORO, SESION, SITIOS_RAPIDOS, Config, Estado, Limite, dominio_de, objetivo
from .uso import Uso

FRASE = "Elijo usar esto ahora a propósito"
ESPERA_S = 30           # la espera antes de poder escribir la frase y pausar
AVISO_FIN_S = 60        # se avisa cuando le queda un minuto a la pausa
LIMITE = "límite"       # el otro motivo de bloqueo, además de los de Estado.perfiles
FIJOS = frozenset({POMODORO})   # lo que bloquea el enfoque del Pomodoro no se puede pausar
NOMBRES_MOTIVO = {SESION: "sesión de concentración", HORARIO: "horario", POMODORO: "enfoque del Pomodoro",
                  LIMITE: "límite diario"}


def normalizar_frase(texto: str) -> str:
    """Sin mayúsculas, sin tildes y con los espacios colapsados: «  ELIJO  usar…» -> "elijo usar…"."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto or "") if not unicodedata.combining(c))
    return " ".join(sin_tildes.casefold().split())


def frase_correcta(texto: str) -> bool:
    return normalizar_frase(texto) == normalizar_frase(FRASE)


def motivos_de_bloqueo(cfg: Config, estado: Estado, agotados: list[Limite]) -> dict[str, set[str]]:
    """Cada objetivo bloqueado ahora (sin contar las pausas) y por qué: "sesión", "horario" o
    "Pomodoro" (por las listas de los perfiles activos) y "límite" (por un límite que hoy bloquea)."""
    motivos: dict[str, set[str]] = {}
    for nombre, razones in estado.perfiles.items():
        for clave in cfg.perfil(nombre).objetivos():
            motivos.setdefault(clave, set()).update(razones)
    for limite in agotados:
        for clave in limite.objetivos:
            motivos.setdefault(clave, set()).add(LIMITE)
    return motivos


def se_puede_pausar(motivos: set[str]) -> bool:
    """Lo bloqueado por la sesión, horarios o límites se puede pausar; lo del enfoque del Pomodoro, no
    (aunque además lo bloquee otra cosa)."""
    return bool(motivos) and not motivos & FIJOS


def bloqueados(motivos: dict[str, set[str]], pausados: set[str]) -> set[str]:
    """Lo que de verdad está bloqueado: todo lo de `motivos` menos lo pausado (si se puede pausar:
    una sesión que empezó después no le gana a la pausa; un enfoque del Pomodoro, sí)."""
    return {clave for clave, m in motivos.items() if clave not in pausados or not se_puede_pausar(m)}


def quedan(cfg: Config, uso: Uso) -> int:
    """Pausas que quedan hoy (0 si la pausa consciente está desactivada)."""
    return max(0, cfg.pausa.por_dia - uso.pausas_hoy()) if cfg.pausa.activa else 0


def pausables(cfg: Config, motivos: dict[str, set[str]], uso: Uso, ahora: datetime) -> list[str]:
    """Lo que ahora se puede pausar: está bloqueado (por la sesión, horarios o límites, no por el
    enfoque del Pomodoro), no tiene ya una pausa en curso, la pausa está activa y quedan pausas hoy."""
    if quedan(cfg, uso) <= 0:
        return []
    pausados = uso.pausados(ahora)
    return sorted(c for c, m in motivos.items() if se_puede_pausar(m) and c not in pausados)


def del_mismo_servicio(clave: str) -> set[str]:
    """Los objetivos de los otros dominios del servicio de `clave`, según SITIOS_RAPIDOS: para
    "sitio:x.com" (o un subdominio, "sitio:mobile.x.com"), {"sitio:x.com", "sitio:twitter.com"} sin
    la misma `clave`. Vacío si no es un sitio entero (una app, una parte o una dirección con ruta) o
    si no es de ningún servicio."""
    dominio = dominio_de(clave)
    if dominio is None:
        return set()
    juntos: set[str] = set()
    for _, dominios in SITIOS_RAPIDOS:
        if any(dominio == d or dominio.endswith("." + d) for d in dominios):
            juntos.update(objetivo("sitio", d) for d in dominios)
    juntos.discard(clave)
    return juntos


def pausar(cfg: Config, uso: Uso, clave: str, ahora: datetime) -> datetime | None:
    """Pausa `clave` si ahora se puede, y con ella los otros dominios de su servicio que también se
    pueden pausar (X y Twitter juntos): es una sola pausa en la cuenta del día, con el mismo fin para
    todos. Marca como "choque" de hoy los límites que bloqueaban lo pausado (así no se pueden aflojar
    hoy). Devuelve cuándo termina, o None si no se puede."""
    uso.al_dia(ahora)
    agotados = [l for l in cfg.limites if uso.agotado(l)]
    motivos = motivos_de_bloqueo(cfg, cfg.estado(ahora), agotados)
    se_pueden = pausables(cfg, motivos, uso, ahora)
    if clave not in se_pueden:
        return None
    juntos = sorted(del_mismo_servicio(clave) & set(se_pueden))
    fin = uso.pausar(clave, ahora, cfg.pausa.minutos, juntos)
    pausados = {clave, *juntos}
    for limite in agotados:
        if pausados & set(limite.objetivos):
            uso.marcar("choques", limite.clave)
    return fin


def texto_motivos(motivos: set[str]) -> str:
    """'horario y límite diario', en un orden fijo."""
    orden = [SESION, POMODORO, HORARIO, LIMITE]
    nombres = [NOMBRES_MOTIVO[m] for m in orden if m in motivos]
    return ", ".join(nombres[:-1]) + " y " + nombres[-1] if len(nombres) > 1 else "".join(nombres)
