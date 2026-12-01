"""La dirección (URL) de la pestaña activa del navegador.

Sirve para reconocer lo que el título de la pestaña no dice: las partes de un sitio (YouTube Shorts,
Instagram Reels, Facebook Reels) y las direcciones con ruta ("reddit.com/r/popular"). También
reconoce los sitios con más precisión que el título.

Tiene dos partes:
- Funciones puras: entender lo que muestra la barra de direcciones ("youtube.com/shorts/abc",
  sin "https://" ni "www." como la muestran Chrome y Edge) y ver si coincide con un objetivo.
- LectorDirecciones: lee la barra de direcciones con UI Automation, por COM con ctypes (sin
  librerías externas). Busca la barra una sola vez por ventana del navegador, sin entrar en el
  contenido de las páginas, y en cada paso solo lee su valor. Si algo falla devuelve None y el
  motor vuelve a reconocer los sitios por el título.

Privacidad: la dirección solo se compara, en memoria, con tus listas y tus límites; nunca se guarda.
"""
from __future__ import annotations

import ctypes
import re
import threading
import time
import uuid
from collections import OrderedDict, deque
from ctypes import wintypes
from urllib.parse import unquote, urlsplit

from . import hosts
from .config import registrar_error

# ----------------------------------------------------------------- partes de sitios
# Qué dirección es cada parte: el dominio (incluye sus subdominios, como m.youtube.com) y las rutas.
REGLAS_PARTES: dict[str, tuple[str, tuple[str, ...]]] = {
    "youtube_shorts": ("youtube.com", ("/shorts",)),
    "instagram_reels": ("instagram.com", ("/reels", "/reel")),
    "facebook_reels": ("facebook.com", ("/reel", "/reels")),
}
_ESQUEMA = re.compile(r"^[a-z][a-z0-9+.-]*:(?!\d)", re.IGNORECASE)   # "about:", "chrome:" (no "sitio.com:8080")


def separar_url(texto: str | None) -> tuple[str, str] | None:
    """Lo que muestra la barra de direcciones -> (dominio, ruta en minúsculas), o None si no es una
    página web. Acepta las formas cortas de las barras:
      'https://www.YouTube.com/shorts/abc?x=1' -> ('youtube.com', '/shorts/abc')
      'm.youtube.com/shorts/abc'               -> ('m.youtube.com', '/shorts/abc')
      'chrome://settings', 'about:blank', ''   -> None
    """
    if not texto:
        return None
    t = texto.strip()
    if not t or any(c.isspace() for c in t):   # una búsqueda o algo que estás escribiendo
        return None
    if "://" in t:
        if t.split("://", 1)[0].lower() not in ("http", "https"):
            return None
    elif _ESQUEMA.match(t):
        return None
    else:
        t = "http://" + t
    try:
        partes = urlsplit(t)
        host = partes.hostname
    except ValueError:
        return None
    dominio = hosts.normalizar_dominio(host or "")
    if not dominio:
        return None
    return dominio, (unquote(partes.path) or "/").lower()


def normalizar_sitio(texto: str) -> str | None:
    """Lo que escribiste en una lista de sitios -> 'instagram.com' o 'reddit.com/r/popular'.
    La ruta queda en minúsculas, sin '?', '#' ni '/' al final. None si no es una dirección válida."""
    t = texto.strip()
    if not t:
        return None
    if "://" not in t:
        t = "http://" + t
    try:
        partes = urlsplit(t)
        host = partes.hostname
    except ValueError:
        return None
    if partes.scheme.lower() not in ("http", "https"):
        return None
    dominio = hosts.normalizar_dominio(host or "")
    if not dominio:
        return None
    ruta = unquote(partes.path).strip().strip("/").lower()
    return f"{dominio}/{ruta}" if ruta else dominio


def coincide_dominio(host: str, dominio: str) -> bool:
    """True si `host` es `dominio` o un subdominio suyo (m.youtube.com es de youtube.com)."""
    return host == dominio or host.endswith("." + dominio)


def coincide_ruta(ruta: str, prefijo: str) -> bool:
    """True si `ruta` empieza con `prefijo` seguido del final, '/', '?' o '#' (sin distinguir
    mayúsculas): '/reel/abc' empieza con '/reel', pero '/reels' y '/reelsomething' no."""
    ruta, prefijo = ruta.lower(), "/" + prefijo.lower().strip("/")
    if prefijo == "/":
        return True
    return ruta.startswith(prefijo) and (len(ruta) == len(prefijo) or ruta[len(prefijo)] in "/?#")


def objetivo_coincide(clave: str, dominio: str, ruta: str) -> bool:
    """True si la dirección (dominio, ruta) es del objetivo `clave`: "sitio:youtube.com" (todo el
    sitio), "sitio:reddit.com/r/popular" (esa ruta y lo que cuelga de ella) o "parte:youtube_shorts"."""
    tipo, _, nombre = clave.partition(":")
    if tipo == "sitio":
        sitio, _, resto = nombre.partition("/")
        return coincide_dominio(dominio, sitio) and (not resto or coincide_ruta(ruta, resto))
    if tipo == "parte" and nombre in REGLAS_PARTES:
        sitio, rutas = REGLAS_PARTES[nombre]
        return coincide_dominio(dominio, sitio) and any(coincide_ruta(ruta, r) for r in rutas)
    return False


# ----------------------------------------------------------------- UI Automation por COM
# Navegadores en los que se conoce cómo es la barra de direcciones. En los demás (Opera, Vivaldi,
# Yandex...) se usa el primer cuadro de texto que aparece fuera de las páginas.
_CHROMIUM = frozenset({"chrome.exe", "msedge.exe", "brave.exe", "chromium.exe", "thorium.exe"})
_FIREFOX = frozenset({"firefox.exe", "waterfox.exe", "librewolf.exe", "floorp.exe", "zen.exe"})
_CLASE_OMNIBOX = "OmniboxViewViews"   # la barra de Chrome, Edge y Brave (su nombre depende del idioma)
_ID_FIREFOX = "urlbar-input"
_CLASES_PAGINA = frozenset({"Chrome_RenderWidgetHostHWND"})   # el contenido de una página: no se entra

MAX_VENTANAS = 8      # barras que se recuerdan (una por ventana del navegador)
REINTENTO_S = 30.0    # si en una ventana no se encontró la barra, se vuelve a buscar después de esto
MAX_NIVEL = 16        # hasta qué profundidad se busca la barra
MAX_LLAMADAS = 600    # tope de pedidos al navegador para buscar la barra (una vez por ventana)
ESPERA_MAX_MS = 1000  # lo máximo que UI Automation espera a un navegador que no responde

_CLSID_CUIAUTOMATION8 = "e22ad333-b25f-460c-83d0-0581107395c9"
_CLSID_CUIAUTOMATION = "ff48dba4-60ef-4201-aa87-54103eef594e"
_IID_IUIAUTOMATION = "30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"
_IID_IUIAUTOMATION2 = "34723aff-0c9d-49d0-9896-7ab52df8cd8a"
_CLSCTX_INPROC_SERVER = 1
_COINIT_APARTMENTTHREADED = 2

# Propiedades y tipos de control de UI Automation.
_P_TIPO, _P_NOMBRE, _P_ID, _P_CLASE = 30003, 30005, 30011, 30012
_P_FOCO, _P_VALOR = 30008, 30045
_EDIT, _DOCUMENTO = 50004, 50030

# Lugar de cada método en la tabla de la interfaz COM (el orden de UIAutomationClient.h).
_LIBERAR = 2
_UIA_ELEMENTO_DE_VENTANA_CACHE = 10   # IUIAutomation::ElementFromHandleBuildCache
_UIA_RECORRIDO_CONTROLES = 14         # IUIAutomation::get_ControlViewWalker
_UIA_PEDIDO = 20                      # IUIAutomation::CreateCacheRequest
_UIA2_TIEMPO_CONEXION = 61            # IUIAutomation2::put_ConnectionTimeout
_UIA2_TIEMPO_TRANSACCION = 63         # IUIAutomation2::put_TransactionTimeout
_PEDIDO_AGREGAR = 3                   # IUIAutomationCacheRequest::AddProperty
_ELEM_ACTUALIZAR_CACHE = 9            # IUIAutomationElement::BuildUpdatedCache
_ELEM_VALOR_CACHE = 12                # IUIAutomationElement::GetCachedPropertyValue
_REC_PRIMER_HIJO_CACHE = 10           # IUIAutomationTreeWalker::GetFirstChildElementBuildCache
_REC_SIGUIENTE_CACHE = 12             # IUIAutomationTreeWalker::GetNextSiblingElementBuildCache

_VT_EMPTY, _VT_I4, _VT_BSTR, _VT_BOOL = 0, 3, 8, 11
_PP = ctypes.POINTER(ctypes.c_void_p)


class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_ulong), ("d2", ctypes.c_ushort), ("d3", ctypes.c_ushort),
                ("d4", ctypes.c_ubyte * 8)]


class _VARIANT(ctypes.Structure):
    # vt + 3 reservados + la unión (16 bytes en 64 bits, 8 en 32 bits).
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort), ("p1", ctypes.c_void_p), ("p2", ctypes.c_void_p)]


def _guid(texto: str) -> _GUID:
    return _GUID.from_buffer_copy(uuid.UUID(texto).bytes_le)


_dll: dict[str, ctypes.WinDLL] = {}


def _bibliotecas() -> tuple:
    """ole32, oleaut32 y user32, preparadas la primera vez que se usan."""
    if not _dll:
        ole32, oleaut32, user32 = ctypes.WinDLL("ole32"), ctypes.WinDLL("oleaut32"), ctypes.WinDLL("user32")
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_long   # S_FALSE o "otro modo" también sirven
        ole32.CoCreateInstance.argtypes = [ctypes.POINTER(_GUID), ctypes.c_void_p, wintypes.DWORD,
                                           ctypes.POINTER(_GUID), _PP]
        ole32.CoCreateInstance.restype = ctypes.HRESULT
        oleaut32.VariantClear.argtypes = [ctypes.POINTER(_VARIANT)]
        oleaut32.VariantClear.restype = ctypes.c_long
        oleaut32.SysStringLen.argtypes = [ctypes.c_void_p]
        oleaut32.SysStringLen.restype = ctypes.c_uint
        user32.IsHungAppWindow.argtypes = [wintypes.HWND]
        user32.IsHungAppWindow.restype = wintypes.BOOL
        _dll.update(ole32=ole32, oleaut32=oleaut32, user32=user32)
    return _dll["ole32"], _dll["oleaut32"], _dll["user32"]


_prototipos: dict[tuple, type] = {}


def _metodo(ptr: int, indice: int, *tipos, devuelve=ctypes.HRESULT):
    """El método número `indice` de la interfaz COM `ptr`. Con HRESULT, una falla lanza OSError."""
    clave = (devuelve, tipos)
    proto = _prototipos.get(clave)
    if proto is None:
        proto = _prototipos[clave] = ctypes.WINFUNCTYPE(devuelve, ctypes.c_void_p, *tipos)
    tabla = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return proto(tabla[indice])


def _soltar(ptr: int | None) -> None:
    """Release() de una interfaz COM."""
    if ptr:
        _metodo(ptr, _LIBERAR, devuelve=ctypes.c_ulong)(ptr)


def _interfaz(ptr: int, indice: int, *args) -> int | None:
    """Llama a un método cuyo último parámetro devuelve una interfaz, y la devuelve (o None)."""
    salida = ctypes.c_void_p()
    tipos = tuple(ctypes.c_void_p for _ in args) + (_PP,)
    _metodo(ptr, indice, *tipos)(ptr, *args, ctypes.byref(salida))
    return salida.value


def _de_variant(v: _VARIANT):
    if v.vt == _VT_BSTR:
        if not v.p1:
            return ""
        _, oleaut32, _ = _bibliotecas()
        return ctypes.wstring_at(v.p1, oleaut32.SysStringLen(v.p1))
    if v.vt == _VT_I4:
        return ctypes.c_int32.from_buffer(v, _VARIANT.p1.offset).value
    if v.vt == _VT_BOOL:
        return ctypes.c_short.from_buffer(v, _VARIANT.p1.offset).value != 0
    return None


def _propiedad(elemento: int, propiedad: int):
    """Una propiedad ya pedida con el elemento (GetCachedPropertyValue): str, int, bool o None."""
    _, oleaut32, _ = _bibliotecas()
    v = _VARIANT()
    _metodo(elemento, _ELEM_VALOR_CACHE, ctypes.c_int, ctypes.POINTER(_VARIANT))(
        elemento, propiedad, ctypes.byref(v))
    try:
        return _de_variant(v)
    finally:
        oleaut32.VariantClear(ctypes.byref(v))


class LectorDirecciones:
    """Lee la dirección de la pestaña activa de una ventana del navegador.

    Para no hacer lento el navegador (Chrome activa toda su accesibilidad si alguien recorre las
    páginas), la barra se busca una sola vez por ventana, sin entrar en el contenido de las
    páginas, y se recuerda; en cada paso solo se pide su valor (un único pedido al navegador).
    Se vuelve a buscar si cambia la ventana o si la barra recordada deja de responder.
    Usar siempre desde el mismo hilo (el de la interfaz).
    """

    def __init__(self):
        self._uia: int | None = None              # IUIAutomation
        self._sin_uia = False                     # no se pudo crear: no se vuelve a intentar
        self._hilo: int | None = None
        self._recorrido: int | None = None        # IUIAutomationTreeWalker (vista de controles)
        self._pedido_busqueda: int | None = None  # IUIAutomationCacheRequest: tipo, clase, id
        self._pedido_lectura: int | None = None   # IUIAutomationCacheRequest: valor y foco
        self._barras: OrderedDict[int, tuple[int | None, float]] = OrderedDict()   # hwnd -> (barra, cuándo)
        self._error_registrado = False

    # ------------------------------------------------------------ lo que usa el motor
    def leer(self, hwnd: int, programa: str) -> str | None:
        """Lo que muestra la barra de direcciones de la ventana `hwnd`, o None si no se pudo leer
        (o si estás escribiendo en ella: entonces no es la dirección de la página)."""
        try:
            return self._leer(hwnd, programa)
        except Exception as e:   # nunca debe cortar el paso del motor
            self._registrar(f"No se pudo leer la dirección del navegador: {e!r}")
            return None

    def _leer(self, hwnd: int, programa: str) -> str | None:
        if not hwnd or not self._iniciar() or self._colgada(hwnd):
            return None
        ahora = time.monotonic()
        recordada = self._barras.get(hwnd)
        if recordada is not None:
            self._barras.move_to_end(hwnd)
            barra, cuando = recordada
            if barra is None and 0 <= ahora - cuando < REINTENTO_S:
                return None
            if barra is not None:
                try:
                    return self._valor(barra)
                except OSError:
                    pass   # la barra ya no está (la ventana cambió o se cerró): se busca otra vez
            self._olvidar(hwnd)
        try:
            barra = self._buscar(hwnd, programa)
        except OSError:
            barra = None
        self._recordar(hwnd, barra, ahora)
        if barra is None:
            return None
        try:
            return self._valor(barra)
        except OSError:
            self._olvidar(hwnd)
            self._recordar(hwnd, None, ahora)
            return None

    def _recordar(self, hwnd: int, barra: int | None, cuando: float) -> None:
        self._barras[hwnd] = (barra, cuando)
        self._barras.move_to_end(hwnd)
        while len(self._barras) > MAX_VENTANAS:
            _, (vieja, _) = self._barras.popitem(last=False)
            self._soltar(vieja)

    def _olvidar(self, hwnd: int) -> None:
        barra, _ = self._barras.pop(hwnd, (None, 0.0))
        self._soltar(barra)

    def _registrar(self, texto: str) -> None:
        if not self._error_registrado:
            self._error_registrado = True
            registrar_error(texto)

    # ------------------------------------------------------------ COM
    def _iniciar(self) -> bool:
        """Crea el objeto de UI Automation la primera vez. False si no se puede usar."""
        if self._uia is not None:
            return self._hilo == threading.get_ident()
        if self._sin_uia:
            return False
        try:
            ole32, _, _ = _bibliotecas()
            ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
            uia = ctypes.c_void_p()
            iid = _guid(_IID_IUIAUTOMATION)
            try:   # CUIAutomation8 (Windows 8 o más nuevo) deja poner un tiempo máximo de espera
                ole32.CoCreateInstance(ctypes.byref(_guid(_CLSID_CUIAUTOMATION8)), None, _CLSCTX_INPROC_SERVER,
                                       ctypes.byref(iid), ctypes.byref(uia))
            except OSError:
                ole32.CoCreateInstance(ctypes.byref(_guid(_CLSID_CUIAUTOMATION)), None, _CLSCTX_INPROC_SERVER,
                                       ctypes.byref(iid), ctypes.byref(uia))
            self._uia = uia.value
            self._hilo = threading.get_ident()
            self._poner_esperas()
            self._recorrido = _interfaz(self._uia, _UIA_RECORRIDO_CONTROLES)
            self._pedido_busqueda = self._pedido((_P_TIPO, _P_CLASE, _P_ID))
            self._pedido_lectura = self._pedido((_P_FOCO, _P_VALOR))
            return True
        except Exception as e:
            self._sin_uia = True
            self._uia = None
            self._registrar(f"UI Automation no está disponible; los sitios se reconocen por el título: {e!r}")
            return False

    def _poner_esperas(self) -> None:
        """Que UI Automation no espere más de ESPERA_MAX_MS a un navegador colgado."""
        uia2 = ctypes.c_void_p()
        try:
            _metodo(self._uia, 0, ctypes.POINTER(_GUID), _PP)(
                self._uia, ctypes.byref(_guid(_IID_IUIAUTOMATION2)), ctypes.byref(uia2))
        except OSError:
            return   # Windows 7: se queda con las esperas normales
        try:
            for indice in (_UIA2_TIEMPO_CONEXION, _UIA2_TIEMPO_TRANSACCION):
                _metodo(uia2.value, indice, wintypes.DWORD)(uia2.value, ESPERA_MAX_MS)
        except OSError:
            pass
        finally:
            _soltar(uia2.value)

    def _pedido(self, propiedades: tuple[int, ...]) -> int:
        pedido = _interfaz(self._uia, _UIA_PEDIDO)
        for p in propiedades:
            _metodo(pedido, _PEDIDO_AGREGAR, ctypes.c_int)(pedido, p)
        return pedido

    @staticmethod
    def _colgada(hwnd: int) -> bool:
        _, _, user32 = _bibliotecas()
        return bool(user32.IsHungAppWindow(hwnd))

    @staticmethod
    def _soltar(barra: int | None) -> None:
        _soltar(barra)

    def _valor(self, barra: int) -> str | None:
        """El texto de la barra (un solo pedido al navegador: valor y foco juntos). OSError si la
        barra ya no existe."""
        elemento = _interfaz(barra, _ELEM_ACTUALIZAR_CACHE, self._pedido_lectura)
        try:
            enfocada = _propiedad(elemento, _P_FOCO)
            valor = _propiedad(elemento, _P_VALOR)
        finally:
            _soltar(elemento)
        if enfocada:   # estás escribiendo en la barra: lo que muestra no es la página
            return None
        return valor if isinstance(valor, str) else None

    def _buscar(self, hwnd: int, programa: str) -> int | None:
        """Busca la barra de direcciones en la ventana, a lo ancho y sin entrar en las páginas.
        Devuelve el elemento (hay que soltarlo) o None."""
        pedido = self._pedido_busqueda
        raiz = _interfaz(self._uia, _UIA_ELEMENTO_DE_VENTANA_CACHE, hwnd, pedido)
        if not raiz:
            return None
        conocido = programa in _CHROMIUM or programa in _FIREFOX
        vivaldi = programa == "vivaldi.exe"   # su interfaz es una página: se entra en la primera
        cola: deque[tuple[int, int, int]] = deque([(raiz, 0, 0)])   # (elemento, nivel, páginas atravesadas)
        encontrada = candidata = None
        llamadas = 0
        try:
            while cola and encontrada is None:
                elemento, nivel, paginas = cola.popleft()
                conservar = False
                try:
                    tipo = _propiedad(elemento, _P_TIPO)
                    clase = _propiedad(elemento, _P_CLASE) or ""
                    if tipo == _EDIT:
                        if clase == _CLASE_OMNIBOX or _propiedad(elemento, _P_ID) == _ID_FIREFOX:
                            encontrada = elemento
                            conservar = True
                        elif candidata is None and not conocido:
                            candidata = elemento
                            conservar = True
                        continue
                    if tipo == _DOCUMENTO or clase in _CLASES_PAGINA:
                        if not (vivaldi and paginas == 0):
                            continue
                        paginas += 1
                    if nivel >= MAX_NIVEL or llamadas >= MAX_LLAMADAS:
                        continue
                    hijo = _interfaz(self._recorrido, _REC_PRIMER_HIJO_CACHE, elemento, pedido)
                    llamadas += 1
                    while hijo:
                        cola.append((hijo, nivel + 1, paginas))
                        if llamadas >= MAX_LLAMADAS:
                            break
                        hijo = _interfaz(self._recorrido, _REC_SIGUIENTE_CACHE, hijo, pedido)
                        llamadas += 1
                except OSError:
                    pass   # ese elemento desapareció mientras se buscaba: se sigue con los demás
                finally:
                    if not conservar:
                        _soltar(elemento)
        finally:
            for elemento, _, _ in cola:
                _soltar(elemento)
        if encontrada is not None:
            _soltar(candidata)
            return encontrada
        return candidata


_lector: LectorDirecciones | None = None


def leer_direccion(hwnd: int, programa: str) -> str | None:
    """Lo que muestra la barra de direcciones de la ventana del navegador `hwnd`, o None."""
    global _lector
    if _lector is None:
        _lector = LectorDirecciones()
    return _lector.leer(hwnd, programa)
