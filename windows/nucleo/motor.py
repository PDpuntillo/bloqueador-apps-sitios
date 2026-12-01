"""Motor de bloqueo: decide si hay que bloquear y lo aplica.

Lo bloqueado es la unión de las listas de los perfiles activos (sesión, horarios activos y enfoque
del Pomodoro) y de los objetivos de los límites que hoy bloquean, menos lo que tiene una pausa
consciente en curso (salvo que lo bloquee la sesión o el enfoque del Pomodoro).
"""
from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime

from . import direccion, hosts, pausa, procesos
from .config import Almacen, Estado, FasePomodoro, Limite, app_de, dominio_de, objetivo
from .uso import AVISO_ANTES_S, NAVEGADORES, AlmacenUso, claves_a_contar, objetivos_a_la_vista

MAX_PASO_S = 10        # un hueco más largo entre dos pasos (PC suspendida) no cuenta como uso
GUARDAR_USO_S = 30     # el uso se guarda en disco cada tanto (y siempre que pasa algo importante)
ESPERA_PESTANA_S = 2   # tras cerrar una pestaña, el navegador tarda un momento en cambiar de pestaña


def pestana_a_cerrar(candidatos: set[str]) -> str:
    """Cuál de los objetivos bloqueados a la vista se nombra al cerrar la pestaña: primero una
    parte, después una dirección con ruta y por último un sitio entero."""
    return min(candidatos, key=lambda o: (not o.startswith("parte:"), "/" not in o, o))


class Motor:
    def __init__(self, almacen: Almacen, ruta_hosts: str | None = None, uso: AlmacenUso | None = None,
                 ventana_activa=procesos.ventana_activa, cerrar_pestana=procesos.cerrar_pestana,
                 leer_direccion=None):
        self.almacen = almacen
        self.ruta_hosts = ruta_hosts or hosts.RUTA_HOSTS
        self.uso = uso or AlmacenUso(os.path.join(os.path.dirname(os.path.abspath(almacen.ruta)), "uso.json"))
        self._ventana_activa = ventana_activa
        self._cerrar_pestana = cerrar_pestana
        # (hwnd, programa) -> lo que muestra la barra de direcciones, o None.
        self._leer_direccion = leer_direccion or direccion.leer_direccion
        self.error: str | None = None
        self._pid = os.getpid()
        self._ultimo_paso: datetime | None = None
        self._uso_guardado: datetime | None = None
        self._pestana_cerrada: tuple[int, datetime] | None = None
        self._hubo_uso = False
        self._fase_vista: tuple[bool, int] | None = None     # la fase del Pomodoro en el paso anterior
        self._pausas_avisadas: set[tuple[str, datetime]] = set()
        self._despausados: set[str] = set()   # su pausa terminó: se cierra su pestaña aunque sea un sitio entero
        # Lo que pasó en el último paso, para los avisos de la interfaz.
        self.agotados: list[Limite] = []          # límites que hoy bloquean (sin tiempo, sin aperturas o de 0 min)
        self.por_agotarse: list[Limite] = []      # les acaban de quedar menos de 5 minutos
        self.ultima_apertura: list[Limite] = []   # acaban de empezar su última apertura de hoy
        self.pestanas_cerradas: list[str] = []    # objetivos ("sitio:...", "parte:...") cuya pestaña se cerró
        self.motivos: dict[str, set[str]] = {}    # lo bloqueado (sin contar las pausas) y por qué
        self.pausados: set[str] = set()           # objetivos con una pausa consciente en curso
        self.pausas_terminadas: list[str] = []    # su pausa acaba de terminar: vuelven a estar bloqueados
        self.pausas_por_terminar: list[str] = []  # a su pausa le acaba de quedar un minuto
        self.fase: FasePomodoro | None = None     # la fase del Pomodoro, si está corriendo
        self.fase_nueva: FasePomodoro | None = None   # empezó otra fase del Pomodoro en este paso
        self.pomodoro_terminado = False           # el Pomodoro acaba de terminar (su último enfoque)
        # Lo que está a la vista, para la cuenta regresiva: la ventana activa, sus objetivos y los
        # límites que todavía no bloquean.
        self.ventana: procesos.Ventana | None = None
        self.a_la_vista: set[str] = set()
        self.en_pantalla: list[Limite] = []

    def paso(self, ahora: datetime | None = None) -> tuple[Estado, list[str]]:
        """Revisa el estado y lo aplica. Devuelve el estado y las apps que cerró."""
        ahora = ahora or datetime.now()
        cfg = self.almacen.cfg
        errores = []

        cambio = False
        if cfg.sesion_fin:
            fin = cfg.fin_sesion()
            if fin is None or fin <= ahora:       # la sesión ya terminó
                cfg.sesion_fin = None
                cambio = True
        self.pomodoro_terminado = False
        if cfg.pomodoro.inicio and not cfg.pomodoro.corriendo(ahora):   # terminó su último enfoque
            cfg.pomodoro.inicio = None
            cambio = True
            self.pomodoro_terminado = self._fase_vista is not None
        if cambio:
            try:
                self.almacen.guardar()
            except OSError as e:
                errores.append(f"No se pudo guardar la configuración ({e}).")
        self._seguir_pomodoro(ahora)

        uso = self.uso.datos
        self.pausas_terminadas = uso.terminar_pausas(ahora)
        self._despausados.update(self.pausas_terminadas)
        self.pausas_por_terminar = self._pausas_por_terminar(ahora)

        estado = cfg.estado(ahora)
        medidos = cfg.objetivos_medidos()
        ventana = self._leer_ventana(medidos) if medidos else None
        urgente = self._contar_uso(ventana, medidos, estado, ahora) or bool(self.pausas_terminadas)
        self.agotados = [l for l in cfg.limites if uso.agotado(l)]
        self.ventana = ventana
        self.motivos = pausa.motivos_de_bloqueo(cfg, estado, self.agotados)
        self.pausados = uso.pausados(ahora)
        bloqueados = pausa.bloqueados(self.motivos, self.pausados)
        self._despausados &= bloqueados
        libres = self.a_la_vista - bloqueados
        self.en_pantalla = [l for l in cfg.limites if not uso.agotado(l) and libres.intersection(l.objetivos)]

        # Al archivo hosts van solo los sitios sin ruta: una ruta o una parte no bloquea el sitio entero.
        sitios = {d for d in map(dominio_de, bloqueados) if d}
        # Se reescribe en cada paso: si alguien borra las líneas a mano, vuelven.
        try:
            hosts.aplicar(sorted(sitios), self.ruta_hosts)
        except PermissionError:
            errores.append("Sin permiso para modificar el archivo hosts: "
                           "abre el Bloqueador como administrador.")
        except OSError as e:
            errores.append(f"No se pudo modificar el archivo hosts ({e}).")

        cerradas = []
        apps = {o for o in bloqueados if app_de(o)}
        if apps:
            for pid, nombre in procesos.listar():
                if pid != self._pid and objetivo("app", nombre.lower()) in apps and procesos.terminar(pid):
                    cerradas.append(nombre)
        for nombre in cerradas:   # un límite que cierra una app "choca" con ella
            for l in self.agotados:
                if objetivo("app", nombre.lower()) in l.objetivos:
                    urgente |= uso.marcar("choques", l.clave)

        # Se cierra la pestaña a la vista si muestra algo bloqueado que el archivo hosts no frena:
        # un sitio cuyo límite se acabó (la página ya abierta sigue funcionando un rato), una parte
        # o una dirección con ruta (de un límite o de las listas de un perfil activo), o un sitio
        # cuya pausa acaba de terminar (seguro que su página está abierta).
        self.pestanas_cerradas = []
        if ventana and ventana.programa in NAVEGADORES:
            candidatos = self._pestanas_bloqueadas(bloqueados)
            if (candidatos and self._puede_cerrar_pestana(ventana.hwnd, ahora)
                    and self._cerrar_pestana(ventana.hwnd)):
                self._pestana_cerrada = (ventana.hwnd, ahora)
                self.pestanas_cerradas.append(pestana_a_cerrar(candidatos))
                self._despausados -= candidatos

        try:
            self._guardar_uso(ahora, urgente)
        except OSError as e:
            errores.append(f"No se pudo guardar el tiempo de uso ({e}).")
        self.error = " ".join(errores) or None
        return estado, cerradas

    def _seguir_pomodoro(self, ahora: datetime) -> None:
        """Anota la fase del Pomodoro y si empezó otra desde el paso anterior (para avisar)."""
        self.fase = self.almacen.cfg.pomodoro.fase(ahora)
        clave = None if self.fase is None else (self.fase.enfoque, self.fase.numero)
        cambio = clave is not None and self._fase_vista is not None and clave != self._fase_vista
        self.fase_nueva = self.fase if cambio else None
        self._fase_vista = clave

    def _pausas_por_terminar(self, ahora: datetime) -> list[str]:
        """Las pausas a las que les queda un minuto o menos y todavía no se avisaron."""
        avisar = []
        for clave, fin in sorted(self.uso.datos.pausas_activas.items()):
            if 0 < (fin - ahora).total_seconds() <= pausa.AVISO_FIN_S and (clave, fin) not in self._pausas_avisadas:
                self._pausas_avisadas.add((clave, fin))
                avisar.append(clave)
        return avisar

    def _leer_ventana(self, medidos: set[str]) -> procesos.Ventana | None:
        """La ventana en primer plano y, si es un navegador y se mide algún sitio o parte, la
        dirección de su pestaña activa (un solo pedido al navegador por paso)."""
        try:
            ventana = self._ventana_activa()
        except OSError:
            return None
        if (ventana and ventana.direccion is None and ventana.programa in NAVEGADORES
                and any(not app_de(o) for o in medidos)):
            try:
                ventana = replace(ventana, direccion=self._leer_direccion(ventana.hwnd, ventana.programa))
            except Exception:   # sin la dirección, los sitios se reconocen por el título
                pass
        return ventana

    def _pestanas_bloqueadas(self, bloqueados: set[str]) -> set[str]:
        """Los objetivos a la vista en el navegador por los que hay que cerrar la pestaña: los de los
        límites que hoy bloquean, las partes y las rutas de las listas y los sitios cuya pausa acaba
        de terminar (los demás sitios enteros de las listas los frena el archivo hosts)."""
        return {o for o in self.a_la_vista & bloqueados
                if not app_de(o) and (pausa.LIMITE in self.motivos.get(o, ()) or o.startswith("parte:")
                                      or "/" in o or o in self._despausados)}

    def _contar_uso(self, ventana: procesos.Ventana | None, medidos: set[str], estado: Estado,
                    ahora: datetime) -> bool:
        """Suma el tiempo desde el paso anterior y las aperturas de lo medido que está a la vista y
        no está bloqueado (lo pausado se mide igual); anota los límites que se agotaron o que
        bloquearon algo. True si pasó algo que conviene guardar ya."""
        cfg = self.almacen.cfg
        uso, limites = self.uso.datos, cfg.limites
        self.por_agotarse, self.ultima_apertura = [], []
        anterior, self._ultimo_paso = self._ultimo_paso, ahora
        urgente = uso.al_dia(ahora) and bool(medidos)
        hoy = uso.dia()
        self.a_la_vista = (objetivos_a_la_vista(medidos, ventana.programa, ventana.titulo, ventana.direccion)
                           if ventana else set())
        # Lo bloqueado no suma: ni tiempo ni aperturas (una apertura con el tope alcanzado no cuenta).
        agotados = [l for l in limites if uso.agotado(l)]
        pausados = uso.pausados(ahora)
        libres = self.a_la_vista - pausa.bloqueados(pausa.motivos_de_bloqueo(cfg, estado, agotados), pausados)
        claves = claves_a_contar(limites, libres)
        self._hubo_uso = bool(claves)
        segundos = (ahora - anterior).total_seconds() if anterior is not None else 0.0
        # Si cambió el día en medio, el paso cuenta para el día nuevo, entero.
        if not 0 < segundos <= MAX_PASO_S:
            segundos = 0.0
        antes = {l.clave: uso.restantes(l) for l in limites if l.clave in claves}
        # Un límite agotado solo se ve por una pausa: suma el tiempo, pero no aperturas (no se desagota).
        nuevas = uso.registrar(claves, ahora, segundos, sin_apertura={l.clave for l in agotados})
        urgente |= bool(nuevas)
        for l in limites:
            if l.clave not in claves:
                continue
            r0, r1 = antes[l.clave], uso.restantes(l)
            if (r0 is not None and r0 > AVISO_ANTES_S >= r1 > 0
                    and l.minutos_del_dia(hoy) * 60 > 2 * AVISO_ANTES_S):
                self.por_agotarse.append(l)
            if l.clave in nuevas and uso.aperturas_restantes(l) == 0:
                self.ultima_apertura.append(l)
        vistos = self.a_la_vista - pausados   # lo pausado a la vista no "choca"
        for l in limites:
            if not uso.agotado(l):
                continue
            if l.con_cupo(hoy):
                urgente |= uso.marcar("agotados", l.clave)
            if vistos.intersection(l.objetivos):   # bloquea algo que está a la vista
                urgente |= uso.marcar("choques", l.clave)
        return urgente

    def _guardar_uso(self, ahora: datetime, urgente: bool) -> None:
        hace = None if self._uso_guardado is None else (ahora - self._uso_guardado).total_seconds()
        if urgente or (self._hubo_uso and (hace is None or not 0 <= hace < GUARDAR_USO_S)):
            self._uso_guardado = ahora
            self.uso.guardar()

    def _puede_cerrar_pestana(self, hwnd: int, ahora: datetime) -> bool:
        if self._pestana_cerrada is None:
            return True
        ventana, cuando = self._pestana_cerrada
        return ventana != hwnd or not 0 <= (ahora - cuando).total_seconds() < ESPERA_PESTANA_S

    def guardar_uso(self) -> None:
        try:
            self.uso.guardar()
        except OSError:
            pass

    def hay_agotados(self) -> bool:
        """True si hoy algún límite bloquea algo (se acabó su tiempo o sus aperturas, o tiene 0 minutos):
        lo bloqueado sigue hasta las 00:00."""
        uso = self.uso.datos
        return uso.fecha == datetime.now().date().isoformat() and any(
            uso.agotado(l) for l in self.almacen.cfg.limites)

    def liberar(self) -> None:
        """Al salir: guarda el uso de hoy y quita los sitios del archivo hosts (si no hay bloqueo
        activo ni límites agotados; con eso la interfaz no deja salir)."""
        self.guardar_uso()
        if not self.almacen.cfg.estado().activo and not self.hay_agotados():
            hosts.aplicar([], self.ruta_hosts)
