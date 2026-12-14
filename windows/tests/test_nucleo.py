"""Pruebas del núcleo. Desde la carpeta windows:  python -m unittest discover -s tests -v

No tocan el archivo hosts real: usan archivos temporales. Tampoco leen la barra de direcciones de
ningún navegador abierto: el lector de UI Automation se reemplaza por uno falso.
"""
import json
import os
import random
import subprocess
import sys
import tempfile
import types
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nucleo import config, cuenta, direccion, hosts, pausa, procesos, uso  # noqa: E402
from nucleo.config import (AjustesCuenta, AjustesPausa, Almacen, Config, Estado, Horario, Limite, Perfil,  # noqa: E402
                           Pomodoro, normalizar_hora)
from nucleo.motor import Motor  # noqa: E402
from nucleo.uso import Dia, Uso  # noqa: E402

try:
    from nucleo import interfaz  # noqa: E402  (necesita tkinter)
except ImportError:
    interfaz = None

_sin_lector = mock.patch.object(direccion, "leer_direccion", lambda hwnd, programa: None)


def setUpModule():
    # Un Motor sin lector falso nunca lee la barra de direcciones de un navegador de verdad.
    _sin_lector.start()


def tearDownModule():
    _sin_lector.stop()

LUNES = datetime(2026, 11, 16)
SABADO = LUNES + timedelta(days=5)
TODOS = list(range(7))


def leer(ruta):
    with open(ruta, "rb") as f:
        return f.read().decode("utf-8")


def listas(sitios=(), apps=(), partes=(), nombre="Principal"):
    """Los perfiles de un config con un solo perfil: listas(sitios=["youtube.com"])."""
    return [Perfil(nombre, list(sitios), list(apps), list(partes))]


def simple(clave, minutos=None, **valores):
    """Un límite simple: simple("app:discord.exe", 30)."""
    return Limite([clave], minutos=minutos, **valores)


def de_hoy(segundos=None, fecha="2026-11-16", **dia):
    """Un Uso con lo de hoy (`fecha`): de_hoy({"sitio:instagram.com": 600})."""
    return Uso(fecha, {fecha: Dia(dict(segundos or {}), **dia)})


class TestDominios(unittest.TestCase):
    def test_normaliza(self):
        casos = {
            "youtube.com": "youtube.com",
            "  https://www.YouTube.com/watch?v=abc ": "youtube.com",
            "m.facebook.com/": "m.facebook.com",
            "bbc.co.uk": "bbc.co.uk",
            "reddit.com:443": "reddit.com",
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(hosts.normalizar_dominio(entrada), esperado)

    def test_dominio_con_enie(self):
        d = hosts.normalizar_dominio("ñandú.com")
        self.assertTrue(d.startswith("xn--") and d.endswith(".com"), d)

    def test_rechaza(self):
        for entrada in ["", "   ", "hola", "no valido.com", "192.168.0.1", "-malo-.com", "http://"]:
            with self.subTest(entrada=entrada):
                self.assertIsNone(hosts.normalizar_dominio(entrada))


class TestArchivoHosts(unittest.TestCase):
    ORIGINAL = "# hosts de ejemplo\r\n127.0.0.1 mi-servidor.local\r\n"

    def test_agregar_y_quitar(self):
        con = hosts.construir(self.ORIGINAL, ["youtube.com"])
        for linea in ["0.0.0.0 youtube.com", "0.0.0.0 www.youtube.com", "0.0.0.0 m.youtube.com",
                      ":: youtube.com", "127.0.0.1 mi-servidor.local"]:
            self.assertIn(linea, con)
        self.assertEqual(hosts.construir(con, ["youtube.com"]), con)   # idempotente
        self.assertEqual(hosts.construir(con, []), self.ORIGINAL)      # vuelve al original

    def test_variantes_del_traductor_de_google(self):
        v = hosts.variantes("mi-sitio.com")
        self.assertIn("mi--sitio-com.translate.goog", v)
        self.assertIn("www-mi--sitio-com.translate.goog", v)
        self.assertIn("m-mi--sitio-com.translate.goog", v)
        self.assertIn("0.0.0.0 www-youtube-com.translate.goog", hosts.construir(self.ORIGINAL, ["youtube.com"]))

    def test_bloque_sin_cierre_no_borra_lineas_ajenas(self):
        roto = self.ORIGINAL + hosts.MARCA_INICIO + "\r\n0.0.0.0 youtube.com\r\n10.0.0.5 nas.local\r\n"
        limpio = hosts.construir(roto, [])
        self.assertIn("10.0.0.5 nas.local", limpio)
        self.assertNotIn("youtube", limpio)

    def test_aplicar_en_archivo(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "hosts")
            with open(ruta, "wb") as f:
                f.write(self.ORIGINAL.encode())
            self.assertFalse(hosts.aplicar([], ruta))             # nada que hacer
            self.assertTrue(hosts.aplicar(["reddit.com"], ruta))
            self.assertFalse(hosts.aplicar(["reddit.com"], ruta))  # ya estaba
            self.assertIn("0.0.0.0 reddit.com", leer(ruta))
            self.assertTrue(hosts.aplicar([], ruta))
            self.assertEqual(leer(ruta), self.ORIGINAL)


class TestHorarios(unittest.TestCase):
    def test_lunes_es_lunes(self):
        self.assertEqual(LUNES.weekday(), 0)

    def test_horario_normal(self):
        h = Horario([0, 1, 2, 3, 4], "09:00", "17:00")
        self.assertEqual(h.fin_actual(LUNES.replace(hour=10)), LUNES.replace(hour=17))
        self.assertIsNone(h.fin_actual(LUNES.replace(hour=8, minute=59)))
        self.assertIsNone(h.fin_actual(LUNES.replace(hour=17)))
        self.assertIsNone(h.fin_actual(LUNES + timedelta(days=5, hours=10)))   # sábado

    def test_cruza_medianoche(self):
        h = Horario([4], "22:00", "07:00")   # viernes por la noche
        viernes = LUNES + timedelta(days=4)
        sabado_7 = viernes + timedelta(days=1, hours=7)
        self.assertEqual(h.fin_actual(viernes.replace(hour=23)), sabado_7)
        self.assertEqual(h.fin_actual(viernes + timedelta(days=1, hours=6)), sabado_7)
        self.assertIsNone(h.fin_actual(viernes.replace(hour=6)))   # el jueves no está marcado

    def test_dia_completo(self):
        h = Horario([5], "00:00", "00:00")
        sabado = LUNES + timedelta(days=5)
        self.assertEqual(h.fin_actual(sabado.replace(hour=15)), sabado + timedelta(days=1))
        self.assertIsNone(h.fin_actual(sabado + timedelta(days=1, hours=1)))
        self.assertEqual(h.describir(), "Sáb  ·  todo el día")

    def test_proximo_inicio(self):
        cfg = Config(horarios=[Horario([0], "09:00", "10:00")])
        self.assertEqual(cfg.proximo_inicio(LUNES.replace(hour=8)), LUNES.replace(hour=9))
        self.assertEqual(cfg.proximo_inicio(LUNES.replace(hour=9, minute=30)),
                         LUNES + timedelta(days=7, hours=9))

    def test_normalizar_hora(self):
        self.assertEqual(normalizar_hora("9:00"), "09:00")
        self.assertEqual(normalizar_hora("23:59"), "23:59")
        for malo in ["24:00", "9", "09:5", "ab:cd", ""]:
            self.assertIsNone(normalizar_hora(malo))


class TestConfig(unittest.TestCase):
    def test_sesion(self):
        ahora = LUNES.replace(hour=12)
        cfg = Config(sesion_fin=(ahora + timedelta(minutes=30)).isoformat())
        e = cfg.estado(ahora)
        self.assertTrue(e.activo)
        self.assertEqual(e.motivo, "sesión")
        self.assertEqual(e.hasta, ahora + timedelta(minutes=30))
        self.assertFalse(cfg.estado(ahora + timedelta(minutes=31)).activo)

    def test_sesion_y_horario_usa_el_final_mas_tardio(self):
        ahora = LUNES.replace(hour=10)
        cfg = Config(sesion_fin=(ahora + timedelta(minutes=30)).isoformat(),
                     horarios=[Horario([0], "09:00", "12:00")])
        e = cfg.estado(ahora)
        self.assertEqual(e.motivo, "sesión y horario")
        self.assertEqual(e.hasta, LUNES.replace(hour=12))

    def test_guardar_y_cargar(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "config.json")
            a = Almacen(ruta)
            a.cfg.perfiles = listas(sitios=["youtube.com"], apps=["discord.exe"])
            a.cfg.horarios = [Horario([0, 2], "22:00", "07:00")]
            a.guardar()
            b = Almacen(ruta).cfg
            self.assertEqual((b.perfiles, b.horarios), (a.cfg.perfiles, a.cfg.horarios))

    def test_config_danada(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "config.json")
            with open(ruta, "w") as f:
                f.write("{esto no es json")
            self.assertEqual(Almacen(ruta).cfg, Config())
            self.assertTrue(os.path.exists(ruta + ".danado"))


class TestEncadenado(unittest.TestCase):
    """Estado.hasta es el fin real: si al terminar empieza o sigue otro horario sin pausa, sigue."""

    def test_horarios_seguidos(self):
        cfg = Config(horarios=[Horario([0], "09:00", "12:00"), Horario([0], "12:00", "15:00")])
        for hora in (10, 12):
            e = cfg.estado(LUNES.replace(hour=hora))
            self.assertEqual(e.hasta, LUNES.replace(hour=15))
            self.assertEqual(e.motivo, "horario")
            self.assertFalse(e.permanente)
        self.assertFalse(cfg.estado(LUNES.replace(hour=15)).activo)

    def test_cadena_cruza_la_medianoche(self):
        cfg = Config(horarios=[Horario([0], "22:00", "07:00"), Horario([1], "07:00", "09:00"),
                               Horario([1], "08:00", "10:00")])
        self.assertEqual(cfg.estado(LUNES.replace(hour=23)).hasta, LUNES + timedelta(days=1, hours=10))

    def test_un_minuto_libre_corta_la_cadena(self):
        cfg = Config(horarios=[Horario([0], "09:00", "12:00"), Horario([0], "12:01", "15:00")])
        self.assertEqual(cfg.estado(LUNES.replace(hour=10)).hasta, LUNES.replace(hour=12))

    def test_todo_el_dia_lun_a_vie_dura_hasta_el_sabado(self):
        cfg = Config(horarios=[Horario([0, 1, 2, 3, 4], "00:00", "00:00")])
        e = cfg.estado(LUNES.replace(hour=10))
        self.assertEqual(e.hasta, LUNES + timedelta(days=5))   # sábado 00:00, no "mañana"
        self.assertFalse(e.permanente)

    def test_fin_de_semana_completo_dura_hasta_el_lunes(self):
        cfg = Config(horarios=[Horario([5, 6], "00:00", "00:00")])
        sabado = LUNES + timedelta(days=5)
        self.assertEqual(cfg.estado(sabado.replace(hour=15)).hasta, LUNES + timedelta(days=7))

    def test_24_h_seis_dias(self):
        cfg = Config(horarios=[Horario([0, 1, 2, 3, 4, 5], "08:00", "08:00")])
        self.assertFalse(cfg.horarios_sin_pausa())
        self.assertEqual(cfg.estado(LUNES.replace(hour=9)).hasta, LUNES + timedelta(days=6, hours=8))

    def test_sesion_seguida_de_horario(self):
        cfg = Config(sesion_fin=LUNES.replace(hour=10).isoformat(timespec="seconds"),
                     horarios=[Horario([0], "10:00", "11:00")])
        e = cfg.estado(LUNES.replace(hour=9, minute=30))
        self.assertEqual(e.hasta, LUNES.replace(hour=11))
        self.assertEqual(e.motivo, "sesión y horario")

    def test_sesion_con_hueco_no_se_encadena(self):
        cfg = Config(sesion_fin=LUNES.replace(hour=10).isoformat(timespec="seconds"),
                     horarios=[Horario([0], "10:30", "11:00")])
        e = cfg.estado(LUNES.replace(hour=9, minute=30))
        self.assertEqual(e.hasta, LUNES.replace(hour=10))
        self.assertEqual(e.motivo, "sesión")


class TestSinPausa(unittest.TestCase):
    SIN_PAUSA = {
        "24 h desde las 08:00 todos los días": [Horario(TODOS, "08:00", "08:00")],
        "todo el día todos los días": [Horario(TODOS, "00:00", "00:00")],
        "noche y día que se tocan": [Horario(TODOS, "22:00", "07:00"), Horario(TODOS, "07:00", "22:00")],
        "el domingo sigue en el lunes": [Horario([6], "12:00", "12:00"), Horario([0], "12:00", "00:00"),
                                         Horario([1, 2, 3, 4, 5, 6], "00:00", "00:00")],
    }
    CON_PAUSA = {
        "sin horarios": [],
        "todo el día salvo el domingo": [Horario([0, 1, 2, 3, 4, 5], "00:00", "00:00")],
        "un minuto libre": [Horario(TODOS, "22:00", "07:00"), Horario(TODOS, "07:00", "21:59")],
        "falta la noche del domingo": [Horario(TODOS, "07:00", "22:00"),
                                       Horario([0, 1, 2, 3, 4, 5], "22:00", "07:00")],
        "falta el lunes a la mañana": [Horario([0], "12:00", "00:00"),
                                       Horario([1, 2, 3, 4, 5, 6], "00:00", "00:00")],
    }

    def test_detecta_la_semana_cubierta(self):
        for nombre, horarios in self.SIN_PAUSA.items():
            with self.subTest(nombre):
                self.assertTrue(Config(horarios=horarios).horarios_sin_pausa())
        for nombre, horarios in self.CON_PAUSA.items():
            with self.subTest(nombre):
                self.assertFalse(Config(horarios=horarios).horarios_sin_pausa())

    def test_estado_permanente(self):
        cfg = Config(horarios=self.SIN_PAUSA["noche y día que se tocan"])
        for minutos in range(0, 7 * 24 * 60, 97):
            e = cfg.estado(LUNES + timedelta(minutes=minutos))
            self.assertEqual((e.activo, e.hasta, e.permanente, e.motivo), (True, None, True, "horario"))
        cfg.sesion_fin = (LUNES + timedelta(hours=1)).isoformat(timespec="seconds")
        e = cfg.estado(LUNES)
        self.assertEqual((e.activo, e.hasta, e.permanente, e.motivo), (True, None, True, "sesión y horario"))

    def test_coincide_con_revisar_minuto_a_minuto(self):
        azar = random.Random(7)
        horas = ["00:00", "06:00", "07:00", "12:00", "18:00", "22:00", "23:59"]
        semana = [LUNES + timedelta(minutes=i) for i in range(7 * 24 * 60)]
        permanentes = 0
        for _ in range(30):
            horarios = [Horario(sorted({d for d in TODOS if azar.random() < 0.85}) or [0],
                                azar.choice(horas), azar.choice(horas)) for _ in range(azar.randint(1, 3))]
            cfg = Config(horarios=horarios)
            cubierta = all(any(h.fin_actual(t) for h in horarios) for t in semana)
            self.assertEqual(cfg.horarios_sin_pausa(), cubierta, horarios)
            permanentes += cubierta
            for t in azar.sample(semana, 5):
                e = cfg.estado(t)
                if cubierta:
                    self.assertTrue(e.permanente)
                    continue
                self.assertFalse(e.permanente)
                if e.activo:   # todo minuto hasta el fin está bloqueado y el fin es un minuto libre
                    self.assertGreater(e.hasta, t)
                    self.assertFalse(cfg.estado(e.hasta).activo, (horarios, t))
                    paso = t
                    while paso < e.hasta:
                        self.assertTrue(cfg.estado(paso).activo, (horarios, t, paso))
                        paso += timedelta(minutes=53)
        self.assertGreater(permanentes, 0)   # la prueba también cubre casos sin pausa


class Valor:
    """Imita un tk.StringVar / BooleanVar."""

    def __init__(self, valor):
        self.valor = valor

    def get(self):
        return self.valor


class Reloj:
    """Reemplaza a datetime dentro de la interfaz para controlar la hora."""

    def __init__(self, actual: datetime):
        self.actual = actual

    def now(self):
        return self.actual


@unittest.skipIf(interfaz is None, "tkinter no está disponible")
class TestInterfazHorarios(unittest.TestCase):
    def ventana(self, cfg: Config):
        """Un objeto con lo mínimo que usan los métodos de App, sin abrir ninguna ventana."""
        v = types.SimpleNamespace(almacen=types.SimpleNamespace(cfg=cfg), _pie=mock.Mock(),
                                  _guardar_y_aplicar=mock.Mock(), var_horas=Valor("0"), var_minutos=Valor("15"),
                                  var_dias=[Valor(True)] * 7, var_ini=Valor("09:00"), var_fin=Valor("17:00"),
                                  var_perfil_sesion=Valor("Principal"), var_perfil_horario=Valor("Principal"))
        for nombre in ("_hay_bloqueo", "_ya_hay_bloqueo_mas_largo", "_perfil_de_sesion"):
            setattr(v, nombre, types.MethodType(getattr(interfaz.App, nombre), v))
        return v

    def test_hasta_texto(self):
        ahora = LUNES.replace(hour=10)
        self.assertEqual(interfaz.hasta_texto(Estado(True, LUNES.replace(hour=15, minute=30), "horario"), ahora),
                         "hasta hoy a las 15:30")
        self.assertEqual(interfaz.hasta_texto(Estado(True, None, "horario", True), ahora), "sin fin")

    def test_rechaza_horario_que_no_deja_pausa(self):
        cfg = Config(perfiles=listas(sitios=["youtube.com"]), horarios=[Horario(TODOS, "22:00", "07:00")])
        v = self.ventana(cfg)
        v.var_ini, v.var_fin = Valor("07:00"), Valor("22:00")
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso, \
                mock.patch.object(interfaz.messagebox, "askyesno") as pregunta:
            interfaz.App._agregar_horario(v)
        self.assertEqual(aviso.call_args.args[1], "Con este horario el bloqueo no terminaría nunca: "
                                                  "deja al menos un rato libre en la semana.")
        pregunta.assert_not_called()
        v._guardar_y_aplicar.assert_not_called()
        self.assertEqual(cfg.horarios, [Horario(TODOS, "22:00", "07:00")])

    def test_confirmacion_muestra_el_fin_encadenado(self):
        cfg = Config(horarios=[Horario([0], "12:00", "15:00")])
        v = self.ventana(cfg)
        v.var_dias = [Valor(i == 0) for i in range(7)]
        v.var_ini, v.var_fin = Valor("09:00"), Valor("12:00")
        with mock.patch.object(interfaz, "datetime", Reloj(LUNES.replace(hour=10))), \
                mock.patch.object(interfaz.messagebox, "askyesno", return_value=True) as pregunta:
            interfaz.App._agregar_horario(v)
        self.assertIn("hasta hoy a las 15:00", pregunta.call_args.args[1])
        self.assertEqual(len(cfg.horarios), 2)

    def test_avisa_si_alarga_el_bloqueo_aunque_no_este_en_curso(self):
        cfg = Config(horarios=[Horario([0], "09:00", "12:00")])
        v = self.ventana(cfg)
        v.var_dias = [Valor(i == 0) for i in range(7)]
        v.var_ini, v.var_fin = Valor("12:00"), Valor("18:00")
        with mock.patch.object(interfaz, "datetime", Reloj(LUNES.replace(hour=10))), \
                mock.patch.object(interfaz.messagebox, "askyesno", return_value=False) as pregunta:
            interfaz.App._agregar_horario(v)
        self.assertIn("hasta hoy a las 18:00", pregunta.call_args.args[1])
        self.assertEqual(len(cfg.horarios), 1)   # respondió que no

    def test_sesion_calcula_el_fin_al_confirmar(self):
        cfg = Config(perfiles=listas(sitios=["youtube.com"]))
        v = self.ventana(cfg)
        reloj = Reloj(LUNES.replace(hour=10))

        def confirmar_tarde(*_a, **_k):   # el diálogo quedó abierto 20 minutos
            reloj.actual += timedelta(minutes=20)
            return True

        with mock.patch.object(interfaz, "datetime", reloj), \
                mock.patch.object(interfaz.messagebox, "askyesno", side_effect=confirmar_tarde):
            interfaz.App._iniciar_sesion(v)
        self.assertEqual(cfg.sesion_fin, "2026-11-16T10:35:00")   # mismo formato que antes
        v._guardar_y_aplicar.assert_called_once()

    def test_minutos_elegidos(self):
        casos = {("1", "0"): 60, ("2", "30"): 150, ("0", "45"): 45, ("", "20"): 20, ("3", ""): 180,
                 (" 24 ", "0"): 1440, ("0", "1"): 1,
                 ("0", "0"): None, ("", ""): None, ("24", "1"): None, ("25", "0"): None,
                 ("1", "60"): None, ("-1", "30"): None, ("1,5", "0"): None, ("dos", "0"): None}
        for (horas, minutos), esperado in casos.items():
            self.assertEqual(interfaz.minutos_elegidos(horas, minutos), esperado, (horas, minutos))

    def test_texto_minutos(self):
        casos = {1: "1 minuto", 45: "45 minutos", 60: "1 hora", 61: "1 hora y 1 minuto",
                 150: "2 horas y 30 minutos", 1440: "24 horas"}
        for total, esperado in casos.items():
            self.assertEqual(interfaz.texto_minutos(total), esperado)

    def test_sesion_en_horas_y_minutos(self):
        cfg = Config(perfiles=listas(sitios=["youtube.com"]))
        v = self.ventana(cfg)
        v.var_horas, v.var_minutos = Valor("2"), Valor("30")
        with mock.patch.object(interfaz, "datetime", Reloj(LUNES.replace(hour=10))), \
                mock.patch.object(interfaz.messagebox, "askyesno", return_value=True) as pregunta:
            interfaz.App._iniciar_sesion(v)
        self.assertIn("durante 2 horas y 30 minutos, hasta hoy a las 12:30", pregunta.call_args.args[1])
        self.assertEqual(cfg.sesion_fin, "2026-11-16T12:30:00")

    def test_sesion_rechaza_duracion_no_valida(self):
        cfg = Config(perfiles=listas(sitios=["youtube.com"]))
        v = self.ventana(cfg)
        v.var_horas, v.var_minutos = Valor("24"), Valor("30")
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso, \
                mock.patch.object(interfaz.messagebox, "askyesno") as pregunta:
            interfaz.App._iniciar_sesion(v)
        aviso.assert_called_once()
        pregunta.assert_not_called()
        self.assertIsNone(cfg.sesion_fin)

    def test_sesion_muestra_el_fin_real_si_sigue_un_horario(self):
        cfg = Config(perfiles=listas(sitios=["youtube.com"]), horarios=[Horario([0], "10:15", "12:00")])
        v = self.ventana(cfg)
        with mock.patch.object(interfaz, "datetime", Reloj(LUNES.replace(hour=10))), \
                mock.patch.object(interfaz.messagebox, "askyesno", return_value=True) as pregunta:
            interfaz.App._iniciar_sesion(v)
        self.assertIn("hasta hoy a las 12:00", pregunta.call_args.args[1])
        self.assertEqual(cfg.sesion_fin, "2026-11-16T10:15:00")

    def test_sesion_con_bloqueo_permanente_dice_sin_fin(self):
        cfg = Config(perfiles=listas(sitios=["youtube.com"]), horarios=[Horario(TODOS, "00:00", "00:00")])
        v = self.ventana(cfg)
        with mock.patch.object(interfaz, "datetime", Reloj(LUNES.replace(hour=10))), \
                mock.patch.object(interfaz.messagebox, "showinfo") as info, \
                mock.patch.object(interfaz.messagebox, "askyesno") as pregunta:
            interfaz.App._iniciar_sesion(v)
        self.assertIn("sin fin", info.call_args.args[1])
        pregunta.assert_not_called()
        self.assertIsNone(cfg.sesion_fin)

    def test_bloqueo_permanente_viejo_deja_quitar_horarios(self):
        cfg = Config(horarios=[Horario(TODOS, "00:00", "00:00"), Horario([0], "09:00", "10:00")])
        v = self.ventana(cfg)
        v.lista_horarios = types.SimpleNamespace(seleccion=lambda: [0])
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._quitar_horarios(v)
        aviso.assert_not_called()
        self.assertEqual(cfg.horarios, [Horario([0], "09:00", "10:00")])

    def test_bloqueo_normal_no_deja_quitar_horarios(self):
        cfg = Config(sesion_fin=(datetime.now() + timedelta(minutes=30)).isoformat(timespec="seconds"),
                     horarios=[Horario([0], "09:00", "10:00")])
        v = self.ventana(cfg)
        v.lista_horarios = types.SimpleNamespace(seleccion=lambda: [0])
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._quitar_horarios(v)
        aviso.assert_called_once()
        self.assertEqual(len(cfg.horarios), 1)


class TestApps(unittest.TestCase):
    def test_normalizar(self):
        self.assertEqual(procesos.normalizar_app(r'"C:\Program Files\Discord\Discord.exe"'),
                         ("discord.exe", None))
        self.assertEqual(procesos.normalizar_app("Steam")[0], "steam.exe")
        for prohibido in ["explorer.exe", "svchost", "pythonw.exe", "", "a|b"]:
            with self.subTest(prohibido=prohibido):
                nombre, error = procesos.normalizar_app(prohibido)
                self.assertIsNone(nombre)
                self.assertTrue(error)

    def test_listar_incluye_este_proceso(self):
        self.assertIn(os.getpid(), {pid for pid, _ in procesos.listar()})

    def test_nombres_en_ejecucion_excluye_windows(self):
        nombres = procesos.nombres_en_ejecucion()
        self.assertNotIn("explorer.exe", nombres)
        self.assertNotIn("svchost.exe", nombres)


class TestMotor(unittest.TestCase):
    def test_bloquea_y_libera(self):
        if any(n.lower() == "ping.exe" for _, n in procesos.listar()):
            self.skipTest("Ya hay un ping.exe abierto; no se toca.")
        with tempfile.TemporaryDirectory() as d:
            ruta_hosts = os.path.join(d, "hosts")
            with open(ruta_hosts, "wb") as f:
                f.write(b"127.0.0.1 localhost\r\n")
            alm = Almacen(os.path.join(d, "config.json"))
            alm.cfg.perfiles = listas(sitios=["youtube.com"], apps=["ping.exe"])
            # Usa la ventana real en primer plano, pero nunca lee la dirección de un navegador.
            motor = Motor(alm, ruta_hosts, leer_direccion=lambda hwnd, programa: None)
            ping = subprocess.Popen(["ping", "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                estado, cerradas = motor.paso()           # sin bloqueo: no toca nada
                self.assertFalse(estado.activo)
                self.assertEqual(cerradas, [])
                self.assertIsNone(ping.poll())
                self.assertNotIn("youtube", leer(ruta_hosts))

                alm.cfg.sesion_fin = (datetime.now() + timedelta(minutes=5)).isoformat(timespec="seconds")
                estado, cerradas = motor.paso()           # con sesión: cierra ping y bloquea
                self.assertTrue(estado.activo)
                self.assertIn("ping.exe", [c.lower() for c in cerradas])
                ping.wait(timeout=5)
                self.assertIn("0.0.0.0 youtube.com", leer(ruta_hosts))
                self.assertIsNone(motor.error)

                estado, _ = motor.paso(datetime.now() + timedelta(minutes=6))   # terminó la sesión
                self.assertFalse(estado.activo)
                self.assertIsNone(alm.cfg.sesion_fin)
                self.assertNotIn("youtube", leer(ruta_hosts))
            finally:
                if ping.poll() is None:
                    ping.kill()


class TestTitulos(unittest.TestCase):
    def test_palabra_clave(self):
        casos = {"instagram.com": "instagram", "mercadolibre.com.ar": "mercadolibre", "bbc.co.uk": "bbc",
                 "web.whatsapp.com": "whatsapp", "x.com": "x", "twitch.tv": "twitch"}
        for dominio, esperado in casos.items():
            with self.subTest(dominio=dominio):
                self.assertEqual(uso.palabra_clave(dominio), esperado)

    def test_reconoce_el_sitio_por_el_titulo(self):
        casos = [
            ("instagram.com", "Instagram - Google Chrome"),
            ("instagram.com", "Ana (@ana) • Fotos y videos de Instagram — Mozilla Firefox"),
            ("youtube.com", "(3) Gatitos - YouTube - Google Chrome"),
            ("youtube.com", "Gatitos - YouTube y 2 páginas más - Personal: Microsoft Edge"),
            ("reddit.com", "reddit.com/r/python - Brave"),
            ("x.com", "(20) Inicio / X - Google Chrome"),
            ("x.com", "Ana en X: \"hola\" / X y 3 páginas más - Personal - Microsoft Edge"),
            ("x.com", "X"),
        ]
        for dominio, titulo in casos:
            with self.subTest(titulo=titulo):
                self.assertTrue(uso.titulo_coincide(dominio, titulo))

    def test_no_confunde_otros_titulos(self):
        casos = [
            ("instagram.com", "Instagrammers famosos - Google Chrome"),
            ("youtube.com", "Nueva pestaña - Google Chrome"),
            ("x.com", "Oferta 3 x 2 en zapatillas - Google Chrome"),
            ("x.com", "Xbox - Google Chrome"),
            ("x.com", "dropbox.com - Google Chrome"),
            ("facebook.com", "Inicio / X - Google Chrome"),
        ]
        for dominio, titulo in casos:
            with self.subTest(titulo=titulo):
                self.assertFalse(uso.titulo_coincide(dominio, titulo))

    def test_limites_en_uso(self):
        limites = [simple("app:discord.exe", 30), simple("sitio:youtube.com", 30)]
        self.assertEqual(uso.limites_en_uso(limites, "discord.exe", "Discord"), [limites[0]])
        self.assertEqual(uso.limites_en_uso(limites, "chrome.exe", "Gatitos - YouTube"), [limites[1]])
        # Solo en los navegadores: la app de escritorio de YouTube Music no cuenta como el sitio.
        self.assertEqual(uso.limites_en_uso(limites, "notas.exe", "YouTube - Notas"), [])


class TestLimites(unittest.TestCase):
    def test_guardar_y_cargar(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "config.json")
            alm = Almacen(ruta)
            alm.cfg.limites = [simple("app:discord.exe", 45), simple("sitio:instagram.com", 30)]
            alm.guardar()
            self.assertEqual(Almacen(ruta).cfg.limites, alm.cfg.limites)

    def test_descarta_limites_no_validos_y_deja_el_mas_estricto(self):
        cfg = Config.desde_dict({"limites": [
            {"tipo": "sitio", "nombre": "Instagram.com", "minutos": 30},
            {"tipo": "sitio", "nombre": "instagram.com", "minutos": 20},
            {"tipo": "sitio", "nombre": "youtube.com", "minutos": 0},
            {"tipo": "carpeta", "nombre": "x", "minutos": 10},
            {"tipo": "app", "minutos": 10},
            {"tipo": "app", "nombre": "steam.exe", "minutos": "mucho"},
        ]})
        self.assertEqual(cfg.limites, [simple("sitio:instagram.com", 20)])

    def test_uso_del_dia(self):
        l = simple("sitio:instagram.com", 1)
        u = Uso()
        self.assertTrue(u.al_dia(LUNES.date()))
        u.sumar(l, 59)
        self.assertFalse(u.agotado(l))
        self.assertEqual(u.restantes(l), 1)
        u.sumar(l, 1)
        self.assertTrue(u.agotado(l))
        self.assertFalse(u.al_dia(LUNES.date()))
        self.assertTrue(u.agotado(l))
        self.assertTrue(u.al_dia((LUNES + timedelta(days=1)).date()))   # día nuevo: de cero
        self.assertFalse(u.agotado(l))

    def test_uso_guardado_se_recupera(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "uso.json")
            a = uso.AlmacenUso(ruta)
            a.datos.al_dia(LUNES.date())
            a.datos.sumar(simple("app:discord.exe", 10), 125.04)
            a.guardar()
            b = uso.AlmacenUso(ruta).datos
            self.assertEqual(b.dias, {"2026-11-16": Dia({"app:discord.exe": 125.0})})
            self.assertEqual(b.desde, "2026-11-16")
            with open(ruta, "w", encoding="utf-8") as f:
                f.write("{roto")
            self.assertEqual(uso.AlmacenUso(ruta).datos, Uso())


class VentanaFalsa:
    """Imita la ventana en primer plano para el motor y, si se le da `url`, lo que muestra la barra
    de direcciones del navegador (sin `url`, como si no se pudiera leer: se usa el título)."""

    def __init__(self, programa="chrome.exe", titulo="Inicio • Instagram - Google Chrome", hwnd=7, url=None):
        self.actual = procesos.Ventana(hwnd, programa, titulo)
        self.url = url
        self.pestanas = []
        self.lecturas = []

    def __call__(self):
        return self.actual

    def ver(self, titulo, url=None):
        self.actual = procesos.Ventana(self.actual.hwnd, self.actual.programa, titulo)
        self.url = url

    def direccion(self, hwnd, programa):
        self.lecturas.append((hwnd, programa))
        return self.url

    def cerrar(self, hwnd):
        """Como Ctrl+W: queda a la vista otra pestaña."""
        self.pestanas.append(hwnd)
        self.actual = procesos.Ventana(hwnd, self.actual.programa, "Nueva pestaña - Google Chrome")
        self.url = "" if self.url is not None else None
        return True


class TestMotorLimites(unittest.TestCase):
    def preparar(self, d, limites, ventana):
        ruta_hosts = os.path.join(d, "hosts")
        with open(ruta_hosts, "wb") as f:
            f.write(b"127.0.0.1 localhost\r\n")
        alm = Almacen(os.path.join(d, "config.json"))
        alm.cfg.limites = limites
        motor = Motor(alm, ruta_hosts, ventana_activa=ventana, cerrar_pestana=ventana.cerrar,
                      leer_direccion=ventana.direccion)
        return motor, ruta_hosts

    def correr(self, motor, desde, segundos):
        """Un paso por segundo, como la interfaz."""
        for s in range(segundos + 1):
            motor.paso(desde + timedelta(seconds=s))

    def test_cuenta_el_sitio_a_la_vista_y_lo_bloquea_al_agotarse(self):
        with tempfile.TemporaryDirectory() as d:
            ventana = VentanaFalsa()
            l = simple("sitio:instagram.com", 1)
            motor, ruta_hosts = self.preparar(d, [l], ventana)
            inicio = LUNES.replace(hour=10)
            self.correr(motor, inicio, 30)
            self.assertEqual(motor.uso.datos.usados(l), 30)
            self.assertNotIn("instagram", leer(ruta_hosts))

            ventana.actual = procesos.Ventana(7, "chrome.exe", "Gatitos - YouTube - Google Chrome")
            self.correr(motor, inicio + timedelta(seconds=31), 60)   # otra pestaña: no cuenta
            self.assertEqual(motor.uso.datos.usados(l), 30)

            ventana.actual = procesos.Ventana(7, "chrome.exe", "Instagram - Google Chrome")
            self.correr(motor, inicio + timedelta(seconds=100), 31)
            self.assertEqual(motor.agotados, [l])
            self.assertIn("0.0.0.0 instagram.com", leer(ruta_hosts))
            self.assertEqual(ventana.pestanas, [7])                 # cerró la pestaña a la vista
            # El uso quedó guardado al agotarse.
            guardado = uso.AlmacenUso(os.path.join(d, "uso.json")).datos.dias["2026-11-16"]
            self.assertTrue(guardado.s["sitio:instagram.com"] >= 60)
            self.assertEqual(guardado.agotados, ["sitio:instagram.com"])

            # Si vuelves a abrirlo, se cierra otra vez (con una pausa para que el navegador cambie el título).
            _, cerrada = motor._pestana_cerrada
            ventana.actual = procesos.Ventana(7, "chrome.exe", "Instagram - Google Chrome")
            motor.paso(cerrada + timedelta(seconds=1))
            self.assertEqual(ventana.pestanas, [7])
            self.assertEqual(motor.pestanas_cerradas, [])
            motor.paso(cerrada + timedelta(seconds=2))
            self.assertEqual(ventana.pestanas, [7, 7])
            self.assertEqual(motor.pestanas_cerradas, ["sitio:instagram.com"])

            motor.paso(LUNES + timedelta(days=1, seconds=1))         # día nuevo: se libera
            self.assertEqual(motor.agotados, [])
            self.assertNotIn("instagram", leer(ruta_hosts))

    def test_aviso_cuando_quedan_cinco_minutos(self):
        with tempfile.TemporaryDirectory() as d:
            ventana = VentanaFalsa(programa="discord.exe", titulo="Discord")
            l = simple("app:discord.exe", 15)
            motor, _ = self.preparar(d, [l], ventana)
            motor.uso.datos.al_dia(LUNES.date())
            motor.uso.datos.sumar(l, 10 * 60 - 1.5)
            inicio = LUNES.replace(hour=10)
            motor.paso(inicio)
            motor.paso(inicio + timedelta(seconds=1))
            self.assertEqual(motor.por_agotarse, [])
            motor.paso(inicio + timedelta(seconds=2))
            self.assertEqual(motor.por_agotarse, [l])
            motor.paso(inicio + timedelta(seconds=3))
            self.assertEqual(motor.por_agotarse, [])

    def test_no_cuenta_la_pc_suspendida(self):
        with tempfile.TemporaryDirectory() as d:
            ventana = VentanaFalsa(programa="discord.exe", titulo="Discord")
            l = simple("app:discord.exe", 30)
            motor, _ = self.preparar(d, [l], ventana)
            inicio = LUNES.replace(hour=10)
            motor.paso(inicio)
            motor.paso(inicio + timedelta(hours=2))   # hueco de 2 h: la PC estaba suspendida
            self.assertEqual(motor.uso.datos.usados(l), 0)
            self.assertFalse(motor.hay_agotados())

    def test_en_pantalla_lo_que_tiene_limite_y_tiempo(self):
        with tempfile.TemporaryDirectory() as d:
            ventana = VentanaFalsa()
            l = simple("sitio:instagram.com", 1)
            motor, _ = self.preparar(d, [l, simple("app:discord.exe", 30)], ventana)
            inicio = LUNES.replace(hour=10)
            self.correr(motor, inicio, 10)
            self.assertEqual(motor.en_pantalla, [l])
            self.assertEqual(motor.ventana.hwnd, 7)
            ventana.actual = procesos.Ventana(7, "chrome.exe", "Gatitos - YouTube - Google Chrome")
            motor.paso(inicio + timedelta(seconds=11))
            self.assertEqual(motor.en_pantalla, [])
            ventana.actual = procesos.Ventana(7, "chrome.exe", "Instagram - Google Chrome")
            self.correr(motor, inicio + timedelta(seconds=12), 51)
            self.assertEqual(motor.agotados, [l])
            self.assertEqual(motor.en_pantalla, [])        # sin tiempo: ya no hay cuenta, se bloquea

    def test_cierra_la_app_agotada_sin_bloqueo(self):
        if any(n.lower() == "ping.exe" for _, n in procesos.listar()):
            self.skipTest("Ya hay un ping.exe abierto; no se toca.")
        with tempfile.TemporaryDirectory() as d:
            ventana = VentanaFalsa(programa="explorer.exe", titulo="Escritorio")
            l = simple("app:ping.exe", 1)
            motor, _ = self.preparar(d, [l], ventana)
            motor.uso.datos.al_dia(datetime.now().date())
            ping = subprocess.Popen(["ping", "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                estado, cerradas = motor.paso()
                self.assertEqual(cerradas, [])            # todavía le queda tiempo
                motor.uso.datos.sumar(l, 60)
                estado, cerradas = motor.paso()
                self.assertFalse(estado.activo)
                self.assertIn("ping.exe", [c.lower() for c in cerradas])
                ping.wait(timeout=5)
                self.assertTrue(motor.hay_agotados())
            finally:
                if ping.poll() is None:
                    ping.kill()


@unittest.skipIf(interfaz is None, "tkinter no está disponible")
class TestInterfazLimites(unittest.TestCase):
    def ventana(self, cfg: Config, tipo="sitio", nombre="instagram.com", horas="0", minutos="30", uso_hoy=None):
        datos = uso_hoy or Uso()
        v = types.SimpleNamespace(
            almacen=types.SimpleNamespace(cfg=cfg), _pie=mock.Mock(), _guardar_y_aplicar=mock.Mock(),
            motor=types.SimpleNamespace(uso=types.SimpleNamespace(datos=datos), guardar_uso=mock.Mock()),
            tipo=tipo, nombre=nombre, horas=horas, minutos=minutos,
            lista_limites=mock.Mock(seleccion=mock.Mock(return_value=[0])))
        for metodo in ("_no_se_puede_aflojar", "_guardar_limite"):
            setattr(v, metodo, types.MethodType(getattr(interfaz.App, metodo), v))
        v._heredar_uso = interfaz.App._heredar_uso
        return v

    def agregar(self, v) -> bool:
        """Lo que hace el formulario al guardar un límite simple de tiempo."""
        clave, error = interfaz.objetivo_elegido(v.tipo, v.nombre)
        self.assertIsNone(error)
        limite, error = interfaz.limite_elegido([clave], "", True, v.horas, v.minutos, False, "")
        self.assertIsNone(error)
        return v._guardar_limite(limite, None)

    def test_minutos_corto_y_descripcion(self):
        self.assertEqual(interfaz.minutos_corto(45), "45 min")
        self.assertEqual(interfaz.minutos_corto(120), "2 h")
        self.assertEqual(interfaz.minutos_corto(90), "1 h 30 min")
        l = simple("sitio:instagram.com", 30)
        u = de_hoy({"sitio:instagram.com": 12.5 * 60})
        self.assertEqual(interfaz.describir_limite(l, u), "instagram.com  ·  30 min por día  ·  hoy 12 min, quedan 18 min")
        u.sumar(l, 20 * 60)
        self.assertEqual(interfaz.describir_limite(l, u), "instagram.com  ·  30 min por día  ·  se acabó por hoy")

    def test_agrega_y_baja_un_limite(self):
        cfg = Config()
        v = self.ventana(cfg, nombre="https://www.Instagram.com/?utm=1")   # con una ruta sería solo esa parte
        self.agregar(v)
        self.assertEqual(cfg.limites, [simple("sitio:instagram.com", 30)])
        v = self.ventana(cfg, nombre="instagram.com", minutos="15")
        self.agregar(v)
        self.assertEqual(cfg.limites, [simple("sitio:instagram.com", 15)])
        v = self.ventana(cfg, tipo="app", nombre="Discord", horas="1", minutos="0")
        self.agregar(v)
        self.assertEqual(cfg.limites, [simple("app:discord.exe", 60), simple("sitio:instagram.com", 15)])

    def test_rechaza_tiempo_no_valido(self):
        for horas, minutos in [("24", "0"), ("1", "60"), ("dos", "0"), ("-1", "0")]:
            with self.subTest(horas=horas, minutos=minutos):
                limite, error = interfaz.limite_elegido(["sitio:instagram.com"], "", True, horas, minutos, False, "")
                self.assertIsNone(limite)
                self.assertEqual(error, interfaz.ERROR_TIEMPO)
        # 0 minutos sí vale: bloqueado todo el día.
        self.assertEqual(interfaz.limite_elegido(["sitio:instagram.com"], "", True, "0", "0", False, ""),
                         (simple("sitio:instagram.com", 0), None))

    def test_no_deja_quitar_ni_subir_un_limite_agotado(self):
        l = simple("sitio:instagram.com", 30)
        hoy = de_hoy({"sitio:instagram.com": 30 * 60})
        cfg = Config(limites=[l])
        v = self.ventana(cfg, minutos="45", uso_hoy=hoy)
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            self.assertFalse(self.agregar(v))
            interfaz.App._quitar_limites(v)
        self.assertEqual(aviso.call_count, 2)
        self.assertIn("mañana", aviso.call_args.args[1])
        self.assertEqual(cfg.limites, [l])
        v = self.ventana(cfg, minutos="10", uso_hoy=hoy)      # bajarlo sí se puede
        self.agregar(v)
        self.assertEqual(cfg.limites, [simple("sitio:instagram.com", 10)])

    def test_no_deja_quitar_limites_durante_un_bloqueo(self):
        cfg = Config(limites=[simple("app:discord.exe", 30)],
                     sesion_fin=(datetime.now() + timedelta(minutes=10)).isoformat(timespec="seconds"))
        v = self.ventana(cfg)
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._quitar_limites(v)
        aviso.assert_called_once()
        self.assertEqual(len(cfg.limites), 1)
        cfg.sesion_fin = None
        interfaz.App._quitar_limites(v)
        self.assertEqual(cfg.limites, [])

    def test_confirma_si_el_limite_nuevo_ya_esta_agotado(self):
        cfg = Config()
        hoy = de_hoy({"sitio:instagram.com": 40 * 60})   # tenía un límite y lo quitó
        v = self.ventana(cfg, minutos="30", uso_hoy=hoy)
        with mock.patch.object(interfaz.messagebox, "askyesno", return_value=False) as pregunta:
            self.agregar(v)
        pregunta.assert_called_once()
        self.assertIn("Hoy ya usaste instagram.com 40 minutos", pregunta.call_args.args[1])
        self.assertEqual(cfg.limites, [])


class TestCuentaRegresiva(unittest.TestCase):
    def test_formato(self):
        casos = {1499.0: "24:59", 1499.2: "25:00", 59.2: "1:00", 60: "1:00", 0.4: "0:01", 0: "0:00",
                 -3: "0:00", 3600: "1:00:00", 3723: "1:02:03", 60.0000001: "1:00"}
        for segundos, texto in casos.items():
            with self.subTest(segundos=segundos):
                self.assertEqual(cuenta.texto_restante(segundos), texto)

    def test_lineas_nombres_y_aviso(self):
        u = de_hoy({"sitio:instagram.com": 25 * 60})
        lineas = cuenta.lineas_cuenta([simple("app:chrome.exe", 60), simple("sitio:instagram.com", 30)], u)
        self.assertEqual(lineas, [("instagram.com", 300), ("chrome", 3600)])   # la más urgente arriba
        self.assertEqual(cuenta.texto_cuenta(lineas), "instagram.com   5:00\nchrome   1:00:00")
        self.assertTrue(cuenta.en_aviso(lineas))
        self.assertFalse(cuenta.en_aviso(lineas[1:]))

    def test_esquinas(self):
        esperado = {"arriba_izq": (12, 12), "arriba_der": (1808, 12),
                    "abajo_izq": (12, 988), "abajo_der": (1808, 988)}
        for posicion, xy in esperado.items():
            with self.subTest(posicion=posicion):
                self.assertEqual(cuenta.posicion_en_area((0, 0, 1920, 1040), 100, 40, posicion, 12), xy)
        # Una pantalla a la izquierda de la principal tiene coordenadas negativas.
        self.assertEqual(cuenta.posicion_en_area((-1280, 0, 0, 984), 100, 40, "arriba_izq", 12), (-1268, 12))
        self.assertEqual(cuenta.posicion_en_area((-1280, 0, 0, 984), 100, 40, "abajo_der", 12), (-112, 932))
        # Nunca se sale por arriba ni por la izquierda.
        self.assertEqual(cuenta.posicion_en_area((0, 0, 300, 200), 500, 300, "abajo_der", 12), (0, 0))

    def test_ajustes_se_guardan_y_se_validan(self):
        self.assertEqual(Config().cuenta, AjustesCuenta(True, "mediano", "abajo_der"))
        with tempfile.TemporaryDirectory() as d:
            alm = Almacen(os.path.join(d, "config.json"))
            alm.cfg.cuenta = AjustesCuenta(False, "grande", "arriba_izq")
            alm.guardar()
            self.assertEqual(Almacen(alm.ruta).cfg.cuenta, AjustesCuenta(False, "grande", "arriba_izq"))
        self.assertEqual(Config.desde_dict({"cuenta": {"tamano": "enorme", "posicion": "centro"}}).cuenta,
                         AjustesCuenta())
        self.assertEqual(Config.desde_dict({"cuenta": "roto"}).cuenta, AjustesCuenta())
        self.assertEqual(Config.desde_dict({"sitios": ["a.com"]}).cuenta, AjustesCuenta())   # config vieja


@unittest.skipIf(interfaz is None, "tkinter no está disponible")
class TestInterfazCuenta(unittest.TestCase):
    def ventana(self, ajustes=None, en_pantalla=(), limites=(), usados=None):
        cfg = Config(limites=list(limites), cuenta=ajustes or AjustesCuenta())
        v = types.SimpleNamespace(
            almacen=mock.Mock(cfg=cfg), cuenta=mock.Mock(), _pie=mock.Mock(), _previa_hasta=0.0,
            _ultimo_error="", _hwnd_propio=lambda: 99,
            motor=types.SimpleNamespace(en_pantalla=list(en_pantalla), ventana=procesos.Ventana(7, "chrome.exe", "x"),
                                        uso=types.SimpleNamespace(datos=de_hoy(usados or {}))))
        for nombre in ("_actualizar_cuenta", "_lineas_vista_previa", "_vista_previa_cuenta"):
            setattr(v, nombre, types.MethodType(getattr(interfaz.App, nombre), v))
        return v

    def test_muestra_lo_que_esta_a_la_vista_o_se_oculta(self):
        l = simple("sitio:instagram.com", 30)
        v = self.ventana(en_pantalla=[l], usados={"sitio:instagram.com": 600})
        v._actualizar_cuenta()
        v.cuenta.mostrar.assert_called_once_with([("instagram.com", 1200)], v.almacen.cfg.cuenta, 7)
        v = self.ventana(en_pantalla=[])
        v._actualizar_cuenta()
        v.cuenta.ocultar.assert_called_once()
        v = self.ventana(ajustes=AjustesCuenta(visible=False), en_pantalla=[l])
        v._actualizar_cuenta()
        v.cuenta.ocultar.assert_called_once()
        v.cuenta.mostrar.assert_not_called()

    def test_vista_previa_aunque_no_haya_nada_a_la_vista(self):
        v = self.ventana(ajustes=AjustesCuenta(visible=False))
        v._vista_previa_cuenta()
        v.cuenta.mostrar.assert_called_once_with([("instagram.com", 24 * 60 + 59)], v.almacen.cfg.cuenta, 99)
        self.assertIn("desactivada", v._pie.call_args.args[0])
        # Con límites, usa el primero que tiene tiempo.
        v = self.ventana(limites=[simple("app:discord.exe", 10), simple("sitio:x.com", 20)],
                         usados={"app:discord.exe": 600})
        v._vista_previa_cuenta()
        v.cuenta.mostrar.assert_called_once_with([("x.com", 1200)], v.almacen.cfg.cuenta, 99)

    def test_cambiar_opciones_las_guarda(self):
        v = self.ventana()
        v.var_cuenta = Valor(True)
        v.cmb_cuenta_tamano = mock.Mock(get=mock.Mock(return_value="Grande"))
        v.cmb_cuenta_posicion = mock.Mock(get=mock.Mock(return_value="Arriba a la izquierda"))
        interfaz.App._cambiar_cuenta(v)
        self.assertEqual(v.almacen.cfg.cuenta, AjustesCuenta(True, "grande", "arriba_izq"))
        v.almacen.guardar.assert_called_once()
        v.cuenta.mostrar.assert_called_once()           # se ve un momento, para ver cómo queda
        v.var_cuenta = Valor(False)
        interfaz.App._cambiar_cuenta(v)
        self.assertFalse(v.almacen.cfg.cuenta.visible)
        v.cuenta.ocultar.assert_called_once()


class TestObjetivos(unittest.TestCase):
    def test_normalizar(self):
        casos = {
            "app:Discord.exe": "app:discord.exe",
            " sitio:WWW.Instagram.com/ ": "sitio:instagram.com",
            "sitio:Reddit.com/r/popular/": "sitio:reddit.com/r/popular",
            "parte:youtube_shorts": "parte:youtube_shorts",
            "app:com.instagram.android": "app:com.instagram.android",
            "app:League of Legends.exe": "app:league of legends.exe",   # hay programas con espacios
        }
        for entrada, esperado in casos.items():
            with self.subTest(entrada=entrada):
                self.assertEqual(config.normalizar_objetivo(entrada), esperado)
        for malo in ["", "discord.exe", "app:", "app:a|b.exe", "app:c:/x.exe", "sitio:hola", "sitio:",
                     "parte:tiktok", "carpeta:x", None, 3]:
            with self.subTest(malo=malo):
                self.assertIsNone(config.normalizar_objetivo(malo))

    def test_nombres_y_partes(self):
        self.assertEqual(config.nombre_objetivo("parte:instagram_reels"), "Instagram Reels")
        self.assertEqual(config.nombre_objetivo("app:discord.exe"), "discord.exe")
        self.assertEqual(config.dominio_de("sitio:x.com"), "x.com")
        self.assertIsNone(config.dominio_de("sitio:reddit.com/r/popular"))   # una ruta no bloquea el sitio entero
        self.assertIsNone(config.dominio_de("app:x.exe"))
        self.assertEqual(config.app_de("app:discord.exe"), "discord.exe")
        self.assertIsNone(config.app_de("sitio:x.com"))


class TestLimitesNuevos(unittest.TestCase):
    NUEVO = {"objetivos": ["sitio:instagram.com", "app:com.instagram.android"], "grupo": "Redes", "minutos": 30,
             "minutos_finde": 60, "aperturas": 10, "aperturas_finde": None}

    def test_lee_el_formato_nuevo_y_lo_escribe_igual(self):
        l = Limite.desde_dict(self.NUEVO)
        self.assertEqual(l, Limite(["app:com.instagram.android", "sitio:instagram.com"], "Redes", 30, 60, 10, None))
        self.assertEqual(l.clave, "grupo:Redes")
        self.assertEqual(l.nombre, "Redes")
        self.assertTrue(l.compartido)
        with tempfile.TemporaryDirectory() as d:
            alm = Almacen(os.path.join(d, "config.json"))
            alm.cfg.limites = [l, simple("app:discord.exe", 45)]
            alm.guardar()
            with open(alm.ruta, encoding="utf-8") as f:
                escrito = json.load(f)["limites"]
            self.assertEqual(escrito, [
                {"objetivos": ["app:com.instagram.android", "sitio:instagram.com"], "grupo": "Redes",
                 "minutos": 30, "minutos_finde": 60, "aperturas": 10, "aperturas_finde": None},
                {"objetivos": ["app:discord.exe"], "grupo": None, "minutos": 45, "minutos_finde": None,
                 "aperturas": None, "aperturas_finde": None}])
            self.assertEqual(Almacen(alm.ruta).cfg.limites, [l, simple("app:discord.exe", 45)])

    def test_lee_el_formato_viejo(self):
        cfg = Config.desde_dict({"limites": [{"tipo": "app", "nombre": "Discord.exe", "minutos": 30},
                                             {"tipo": "sitio", "nombre": "x.com", "minutos": "45"}]})
        self.assertEqual(cfg.limites, [simple("app:discord.exe", 30), simple("sitio:x.com", 45)])
        self.assertEqual(cfg.limites[0].clave, "app:discord.exe")
        self.assertEqual(cfg.limites[0].nombre, "discord.exe")

    def test_descarta_los_no_validos(self):
        malos = [
            {"objetivos": ["sitio:a.com", "sitio:b.com"], "minutos": 30},   # compartido sin nombre
            {"objetivos": ["sitio:a.com"]},                                  # sin minutos ni aperturas
            {"objetivos": ["sitio:a.com"], "minutos_finde": 30},
            {"objetivos": ["sitio:a.com"], "minutos": 1440},
            {"objetivos": ["sitio:a.com"], "minutos": -1},
            {"objetivos": ["sitio:a.com"], "aperturas": 0},
            {"objetivos": ["sitio:a.com"], "aperturas": 1000},
            {"objetivos": ["sitio:a.com"], "minutos": True},
            {"objetivos": ["sitio:a.com"], "minutos": "mucho"},
            {"objetivos": [], "minutos": 30},
            {"objetivos": ["nada"], "minutos": 30},
            {"objetivos": "sitio:a.com", "minutos": 30},
            "roto",
        ]
        for malo in malos:
            with self.subTest(malo=malo):
                self.assertIsNone(Limite.desde_dict(malo))
        # Con un solo objetivo el nombre del grupo no se usa; 0 minutos vale (bloqueado todo el día).
        self.assertEqual(Limite.desde_dict({"objetivos": ["sitio:a.com", "Sitio:A.com"], "grupo": "X", "minutos": 0}),
                         simple("sitio:a.com", 0))

    def test_repetidos_queda_lo_mas_estricto(self):
        cfg = Config.desde_dict({"limites": [
            {"objetivos": ["sitio:a.com", "sitio:b.com"], "grupo": "Redes", "minutos": 30, "aperturas": 10},
            {"objetivos": ["sitio:c.com", "sitio:a.com"], "grupo": "Redes", "minutos": 60, "minutos_finde": 20},
            {"tipo": "sitio", "nombre": "a.com", "minutos": 50},
            {"objetivos": ["sitio:a.com"], "minutos": 40, "minutos_finde": 90},
        ]})
        self.assertEqual(cfg.limites, [
            Limite(["sitio:a.com", "sitio:b.com", "sitio:c.com"], "Redes", 30, 20, 10, None),
            simple("sitio:a.com", 40, minutos_finde=50),
        ])

    def test_valores_de_la_semana_y_del_finde(self):
        shorts = simple("parte:youtube_shorts", 0, minutos_finde=20)
        semana = [(LUNES + timedelta(days=i)).date() for i in range(7)]
        self.assertEqual([shorts.minutos_del_dia(d) for d in semana], [0, 0, 0, 0, 0, 20, 20])
        self.assertFalse(shorts.con_cupo(LUNES.date()))
        self.assertTrue(shorts.con_cupo(SABADO.date()))
        igual = simple("app:x.exe", 30, aperturas=5)   # sin valores del finde: los mismos
        self.assertEqual((igual.minutos_del_dia(SABADO.date()), igual.aperturas_del_dia(SABADO.date())), (30, 5))
        self.assertEqual(simple("app:x.exe", aperturas=5, aperturas_finde=2).aperturas_del_dia(SABADO.date()), 2)
        self.assertFalse(Config(limites=[simple("sitio:a.com", 0)]).hay_cupos())
        self.assertTrue(Config(limites=[shorts]).hay_cupos())
        self.assertTrue(Config(limites=[simple("sitio:a.com", aperturas=3)]).hay_cupos())

    def test_objetivos_medidos(self):
        cfg = Config(perfiles=listas(sitios=["youtube.com"], apps=["steam.exe"]),
                     limites=[Limite(["sitio:a.com", "app:x.exe"], "G", 30), simple("sitio:youtube.com", 10)])
        self.assertEqual(cfg.objetivos_medidos(),
                         {"sitio:youtube.com", "app:steam.exe", "sitio:a.com", "app:x.exe"})
        self.assertEqual(cfg.limite("grupo:G").nombre, "G")


class TestAflojar(unittest.TestCase):
    def test_que_afloja_y_que_no(self):
        base = Limite(["sitio:a.com", "sitio:b.com"], "Redes", 30, 60, 10, None)
        aflojan = {
            "borrarlo": None,
            "más minutos": replace(base, minutos=31),
            "más minutos el finde": replace(base, minutos_finde=61),
            "sin tope de tiempo": replace(base, minutos=None),
            "más aperturas": replace(base, aperturas=11),
            "más aperturas el finde": replace(base, aperturas_finde=12),
            "sin tope de aperturas": replace(base, aperturas=None),
            "quitar objetivos": Limite(["sitio:a.com"], None, 30, 60, 10),
        }
        no_aflojan = {
            "igual": base,
            "renombrar": replace(base, grupo="Social"),
            "bajar todo": replace(base, minutos=20, minutos_finde=None),
            "agregar objetivos": replace(base, objetivos=["app:c.exe", "sitio:a.com", "sitio:b.com"]),
            "menos aperturas el finde": replace(base, aperturas_finde=5),
            "0 minutos": replace(base, minutos=0),
        }
        for nombre, despues in aflojan.items():
            with self.subTest(nombre):
                self.assertTrue(config.afloja(base, despues))
        for nombre, despues in no_aflojan.items():
            with self.subTest(nombre):
                self.assertFalse(config.afloja(base, despues))
        self.assertFalse(config.afloja(None, base))   # crear un límite


class TestUsoHistorial(unittest.TestCase):
    def test_lee_el_uso_viejo(self):
        u = Uso.desde_dict({"fecha": "2026-11-20", "segundos": {"sitio:x.com": 125.5, "app:y.exe": "malo"}})
        self.assertEqual(u.dias, {"2026-11-20": Dia({"sitio:x.com": 125.5})})
        self.assertTrue(u.al_dia(datetime(2026, 11, 20, 10)))
        self.assertEqual(u.usados(simple("sitio:x.com", 30)), 125.5)   # el uso de hoy sigue valiendo
        self.assertEqual(u.desde, "2026-11-20")

    def test_formato_en_disco(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "uso.json")
            a = uso.AlmacenUso(ruta)
            a.datos.al_dia(LUNES.replace(hour=10))
            a.datos.registrar({"app:discord.exe", "grupo:Redes"}, LUNES.replace(hour=10), 2.0)
            a.datos.marcar("agotados", "grupo:Redes")
            a.datos.marcar("choques", "parte:youtube_shorts")
            a.guardar()
            with open(ruta, encoding="utf-8") as f:
                self.assertEqual(json.load(f), {"desde": "2026-11-16", "mejor_racha": 0, "dias": {"2026-11-16": {
                    "s": {"app:discord.exe": 2.0, "grupo:Redes": 2.0},
                    "aperturas": {"app:discord.exe": 1, "grupo:Redes": 1},
                    "agotados": ["grupo:Redes"], "choques": ["parte:youtube_shorts"], "pausas": 0,
                    "total": 2.0}},   # el total cuenta el paso una vez, aunque sean dos claves
                    "pausas_activas": {}})
            self.assertEqual(uso.AlmacenUso(ruta).datos.dias, a.datos.dias)

    def test_tiempo_de_hoy_segun_el_dia(self):
        shorts = simple("parte:youtube_shorts", 0, minutos_finde=20)
        u = Uso()
        u.al_dia(LUNES.replace(hour=9))
        self.assertTrue(u.agotado(shorts))            # 0 minutos: bloqueado todo el día
        self.assertEqual(u.restantes(shorts), 0)
        u.al_dia(SABADO.replace(hour=9))
        self.assertFalse(u.agotado(shorts))
        self.assertEqual(u.restantes(shorts), 20 * 60)
        u.sumar(shorts, 20 * 60)
        self.assertTrue(u.agotado(shorts))
        self.assertIsNone(u.restantes(simple("app:x.exe", aperturas=3)))   # sin tope de tiempo

    def test_cuenta_las_aperturas(self):
        u = Uso()
        t = LUNES.replace(hour=10)
        u.al_dia(t)
        self.assertEqual(u.registrar({"app:x.exe"}, t, 0), {"app:x.exe"})          # primera vez en el día
        self.assertEqual(u.registrar({"app:x.exe"}, t + timedelta(seconds=1), 1), set())
        # Se va 59 s y vuelve: es la misma apertura.
        self.assertEqual(u.registrar({"app:x.exe"}, t + timedelta(seconds=60), 1), set())
        # Se va 60 s y vuelve: apertura nueva.
        self.assertEqual(u.registrar({"app:x.exe"}, t + timedelta(seconds=120), 1), {"app:x.exe"})
        self.assertEqual(u.hoy.aperturas, {"app:x.exe": 2})
        self.assertEqual(u.segundos("app:x.exe"), 3)
        # A las 00:00 empieza de cero aunque siga en primer plano.
        medianoche = LUNES + timedelta(days=1)
        u.al_dia(medianoche)
        self.assertEqual(u.registrar({"app:x.exe"}, medianoche, 1), {"app:x.exe"})
        self.assertEqual(u.hoy.aperturas, {"app:x.exe": 1})

    def test_agotado_por_aperturas_con_un_minuto_de_gracia(self):
        l = simple("sitio:x.com", aperturas=2)
        u = Uso()
        t = LUNES.replace(hour=10)
        u.al_dia(t)
        u.registrar({"sitio:x.com"}, t, 0)
        u.al_dia(t + timedelta(minutes=5))
        u.registrar({"sitio:x.com"}, t + timedelta(minutes=5), 0)   # la última apertura
        self.assertEqual(u.aperturas_restantes(l), 0)
        u.al_dia(t + timedelta(minutes=5, seconds=59))
        self.assertFalse(u.agotado(l))                                # la apertura en curso sigue
        self.assertTrue(u.se_puede_aflojar(l))
        u.al_dia(t + timedelta(minutes=6))
        self.assertTrue(u.agotado(l))                                 # 60 s fuera: se acabó
        self.assertFalse(u.se_puede_aflojar(l))

    def test_compartidos_sin_doble_conteo(self):
        redes = Limite(["sitio:instagram.com", "sitio:x.com"], "Redes", 30)
        x = simple("sitio:x.com", 10)
        claves = uso.claves_a_contar([redes, x], {"sitio:instagram.com", "sitio:x.com"})
        self.assertEqual(claves, {"sitio:instagram.com", "sitio:x.com", "grupo:Redes"})
        u = Uso()
        u.al_dia(LUNES)
        u.registrar(claves, LUNES, 1)
        self.assertEqual(u.usados(redes), 1)    # una sola vez, aunque los dos estén a la vista
        self.assertEqual(u.usados(x), 1)
        self.assertEqual(u.abiertas(redes), 1)
        self.assertEqual(uso.claves_a_contar([redes], {"app:otra.exe"}), {"app:otra.exe"})

    def test_racha_y_mejor_racha(self):
        u = Uso()
        u.al_dia(LUNES.date())                        # empieza el historial
        self.assertEqual(u.desde, "2026-11-16")
        self.assertEqual(u.racha(LUNES.date()), 1)    # hoy cuenta mientras no se agote nada
        for i in range(1, 5):
            u.al_dia((LUNES + timedelta(days=i)).date())
        viernes = (LUNES + timedelta(days=4)).date()
        self.assertEqual(u.racha(viernes), 5)
        self.assertEqual(u.mejor_racha, 4)            # la guardada es la de los días ya terminados
        self.assertEqual(u.mejor(viernes), 5)
        u.marcar("agotados", "app:x.exe")             # el viernes se agota un límite
        self.assertEqual(u.racha(viernes), 0)
        self.assertEqual(u.mejor(viernes), 4)
        u.al_dia(SABADO.date())
        self.assertEqual(u.racha(SABADO.date()), 1)
        self.assertEqual(u.mejor_racha, 4)
        u.marcar("choques", "parte:youtube_shorts")   # un límite de 0 minutos no corta la racha
        self.assertEqual(u.racha(SABADO.date()), 1)
        martes = (SABADO + timedelta(days=3)).date()  # días sin datos (la PC apagada) no la cortan
        u.al_dia(martes)
        self.assertEqual(u.racha(martes), 4)
        # `desde` evita inventar rachas antes de que hubiera historial.
        self.assertEqual(Uso.desde_dict({"desde": "2026-11-20", "dias": {}}).racha(date(2026, 11, 22)), 3)

    def test_guarda_56_dias(self):
        u = Uso()
        inicio = LUNES.date()
        u.al_dia(inicio)
        u.marcar("agotados", "app:x.exe")             # el primer día corta la racha
        for i in range(1, 70):
            u.al_dia(inicio + timedelta(days=i))
            u.sumar("app:x.exe", 60)
        hoy = inicio + timedelta(days=69)
        self.assertEqual(len(u.dias), 56)
        self.assertEqual(min(u.dias), (hoy - timedelta(days=55)).isoformat())
        # Ese día ya no está, pero la racha sigue empezando el día siguiente.
        self.assertEqual(u.desde, (inicio + timedelta(days=1)).isoformat())
        self.assertEqual(u.racha(hoy), 69)

    def test_se_puede_aflojar(self):
        tiempo = simple("sitio:a.com", 30)
        cero = simple("parte:youtube_shorts", 0)
        u = de_hoy()
        self.assertTrue(u.se_puede_aflojar(tiempo))
        self.assertTrue(u.se_puede_aflojar(cero))      # 0 minutos que no bloquearon nada: no es una trampa
        u.marcar("choques", cero.clave)
        self.assertFalse(u.se_puede_aflojar(cero))
        u.sumar(tiempo, 30 * 60)
        self.assertFalse(u.se_puede_aflojar(tiempo))   # agotado
        self.assertFalse(de_hoy(agotados=["sitio:a.com"]).se_puede_aflojar(tiempo))   # se agotó hoy

    def test_renombrar_y_heredar(self):
        u = de_hoy({"grupo:Redes": 600, "sitio:a.com": 300}, aperturas={"grupo:Redes": 4, "sitio:a.com": 2},
                   agotados=["grupo:Redes"])
        u.dias["2026-11-15"] = Dia({"grupo:Redes": 100})
        u.renombrar("grupo:Redes", "grupo:Social")
        self.assertEqual(u.hoy, Dia({"grupo:Social": 600, "sitio:a.com": 300}, {"grupo:Social": 4, "sitio:a.com": 2},
                                    ["grupo:Social"]))
        self.assertEqual(u.dias["2026-11-15"].s, {"grupo:Social": 100})
        u.heredar_hoy("sitio:a.com", "grupo:Nuevo")
        self.assertEqual((u.segundos("grupo:Nuevo"), u.hoy.aperturas["grupo:Nuevo"]), (300, 2))
        self.assertEqual(u.segundos("sitio:a.com"), 300)   # el objetivo conserva lo suyo

    def test_totales_y_promedio(self):
        u = Uso(desde="2026-11-14", dias={
            "2026-11-14": Dia({"app:x.exe": 600}),
            "2026-11-15": Dia({"app:x.exe": 300, "sitio:a.com": 60, "grupo:G": 360}, agotados=["grupo:G"]),
            "2026-11-16": Dia({"app:x.exe": 900})})
        self.assertEqual(u.totales(LUNES.date(), 3), [(date(2026, 11, 14), 600, False),
                                                      (date(2026, 11, 15), 360, True),   # sin sumar el grupo
                                                      (date(2026, 11, 16), 900, False)])
        self.assertEqual(len(u.totales(LUNES.date())), 7)
        self.assertEqual(u.promedio("app:x.exe", LUNES.date()), 600)   # 3 días desde que hay historial


class TestMotorLimitesNuevos(unittest.TestCase):
    """El motor con aperturas, compartidos y límites de 0 minutos. No ve ni cierra programas de verdad."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.dir = carpeta.name
        self.abiertos: list[tuple[int, str]] = []
        self.cerrados: list[int] = []
        for nombre, falso in (("listar", lambda: list(self.abiertos)), ("terminar", self.terminar)):
            parche = mock.patch.object(procesos, nombre, falso)
            parche.start()
            self.addCleanup(parche.stop)

    def terminar(self, pid):
        self.cerrados.append(pid)
        self.abiertos = [p for p in self.abiertos if p[0] != pid]
        return True

    def motor(self, limites, ventana, **cfg):
        self.ruta_hosts = os.path.join(self.dir, "hosts")
        with open(self.ruta_hosts, "wb") as f:
            f.write(b"127.0.0.1 localhost\r\n")
        alm = Almacen(os.path.join(self.dir, "config.json"))
        alm.cfg.limites = limites
        for nombre, valor in cfg.items():
            setattr(alm.cfg, nombre, valor)
        return Motor(alm, self.ruta_hosts, ventana_activa=ventana, cerrar_pestana=ventana.cerrar,
                     leer_direccion=ventana.direccion)

    def test_aperturas_con_tope(self):
        ventana = VentanaFalsa()
        l = simple("sitio:instagram.com", aperturas=2)
        m = self.motor([l], ventana)
        t = LUNES.replace(hour=10)
        m.paso(t)
        self.assertEqual((m.uso.datos.abiertas(l), m.en_pantalla, m.ultima_apertura), (1, [l], []))
        ventana.actual = procesos.Ventana(7, "chrome.exe", "Gatitos - YouTube - Google Chrome")
        m.paso(t + timedelta(seconds=30))
        ventana.actual = procesos.Ventana(7, "chrome.exe", "Instagram - Google Chrome")
        m.paso(t + timedelta(seconds=40))                       # volvió antes de 60 s: la misma apertura
        self.assertEqual(m.uso.datos.abiertas(l), 1)
        ventana.actual = procesos.Ventana(7, "chrome.exe", "Gatitos - YouTube - Google Chrome")
        m.paso(t + timedelta(seconds=41))
        ventana.actual = procesos.Ventana(7, "chrome.exe", "Instagram - Google Chrome")
        m.paso(t + timedelta(seconds=100))                      # 60 s fuera: apertura nueva, la última
        self.assertEqual(m.uso.datos.abiertas(l), 2)
        self.assertEqual(m.ultima_apertura, [l])
        self.assertEqual(m.agotados, [])
        ventana.actual = procesos.Ventana(7, "chrome.exe", "Gatitos - YouTube - Google Chrome")
        m.paso(t + timedelta(seconds=159))
        self.assertEqual(m.agotados, [])                        # todavía no pasó un minuto
        self.assertNotIn("instagram", leer(self.ruta_hosts))
        m.paso(t + timedelta(seconds=160))
        self.assertEqual(m.agotados, [l])
        self.assertIn("0.0.0.0 instagram.com", leer(self.ruta_hosts))
        self.assertEqual(m.uso.datos.hoy.agotados, ["sitio:instagram.com"])
        self.assertEqual(m.uso.datos.hoy.choques, [])
        ventana.actual = procesos.Ventana(7, "chrome.exe", "Instagram - Google Chrome")
        m.paso(t + timedelta(seconds=161))                      # otra apertura: se bloquea y no suma
        self.assertEqual(m.uso.datos.abiertas(l), 2)
        self.assertEqual(m.pestanas_cerradas, ["sitio:instagram.com"])
        self.assertEqual(m.uso.datos.hoy.choques, ["sitio:instagram.com"])
        self.assertEqual(m.uso.datos.racha(LUNES.date()), 0)

    def test_cero_minutos_bloquea_todo_el_dia(self):
        shorts = simple("sitio:instagram.com", 0, minutos_finde=20)
        ventana = VentanaFalsa(titulo="Gatitos - YouTube - Google Chrome")
        m = self.motor([shorts], ventana)
        m.paso(LUNES.replace(hour=10))
        self.assertEqual(m.agotados, [shorts])
        self.assertIn("0.0.0.0 instagram.com", leer(self.ruta_hosts))
        self.assertEqual((m.uso.datos.hoy.agotados, m.uso.datos.hoy.choques), ([], []))
        self.assertTrue(m.uso.datos.se_puede_aflojar(shorts))   # todavía no bloqueó nada
        ventana.actual = procesos.Ventana(7, "chrome.exe", "Instagram - Google Chrome")
        m.paso(LUNES.replace(hour=10, second=1))
        self.assertEqual(m.pestanas_cerradas, ["sitio:instagram.com"])
        self.assertEqual(m.uso.datos.hoy.choques, ["sitio:instagram.com"])
        self.assertEqual(m.uso.datos.hoy.agotados, [])          # no corta la racha
        self.assertEqual(m.uso.datos.usados(shorts), 0)         # lo bloqueado no suma
        self.assertFalse(m.uso.datos.se_puede_aflojar(shorts))
        m.paso(SABADO.replace(hour=10))                         # el finde tiene 20 minutos
        self.assertEqual(m.agotados, [])
        self.assertNotIn("instagram", leer(self.ruta_hosts))

    def test_compartido_suma_una_vez_y_bloquea_todo(self):
        redes = Limite(["app:juego-de-prueba.exe", "sitio:instagram.com", "sitio:x.com"], "Redes", 1)
        ventana = VentanaFalsa(titulo="Instagram / X - Google Chrome")   # coincide con los dos sitios
        self.abiertos = [(4242, "Juego-De-Prueba.exe")]
        m = self.motor([redes], ventana)
        t = LUNES.replace(hour=10)
        for s in range(31):
            m.paso(t + timedelta(seconds=s))
        datos = m.uso.datos
        self.assertEqual([datos.segundos(c) for c in ("grupo:Redes", "sitio:instagram.com", "sitio:x.com")],
                         [30, 30, 30])
        self.assertEqual(datos.abiertas(redes), 1)
        self.assertEqual(self.cerrados, [])
        ventana.actual = procesos.Ventana(8, "juego-de-prueba.exe", "Juego")
        cerradas = []
        for s in range(31, 62):
            cerradas += m.paso(t + timedelta(seconds=s))[1]
        self.assertEqual(datos.segundos("grupo:Redes"), 60)
        # Pasar del sitio a la app es una apertura nueva de la app, pero sigue la misma del grupo.
        self.assertEqual(datos.hoy.aperturas["app:juego-de-prueba.exe"], 1)
        self.assertEqual(datos.abiertas(redes), 1)
        self.assertEqual(m.agotados, [redes])
        self.assertEqual((self.cerrados, cerradas), ([4242], ["Juego-De-Prueba.exe"]))
        self.assertEqual((datos.hoy.agotados, datos.hoy.choques), (["grupo:Redes"], ["grupo:Redes"]))
        self.assertIn("0.0.0.0 instagram.com", leer(self.ruta_hosts))
        self.assertIn("0.0.0.0 x.com", leer(self.ruta_hosts))

    def test_mide_las_listas_y_no_lo_bloqueado(self):
        ventana = VentanaFalsa(titulo="Gatitos - YouTube - Google Chrome")
        m = self.motor([], ventana, perfiles=listas(sitios=["youtube.com"]))
        t = LUNES.replace(hour=10)
        for s in range(11):
            m.paso(t + timedelta(seconds=s))
        self.assertEqual(m.uso.datos.segundos("sitio:youtube.com"), 10)
        self.assertEqual(m.uso.datos.hoy.aperturas, {"sitio:youtube.com": 1})
        self.assertTrue(os.path.exists(os.path.join(self.dir, "uso.json")))
        m.almacen.cfg.sesion_fin = (t + timedelta(minutes=5)).isoformat(timespec="seconds")
        for s in range(11, 21):                                  # durante una sesión no suma
            m.paso(t + timedelta(seconds=s))
        self.assertEqual(m.uso.datos.segundos("sitio:youtube.com"), 10)
        ventana.actual = procesos.Ventana(9, "editor-de-prueba.exe", "Sin título")
        m.paso(t + timedelta(seconds=21))                       # lo que no está en las listas no se mide
        self.assertEqual(set(m.uso.datos.hoy.s), {"sitio:youtube.com"})

    def test_rutas_y_partes_no_van_al_hosts(self):
        ruta, parte = simple("sitio:reddit.com/r/popular", 0), simple("parte:youtube_shorts", 0)
        ventana = VentanaFalsa(titulo="r/popular - Reddit - Google Chrome")
        m = self.motor([ruta, parte], ventana)
        m.paso(LUNES.replace(hour=10))
        self.assertEqual(m.agotados, [ruta, parte])
        self.assertNotIn("reddit", leer(self.ruta_hosts))
        self.assertNotIn("youtube", leer(self.ruta_hosts))
        self.assertEqual(m.a_la_vista, set())   # sin la URL todavía no se reconocen
        self.assertEqual(ventana.pestanas, [])


@unittest.skipIf(interfaz is None, "tkinter no está disponible")
class TestInterfazLimitesNuevos(unittest.TestCase):
    def ventana(self, cfg, uso_hoy=None):
        return TestInterfazLimites.ventana(self, cfg, uso_hoy=uso_hoy or de_hoy())

    def test_describir_limites(self):
        u = de_hoy({"grupo:Redes": 5 * 60}, aperturas={"grupo:Redes": 3})   # lunes
        redes = Limite(["app:discord.exe", "sitio:instagram.com"], "Redes", 30, 60, 10, None)
        self.assertEqual(interfaz.describir_limite(redes, u),
                         "Redes: discord.exe, instagram.com  ·  30 min y 10 aperturas de lun a vie "
                         "(1 h y 10 aperturas el finde)  ·  hoy 5 min, quedan 25 min, 3 de 10 aperturas")
        una = simple("app:x.exe", aperturas=1)
        self.assertEqual(interfaz.describir_limite(una, u), "x.exe  ·  1 apertura por día  ·  hoy 0 de 1 apertura")
        u.registrar({"app:x.exe"}, LUNES, 0)
        u.al_dia(LUNES + timedelta(minutes=2))
        self.assertEqual(interfaz.describir_limite(una, u), "x.exe  ·  1 apertura por día  ·  se acabó por hoy")
        shorts = simple("parte:youtube_shorts", 0, minutos_finde=20)
        self.assertEqual(interfaz.describir_limite(shorts, u),
                         "YouTube Shorts  ·  0 min de lun a vie (20 min el finde)  ·  bloqueado todo el día")
        self.assertEqual(interfaz.describir_limite(shorts, de_hoy(fecha="2026-11-21")),
                         "YouTube Shorts  ·  20 min el finde (0 min de lun a vie)  ·  hoy 0 min, quedan 20 min")

    def test_formulario(self):
        e = interfaz.limite_elegido
        errores = {
            "Agrega al menos": e([], "", True, "0", "30", False, ""),
            "ponle un nombre": e(["sitio:a.com", "sitio:b.com"], "  ", True, "0", "30", False, ""),
            "40 letras": e(["sitio:a.com", "sitio:b.com"], "x" * 41, True, "0", "30", False, ""),
            "Marca un máximo": e(["sitio:a.com"], "", False, "", "", False, ""),
            interfaz.ERROR_APERTURAS: e(["sitio:a.com"], "", False, "", "", True, "0"),
            interfaz.ERROR_TIEMPO: e(["sitio:a.com"], "", True, "0", "30", False, "", True, "1", "60", ""),
        }
        for texto, (limite, error) in errores.items():
            with self.subTest(texto):
                self.assertIsNone(limite)
                self.assertIn(texto, error)
        self.assertEqual(e(["sitio:b.com", "sitio:a.com"], " Mis  redes ", True, "0", "30", True, "10",
                           True, "1", "0", "10"),
                         (Limite(["sitio:a.com", "sitio:b.com"], "Mis redes", 30, 60, 10, None), None))
        # Con el finde igual a la semana, no se guarda aparte; los valores del finde de lo no marcado no cuentan.
        self.assertEqual(e(["sitio:a.com"], "", True, "0", "30", False, "", True, "0", "30", "malo"),
                         (simple("sitio:a.com", 30), None))
        self.assertEqual(interfaz.objetivo_elegido("app", "Discord"), ("app:discord.exe", None))
        self.assertIsNone(interfaz.objetivo_elegido("sitio", "hola")[0])
        self.assertIsNone(interfaz.objetivo_elegido("app", "explorer.exe")[0])

    def test_no_deja_aflojar_un_compartido_que_hoy_bloqueo_algo(self):
        redes = Limite(["sitio:a.com", "sitio:b.com"], "Redes", 30)
        cfg = Config(limites=[redes])
        v = self.ventana(cfg, de_hoy({"grupo:Redes": 600}, choques=["grupo:Redes"]))
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            self.assertFalse(v._guardar_limite(Limite(["sitio:a.com"], None, 30), redes))   # quitarle un sitio
            self.assertFalse(v._guardar_limite(replace(redes, minutos=45), redes))
        self.assertEqual(aviso.call_count, 2)
        self.assertIn("Redes ya te bloqueó algo", aviso.call_args.args[1])
        self.assertEqual(cfg.limites, [redes])
        # Endurecer sí se puede, incluso durante un bloqueo: agregarle una app y bajar el tiempo.
        cfg.sesion_fin = (datetime.now() + timedelta(minutes=10)).isoformat(timespec="seconds")
        mas = Limite(["app:c.exe", "sitio:a.com", "sitio:b.com"], "Redes", 20)
        self.assertTrue(v._guardar_limite(mas, redes))
        self.assertEqual(cfg.limites, [mas])

    def test_renombrar_un_grupo_conserva_su_uso(self):
        redes = Limite(["sitio:a.com", "sitio:b.com"], "Redes", 30)
        cfg = Config(limites=[redes])
        hoy = de_hoy({"grupo:Redes": 30 * 60}, agotados=["grupo:Redes"])
        v = self.ventana(cfg, hoy)
        social = replace(redes, grupo="Social")
        with mock.patch.object(interfaz.messagebox, "askyesno") as pregunta:
            self.assertTrue(v._guardar_limite(social, redes))
        pregunta.assert_not_called()                     # ya estaba agotado: no cambia nada
        self.assertEqual(cfg.limites, [social])
        self.assertEqual((hoy.segundos("grupo:Social"), hoy.hoy.agotados), (30 * 60, ["grupo:Social"]))
        v.motor.guardar_uso.assert_called_once()

    def test_un_simple_que_pasa_a_compartido_sigue_con_su_uso(self):
        l = simple("sitio:a.com", 30)
        cfg = Config(limites=[l])
        hoy = de_hoy({"sitio:a.com": 29 * 60})
        v = self.ventana(cfg, hoy)
        redes = Limite(["sitio:a.com", "sitio:b.com"], "Redes", 30)
        self.assertTrue(v._guardar_limite(redes, l))
        self.assertEqual(cfg.limites, [redes])
        self.assertEqual(hoy.segundos("grupo:Redes"), 29 * 60)   # no regala tiempo

    def test_no_deja_dos_limites_con_la_misma_clave(self):
        redes = Limite(["sitio:a.com", "sitio:b.com"], "Redes", 30)
        juegos = Limite(["sitio:c.com", "sitio:d.com"], "Juegos", 30)
        cfg = Config(limites=[redes, juegos])
        v = self.ventana(cfg)
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            self.assertFalse(v._guardar_limite(replace(juegos, grupo="redes"), juegos))
        self.assertIn("el grupo Redes", aviso.call_args.args[1])
        self.assertEqual(cfg.limites, [redes, juegos])

    def test_cero_minutos_se_confirma_y_se_puede_quitar_si_no_bloqueo_nada(self):
        cfg = Config()
        v = self.ventana(cfg)
        shorts = simple("parte:youtube_shorts", 0)
        with mock.patch.object(interfaz.messagebox, "askyesno", return_value=True) as pregunta:
            self.assertTrue(v._guardar_limite(shorts, None))
        self.assertIn("0 minutos", pregunta.call_args.args[1])
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._quitar_limites(v)
        aviso.assert_not_called()
        self.assertEqual(cfg.limites, [])
        cfg.limites = [shorts]
        v = self.ventana(cfg, de_hoy(choques=["parte:youtube_shorts"]))
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._quitar_limites(v)
        aviso.assert_called_once()
        self.assertEqual(cfg.limites, [shorts])

    def test_avisos_de_agotado(self):
        u = de_hoy({"grupo:Redes": 1800}, aperturas={"app:x.exe": 3})
        redes = Limite(["sitio:a.com", "sitio:b.com"], "Redes", 30)
        self.assertEqual(interfaz.aviso_agotado(redes, u),
                         ("Se acabó el tiempo de Redes", "Usaste los 30 min de hoy. Vuelve a estar disponible mañana."))
        self.assertEqual(interfaz.aviso_agotado(simple("app:x.exe", aperturas=3), u),
                         ("Se acabaron las aperturas de x.exe",
                          "Usaste las 3 aperturas de hoy. Vuelve a estar disponible mañana."))
        self.assertEqual(interfaz.aviso_agotado(simple("parte:youtube_shorts", 0), u)[0],
                         "YouTube Shorts está bloqueado todo el día")
        self.assertEqual(interfaz.limite_que_bloquea([redes], "sitio:b.com"), redes)
        self.assertIsNone(interfaz.limite_que_bloquea([redes], "sitio:c.com"))

    def test_historial(self):
        cfg = Config(perfiles=listas(sitios=["youtube.com"]), limites=[Limite(["app:discord.exe", "sitio:instagram.com"], "Redes", 30)])
        u = Uso("2026-11-16", desde="2026-11-15", dias={
            "2026-11-15": Dia({"sitio:youtube.com": 1200}),
            "2026-11-16": Dia({"sitio:instagram.com": 600, "grupo:Redes": 600, "sitio:youtube.com": 30},
                              {"sitio:instagram.com": 2, "grupo:Redes": 2})})
        self.assertEqual(interfaz.filas_historial(cfg, u, LUNES.date()), [
            ("instagram.com", "10 min", "5 min", "2"),
            ("Redes (grupo)", "10 min", "5 min", "2"),
            ("youtube.com", "< 1 min", "10 min", "0"),
            ("discord.exe", "0 min", "0 min", "0"),
        ])
        self.assertEqual(interfaz.texto_racha(cfg, u, LUNES.date()),
                         ("Racha: 2 días sin agotar ningún límite", "Mejor racha: 2 días."))
        self.assertEqual(interfaz.texto_racha(Config(limites=[simple("sitio:a.com", 0)]), u, LUNES.date())[0],
                         "Todavía no tienes racha")
        self.assertEqual(interfaz.etiqueta_dia(LUNES.date(), LUNES.date()), "Hoy")
        self.assertEqual(interfaz.etiqueta_dia(date(2026, 11, 15), LUNES.date()), "Dom 15")
        casos = {0: "0 min", 30: "< 1 min", 59.9: "< 1 min", 60: "1 min", 5400: "1 h 30 min"}
        for segundos, texto in casos.items():
            self.assertEqual(interfaz.tiempo_corto(segundos), texto)


class TestCuentaCompartidos(unittest.TestCase):
    def test_grupos_y_aperturas(self):
        u = de_hoy({"grupo:Redes": 600}, aperturas={"app:x.exe": 3, "app:y.exe": 1})
        redes = Limite(["sitio:a.com", "sitio:b.com"], "Redes", 30)
        x, y = simple("app:x.exe", aperturas=10), simple("app:y.exe", aperturas=1)
        lineas = cuenta.lineas_cuenta([x, redes, y], u)
        self.assertEqual(lineas, [("Redes", 1200), ("y", cuenta.Aperturas(1, 1)), ("x", cuenta.Aperturas(3, 10))])
        self.assertEqual(cuenta.texto_cuenta(lineas), "Redes   20:00\ny   1/1 apertura\nx   3/10 aperturas")
        self.assertTrue(cuenta.en_aviso(lineas))                     # y está en su última apertura
        self.assertFalse(cuenta.en_aviso([lineas[0], lineas[2]]))
        self.assertEqual(cuenta.con_cifra("3/10 aperturas", "8"), "8/88 aperturas")


class TestDirecciones(unittest.TestCase):
    """Lo que muestra la barra de direcciones y con qué objetivos coincide (fase 2)."""

    def test_separar_url_como_la_muestran_las_barras(self):
        casos = {
            "https://www.YouTube.com/shorts/abc?x=1#t": ("youtube.com", "/shorts/abc"),
            "youtube.com/shorts/abc": ("youtube.com", "/shorts/abc"),        # Chrome: sin https:// ni www.
            "m.youtube.com/shorts/abc": ("m.youtube.com", "/shorts/abc"),
            "www.instagram.com/reel/C1x/": ("instagram.com", "/reel/c1x/"),
            "instagram.com": ("instagram.com", "/"),
            "  http://Reddit.com:443/r/Popular/  ": ("reddit.com", "/r/popular/"),
            "iana.org/help/example-domains": ("iana.org", "/help/example-domains"),
            "es.wikipedia.org/wiki/Espa%C3%B1a": ("es.wikipedia.org", "/wiki/españa"),
            "es.wikipedia.org/wiki/España": ("es.wikipedia.org", "/wiki/españa"),
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(direccion.separar_url(texto), esperado)
        self.assertTrue(direccion.separar_url("ñandú.com/x")[0].startswith("xn--"))
        for malo in [None, "", "   ", "chrome://settings", "edge://newtab", "about:blank", "file:///C:/x.html",
                     "view-source:https://youtube.com", "buscar gatitos", "gatitos", "javascript:alert(1)",
                     "192.168.0.1/admin", "localhost:3000/x", "mailto:ana@correo.com"]:
            with self.subTest(malo=malo):
                self.assertIsNone(direccion.separar_url(malo))

    def test_normalizar_lo_que_escribes(self):
        casos = {
            "youtube.com": "youtube.com",
            "https://www.YouTube.com/": "youtube.com",
            "reddit.com/r/popular/": "reddit.com/r/popular",
            "https://www.Reddit.com/R/Popular?x=1#arriba": "reddit.com/r/popular",
            "https://www.youtube.com/watch?v=abc": "youtube.com/watch",   # una URL con ruta es solo esa parte
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(direccion.normalizar_sitio(texto), esperado)
        for malo in ["", "hola", "ftp://x.com/a", "no valido.com", "chrome://settings"]:
            with self.subTest(malo=malo):
                self.assertIsNone(direccion.normalizar_sitio(malo))
        # Lo guardado se limpia igual (sin "?", "#" ni "/" al final).
        self.assertEqual(config.normalizar_objetivo("sitio:Reddit.com/r/popular/?x=1#y"), "sitio:reddit.com/r/popular")
        self.assertEqual(config.limpiar_sitio("www.x.com/"), "x.com")
        self.assertIsNone(config.limpiar_sitio(3))

    def test_limites_de_las_rutas(self):
        self.assertTrue(direccion.coincide_ruta("/reel/abc", "reel"))
        self.assertTrue(direccion.coincide_ruta("/reel", "/reel/"))
        self.assertTrue(direccion.coincide_ruta("/reels?x=1", "/reels"))
        self.assertFalse(direccion.coincide_ruta("/reels", "/reel"))
        self.assertFalse(direccion.coincide_ruta("/reelsomething", "/reels"))
        self.assertTrue(direccion.coincide_ruta("/lo-que-sea", ""))
        self.assertTrue(direccion.coincide_dominio("m.youtube.com", "youtube.com"))
        self.assertFalse(direccion.coincide_dominio("notyoutube.com", "youtube.com"))

    def test_partes_y_direcciones_con_ruta(self):
        self.assertEqual(set(direccion.REGLAS_PARTES), set(config.PARTES))
        si = {
            "parte:youtube_shorts": ["youtube.com/shorts/abc", "m.youtube.com/shorts/abc",
                                     "https://www.youtube.com/shorts", "youtube.com/shorts?feature=x"],
            "parte:instagram_reels": ["instagram.com/reel/abc/", "instagram.com/reels/", "www.instagram.com/reels",
                                      "instagram.com/reel"],
            "parte:facebook_reels": ["facebook.com/reel/123", "m.facebook.com/reels/", "web.facebook.com/reel/1"],
            "sitio:reddit.com/r/popular": ["reddit.com/r/popular", "old.reddit.com/r/popular/top",
                                           "https://www.reddit.com/r/Popular?x=1"],
            "sitio:youtube.com": ["youtube.com/shorts/abc", "m.youtube.com/watch?v=1", "music.youtube.com"],
        }
        no = {
            "parte:youtube_shorts": ["youtube.com/watch?v=1", "youtube.com/shortsy", "notyoutube.com/shorts/x",
                                     "youtube.com.ejemplo.net/shorts/x", "youtube.com/@canal/shorts"],
            "parte:instagram_reels": ["instagram.com/reelsomething", "instagram.com/explore", "instagram.com/ana/reels"],
            "parte:facebook_reels": ["facebook.com/watch", "facebook.com/reelsx"],
            "sitio:reddit.com/r/popular": ["reddit.com/r/popularity", "reddit.com/r/pop", "reddit.com/"],
            "parte:tiktok": ["tiktok.com/x"],
            "app:chrome.exe": ["youtube.com"],
        }
        for valor, casos in ((True, si), (False, no)):
            for clave, urls in casos.items():
                for url in urls:
                    with self.subTest(clave=clave, url=url):
                        self.assertEqual(direccion.objetivo_coincide(clave, *direccion.separar_url(url)), valor)

    def test_a_la_vista_por_la_direccion_o_por_el_titulo(self):
        medidos = {"sitio:youtube.com", "parte:youtube_shorts", "sitio:reddit.com/r/popular", "app:discord.exe",
                   "sitio:instagram.com"}
        vista = uso.objetivos_a_la_vista
        self.assertEqual(vista(medidos, "chrome.exe", "Gatitos - YouTube", "youtube.com/shorts/abc"),
                         {"sitio:youtube.com", "parte:youtube_shorts"})
        # La dirección manda sobre el título.
        self.assertEqual(vista(medidos, "chrome.exe", "Inicio • Instagram", "youtube.com/watch?v=1"),
                         {"sitio:youtube.com"})
        self.assertEqual(vista(medidos, "chrome.exe", "instagram - Buscar con Google",
                               "google.com/search?q=instagram"), set())
        # Sin dirección (o si no es una página web) se usa el título, y las partes no se ven.
        self.assertEqual(vista(medidos, "chrome.exe", "Inicio • Instagram"), {"sitio:instagram.com"})
        self.assertEqual(vista(medidos, "chrome.exe", "Shorts - YouTube", "chrome://newtab"), {"sitio:youtube.com"})
        self.assertEqual(vista(medidos, "msedge.exe", "r/popular - Reddit", "www.reddit.com/r/popular/"),
                         {"sitio:reddit.com/r/popular"})
        # Fuera de los navegadores la dirección no cuenta.
        self.assertEqual(vista(medidos, "discord.exe", "Discord", "youtube.com/shorts/x"), {"app:discord.exe"})
        limites = [simple("parte:youtube_shorts", 0), simple("sitio:youtube.com", 30)]
        self.assertEqual(uso.limites_en_uso(limites, "chrome.exe", "YouTube", "youtube.com/feed"), [limites[1]])


class TestConfigPartes(unittest.TestCase):
    def test_lee_y_guarda_las_partes_y_las_rutas(self):
        cfg = Config.desde_dict({"sitios": ["Reddit.com/r/Popular/", "www.x.com", "malo", 3],
                                 "partes": ["youtube_shorts", "YouTube_Shorts", "tiktok", 3]})
        principal = cfg.perfiles[0]
        self.assertEqual((principal.sitios, principal.partes), (["reddit.com/r/popular", "x.com"], ["youtube_shorts"]))
        self.assertEqual(Config.desde_dict({"partes": "youtube_shorts"}).perfiles[0].partes, [])
        self.assertEqual(Config.desde_dict({}).perfiles, [Perfil("Principal")])   # config de antes, sin partes
        self.assertEqual(cfg.objetivos_de_listas(), {"sitio:reddit.com/r/popular", "sitio:x.com",
                                                     "parte:youtube_shorts"})
        self.assertEqual(cfg.dominios_de_listas(), ["x.com"])              # al hosts, solo sin ruta
        self.assertIn("parte:youtube_shorts", cfg.objetivos_medidos())
        with tempfile.TemporaryDirectory() as d:
            alm = Almacen(os.path.join(d, "config.json"))
            alm.cfg = cfg
            alm.guardar()
            with open(alm.ruta, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["perfiles"][0]["partes"], ["youtube_shorts"])
            self.assertEqual(Almacen(alm.ruta).cfg, cfg)


class TestTotalDelDia(unittest.TestCase):
    def test_cuenta_cada_paso_una_vez(self):
        u = Uso()
        t = LUNES.replace(hour=10)
        u.al_dia(t)
        u.registrar({"sitio:youtube.com", "parte:youtube_shorts", "grupo:G"}, t, 2.0)
        u.registrar(set(), t + timedelta(seconds=1), 1.0)      # nada a la vista: no suma
        u.registrar({"sitio:youtube.com"}, t + timedelta(seconds=2), 0)
        self.assertEqual(u.hoy.total, 2.0)
        self.assertEqual(u.totales(LUNES.date(), 1), [(LUNES.date(), 2.0, False)])
        self.assertEqual(u.hoy.a_dict()["total"], 2.0)

    def test_dias_viejos_sin_total(self):
        viejo = Dia.desde_dict({"s": {"sitio:a.com": 300, "parte:youtube_shorts": 200, "grupo:G": 300}})
        self.assertIsNone(viejo.total)
        self.assertEqual(viejo.tiempo_total(), 500)                   # la suma de antes, sin los grupos
        self.assertNotIn("total", viejo.a_dict())
        self.assertIsNone(Dia.desde_dict({"total": "mucho"}).total)
        self.assertEqual(Dia.desde_dict({"total": 12.5}).tiempo_total(), 12.5)
        u = Uso(desde="2026-11-15", dias={"2026-11-15": viejo, "2026-11-16": Dia({"sitio:a.com": 90}, total=60)})
        self.assertEqual([t for _, t, _ in u.totales(LUNES.date(), 2)], [500, 60])
        # El día en que se actualiza el programa, el total sigue desde la suma que ya había.
        u.fecha = "2026-11-15"
        u.registrar({"sitio:a.com"}, datetime(2026, 11, 15, 10), 5)
        self.assertEqual(viejo.total, 505)


class TestMotorDirecciones(unittest.TestCase):
    """El motor con la dirección de la pestaña: partes, rutas y sitios. No lee navegadores de verdad."""
    setUp = TestMotorLimitesNuevos.setUp
    terminar = TestMotorLimitesNuevos.terminar
    motor = TestMotorLimitesNuevos.motor

    def test_parte_con_limite_de_0_minutos_cierra_la_pestana(self):
        shorts = simple("parte:youtube_shorts", 0)
        ventana = VentanaFalsa(titulo="Gatitos - YouTube - Google Chrome", url="youtube.com/shorts/abc")
        m = self.motor([shorts], ventana)
        t = LUNES.replace(hour=10)
        m.paso(t)
        self.assertEqual(m.agotados, [shorts])
        self.assertEqual(ventana.pestanas, [7])
        self.assertEqual(m.pestanas_cerradas, ["parte:youtube_shorts"])
        self.assertEqual(m.uso.datos.hoy.choques, ["parte:youtube_shorts"])   # un límite lo bloqueó
        self.assertEqual(m.uso.datos.hoy.agotados, [])                         # 0 min no corta la racha
        self.assertNotIn("youtube", leer(self.ruta_hosts))                     # el sitio entero sigue libre
        self.assertEqual(m.uso.datos.segundos("parte:youtube_shorts"), 0)
        ventana.ver("Gatitos - YouTube - Google Chrome", "youtube.com/watch?v=1")
        m.paso(t + timedelta(seconds=3))
        self.assertEqual((ventana.pestanas, m.pestanas_cerradas), ([7], []))  # un video normal no se cierra
        self.assertEqual(ventana.lecturas[-1], (7, "chrome.exe"))

    def test_una_parte_cuenta_para_su_sitio_y_el_total_una_vez(self):
        sitio, shorts = simple("sitio:youtube.com", 60), simple("parte:youtube_shorts", 20)
        ventana = VentanaFalsa(titulo="Shorts - YouTube", url="m.youtube.com/shorts/x")
        m = self.motor([sitio, shorts], ventana)
        t = LUNES.replace(hour=10)
        for s in range(11):
            m.paso(t + timedelta(seconds=s))
        self.assertCountEqual(m.en_pantalla, [sitio, shorts])
        ventana.ver("Gatitos - YouTube", "youtube.com/watch?v=1")
        for s in range(11, 16):
            m.paso(t + timedelta(seconds=s))
        datos = m.uso.datos
        self.assertEqual((datos.segundos("sitio:youtube.com"), datos.segundos("parte:youtube_shorts")), (15, 10))
        self.assertEqual(datos.hoy.total, 15)
        self.assertEqual(m.en_pantalla, [sitio])

    def test_rutas_y_partes_de_las_listas_durante_un_bloqueo(self):
        ventana = VentanaFalsa(titulo="r/popular - Reddit", url="www.reddit.com/r/popular/")
        t = LUNES.replace(hour=10)
        m = self.motor([], ventana, perfiles=listas(sitios=["reddit.com/r/popular", "x.com"], partes=["instagram_reels"]),
                       sesion_fin=(t + timedelta(hours=1)).isoformat(timespec="seconds"))
        m.paso(t)
        self.assertEqual(m.pestanas_cerradas, ["sitio:reddit.com/r/popular"])
        self.assertEqual(m.uso.datos.hoy.choques, [])                # no es un límite
        hosts_txt = leer(self.ruta_hosts)
        self.assertIn("0.0.0.0 x.com", hosts_txt)
        self.assertNotIn("reddit", hosts_txt)                        # al hosts van solo los dominios
        self.assertNotIn("instagram", hosts_txt)
        ventana.ver("r/python - Reddit", "reddit.com/r/python")       # otra parte del mismo sitio: libre
        m.paso(t + timedelta(seconds=3))
        self.assertEqual(m.pestanas_cerradas, [])
        ventana.ver("Reels • Instagram", "instagram.com/reels/abc/")
        m.paso(t + timedelta(seconds=6))
        self.assertEqual(m.pestanas_cerradas, ["parte:instagram_reels"])
        # Los sitios enteros de la lista los frena el archivo hosts: su pestaña no se cierra.
        ventana.ver("Inicio / X", "x.com/home")
        m.paso(t + timedelta(seconds=9))
        self.assertEqual(m.pestanas_cerradas, [])
        # Sin bloqueo, lo de las listas no se cierra pero se mide.
        m.almacen.cfg.sesion_fin = None
        ventana.ver("Reels • Instagram", "instagram.com/reels/abc/")
        for s in range(12, 15):
            m.paso(t + timedelta(seconds=s))
        self.assertEqual(m.pestanas_cerradas, [])
        self.assertEqual(m.uso.datos.segundos("parte:instagram_reels"), 5)   # 3 s desde el paso anterior + 2

    def test_un_sitio_agotado_se_cierra_tambien_desde_una_parte(self):
        sitio = simple("sitio:youtube.com", 0)
        ventana = VentanaFalsa(titulo="Shorts", url="youtube.com/shorts/x")   # el título no dice YouTube
        m = self.motor([sitio], ventana)
        m.paso(LUNES.replace(hour=10))
        self.assertEqual(m.pestanas_cerradas, ["sitio:youtube.com"])
        self.assertIn("0.0.0.0 youtube.com", leer(self.ruta_hosts))

    def test_solo_lee_la_direccion_si_hace_falta_y_sobrevive_a_un_lector_roto(self):
        ventana = VentanaFalsa(programa="discord.exe", titulo="Discord", url="youtube.com")
        m = self.motor([simple("app:discord.exe", 30), simple("sitio:youtube.com", 30)], ventana)
        m.paso(LUNES.replace(hour=10))
        self.assertEqual(ventana.lecturas, [])                       # no es un navegador
        ventana = VentanaFalsa(url="youtube.com")
        m = self.motor([simple("app:discord.exe", 30)], ventana)
        m.paso(LUNES.replace(hour=10))
        self.assertEqual(ventana.lecturas, [])                       # no se mide ningún sitio
        ventana = VentanaFalsa(titulo="Gatitos - YouTube - Google Chrome")
        m = self.motor([simple("sitio:youtube.com", 30)], ventana)
        m._leer_direccion = mock.Mock(side_effect=RuntimeError("roto"))
        m.paso(LUNES.replace(hour=10))
        self.assertEqual(m.a_la_vista, {"sitio:youtube.com"})        # sigue con el título
        self.assertIsNone(m.ventana.direccion)


class LectorFalso(direccion.LectorDirecciones):
    """El lector sin COM: `barras` dice qué elemento se encuentra en cada ventana y `valores`, qué
    muestra (o un OSError si ese elemento ya no existe)."""

    def __init__(self):
        super().__init__()
        self.barras, self.valores = {}, {}
        self.busquedas, self.soltadas = [], []

    def _iniciar(self):
        return True

    @staticmethod
    def _colgada(hwnd):
        return False

    def _buscar(self, hwnd, programa):
        self.busquedas.append(hwnd)
        return self.barras.get(hwnd)

    def _valor(self, barra):
        valor = self.valores[barra]
        if isinstance(valor, Exception):
            raise valor
        return valor

    def _soltar(self, barra):
        if barra is not None:
            self.soltadas.append(barra)


class TestLectorDirecciones(unittest.TestCase):
    def setUp(self):
        parche = mock.patch.object(direccion, "registrar_error")   # nunca escribe en el error.log real
        self.registrar = parche.start()
        self.addCleanup(parche.stop)

    def test_busca_la_barra_una_vez_por_ventana(self):
        l = LectorFalso()
        l.barras, l.valores = {10: 100, 20: 200}, {100: "youtube.com/shorts/a", 200: "x.com"}
        for _ in range(5):
            self.assertEqual(l.leer(10, "chrome.exe"), "youtube.com/shorts/a")
        self.assertEqual(l.leer(20, "chrome.exe"), "x.com")
        self.assertEqual(l.leer(10, "chrome.exe"), "youtube.com/shorts/a")
        self.assertEqual(l.busquedas, [10, 20])                       # volver a una ventana no la busca de nuevo

    def test_si_la_barra_deja_de_responder_la_busca_otra_vez(self):
        l = LectorFalso()
        l.barras, l.valores = {10: 100}, {100: "a.com", 101: "b.com"}
        self.assertEqual(l.leer(10, "chrome.exe"), "a.com")
        l.valores[100] = OSError("UIA_E_ELEMENTNOTAVAILABLE")
        l.barras[10] = 101
        self.assertEqual(l.leer(10, "chrome.exe"), "b.com")
        self.assertEqual((l.busquedas, l.soltadas), ([10, 10], [100]))

    def test_sin_barra_reintenta_mas_tarde(self):
        l = LectorFalso()
        reloj = [1000.0]
        with mock.patch.object(direccion.time, "monotonic", lambda: reloj[0]):
            self.assertIsNone(l.leer(10, "chrome.exe"))
            reloj[0] += 5
            self.assertIsNone(l.leer(10, "chrome.exe"))
            self.assertEqual(l.busquedas, [10])                       # no busca en cada paso
            l.barras, l.valores = {10: 100}, {100: "a.com"}
            reloj[0] += direccion.REINTENTO_S
            self.assertEqual(l.leer(10, "chrome.exe"), "a.com")
        self.assertEqual(l.busquedas, [10, 10])
        self.registrar.assert_not_called()                           # no encontrarla no es un error

    def test_recuerda_pocas_ventanas(self):
        l = LectorFalso()
        n = direccion.MAX_VENTANAS + 2
        l.barras = {h: 100 + h for h in range(1, n + 1)}
        l.valores = {100 + h: f"sitio{h}.com" for h in range(1, n + 1)}
        for h in range(1, n + 1):
            l.leer(h, "chrome.exe")
        self.assertEqual(len(l._barras), direccion.MAX_VENTANAS)
        self.assertEqual(l.soltadas, [101, 102])                      # las más viejas se sueltan

    def test_nunca_lanza_y_registra_una_sola_vez(self):
        l = LectorFalso()
        l._buscar = mock.Mock(side_effect=RuntimeError("COM roto"))
        for hwnd in (10, 20, 30):
            self.assertIsNone(l.leer(hwnd, "chrome.exe"))
        self.registrar.assert_called_once()
        self.assertIsNone(l.leer(0, "chrome.exe"))                    # sin ventana, ni lo intenta
        sin_com = direccion.LectorDirecciones()
        sin_com._sin_uia = True                                       # UI Automation no disponible
        self.assertIsNone(sin_com.leer(10, "chrome.exe"))

    def test_valores_de_variant(self):
        v = direccion._VARIANT()
        v.vt = direccion._VT_I4
        ctypes_int = direccion.ctypes.c_int32.from_buffer(v, direccion._VARIANT.p1.offset)
        ctypes_int.value = 50004
        self.assertEqual(direccion._de_variant(v), 50004)
        v.vt = direccion._VT_BOOL
        ctypes_int.value = -1
        self.assertIs(direccion._de_variant(v), True)
        v.vt = direccion._VT_EMPTY
        self.assertIsNone(direccion._de_variant(v))


@unittest.skipIf(interfaz is None, "tkinter no está disponible")
class TestInterfazPartes(unittest.TestCase):
    def test_objetivos_del_formulario(self):
        e = interfaz.objetivo_elegido
        self.assertEqual(e("parte", "YouTube Shorts"), ("parte:youtube_shorts", None))
        self.assertEqual(e("parte", " instagram_reels "), ("parte:instagram_reels", None))
        self.assertIn("Elige una parte", e("parte", "TikTok")[1])
        self.assertEqual(e("sitio", "https://www.Reddit.com/r/Popular/"), ("sitio:reddit.com/r/popular", None))
        self.assertIn("reddit.com/r/popular", e("sitio", "hola")[1])
        limite, error = interfaz.limite_elegido(["parte:youtube_shorts", "sitio:reddit.com/r/popular"], "Scroll",
                                                True, "0", "0", False, "")
        self.assertEqual(limite, Limite(["parte:youtube_shorts", "sitio:reddit.com/r/popular"], "Scroll", 0))
        self.assertEqual(interfaz.nombre_con_objetivos(limite), "Scroll: YouTube Shorts, reddit.com/r/popular")

    def test_aviso_al_cerrar_la_pestana(self):
        u = de_hoy()
        ahora = LUNES.replace(hour=10)
        shorts = simple("parte:youtube_shorts", 0)
        libre, sesion = Estado(False, None, ""), Estado(True, ahora + timedelta(hours=1), "sesión")
        self.assertEqual(interfaz.aviso_pestana("parte:youtube_shorts", [shorts], libre, set(), u, ahora)[0],
                         "YouTube Shorts está bloqueado todo el día")
        self.assertEqual(interfaz.aviso_pestana("parte:youtube_shorts", [shorts], sesion,
                                                {"parte:youtube_shorts"}, u, ahora),
                         ("YouTube Shorts está bloqueado", "El bloqueo sigue hasta hoy a las 11:00."))
        self.assertEqual(interfaz.aviso_pestana("sitio:reddit.com/r/popular", [], sesion,
                                                {"sitio:reddit.com/r/popular"}, u, ahora)[0],
                         "reddit.com/r/popular está bloqueado")

    def test_texto_de_las_listas(self):
        self.assertEqual(interfaz.texto_listas(Perfil("P", sitios=["a.com"])), "1 sitio y 0 aplicaciones")
        self.assertEqual(interfaz.texto_listas(Perfil("P", sitios=["a.com", "b.com"], apps=["x.exe"],
                                                      partes=["youtube_shorts"])),
                         "2 sitios, 1 aplicación y 1 parte de un sitio")

    def test_casillas_de_partes(self):
        class Casilla:
            def __init__(self, valor):
                self.valor = valor

            def get(self):
                return self.valor

            def set(self, valor):
                self.valor = valor

        cfg = Config()
        v = types.SimpleNamespace(almacen=types.SimpleNamespace(cfg=cfg), _pie=mock.Mock(),
                                  _guardar_y_aplicar=mock.Mock(), var_partes={"youtube_shorts": Casilla(True)},
                                  var_perfil=Valor("Principal"))
        for nombre in ("_perfil_elegido", "_perfil_bloqueado"):
            setattr(v, nombre, types.MethodType(getattr(interfaz.App, nombre), v))
        interfaz.App._cambiar_parte(v, "youtube_shorts")              # marcar: se agrega siempre
        self.assertEqual(cfg.perfiles[0].partes, ["youtube_shorts"])
        cfg.sesion_fin = (datetime.now() + timedelta(minutes=10)).isoformat(timespec="seconds")
        v.var_partes["youtube_shorts"].set(False)
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._cambiar_parte(v, "youtube_shorts")          # durante un bloqueo no se quita
        aviso.assert_called_once()
        self.assertEqual(cfg.perfiles[0].partes, ["youtube_shorts"])
        self.assertTrue(v.var_partes["youtube_shorts"].get())
        cfg.sesion_fin = None
        v.var_partes["youtube_shorts"].set(False)
        interfaz.App._cambiar_parte(v, "youtube_shorts")
        self.assertEqual(cfg.perfiles[0].partes, [])


# ===================================================================== fase 3
class Var(Valor):
    """Imita un tk.StringVar / BooleanVar que también se puede cambiar."""

    def set(self, valor):
        self.valor = valor


def minutos(t, m, s=0):
    return t + timedelta(minutes=m, seconds=s)


class TestPerfiles(unittest.TestCase):
    VIEJO = {"sitios": ["YouTube.com", "reddit.com/r/popular"], "apps": ["Discord.exe"], "partes": ["youtube_shorts"],
             "horarios": [{"dias": [0, 1], "inicio": "09:00", "fin": "17:00"}],
             "sesion_fin": "2026-11-16T12:00:00", "autoinicio": True}

    def test_migra_el_config_viejo(self):
        cfg = Config.desde_dict(self.VIEJO)
        principal = Perfil("Principal", ["reddit.com/r/popular", "youtube.com"], ["discord.exe"], ["youtube_shorts"])
        self.assertEqual(cfg.perfiles, [principal])
        self.assertEqual(cfg.horarios, [Horario([0, 1], "09:00", "17:00", "Principal")])
        self.assertIsNone(cfg.sesion_perfil)
        # La sesión de antes sigue bloqueando lo mismo: sin perfil, el primero.
        self.assertEqual(cfg.estado(LUNES.replace(hour=11)).perfiles, {"Principal": ["sesión", "horario"]})
        d = cfg.a_dict()
        self.assertEqual(set(d), {"perfiles", "horarios", "sesion_fin", "sesion_perfil", "autoinicio", "limites",
                                  "cuenta", "pomodoro", "pausa"})   # las listas ya no se escriben arriba
        self.assertEqual(d["perfiles"], [{"nombre": "Principal", "sitios": ["reddit.com/r/popular", "youtube.com"],
                                          "apps": ["discord.exe"], "partes": ["youtube_shorts"]}])
        self.assertEqual(d["horarios"], [{"dias": [0, 1], "inicio": "09:00", "fin": "17:00", "perfil": "Principal"}])
        self.assertEqual(d["pomodoro"], {"inicio": None, "enfoque": 25, "descanso": 5, "descanso_largo": 15,
                                         "ciclos": 4, "perfil": "Principal"})
        self.assertEqual(d["pausa"], {"activa": True, "por_dia": 3, "minutos": 5})
        self.assertEqual((d["sesion_fin"], d["sesion_perfil"]), ("2026-11-16T12:00:00", None))
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "config.json")
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump(self.VIEJO, f)
            alm = Almacen(ruta)
            alm.guardar()
            with open(ruta, encoding="utf-8") as f:
                escrito = json.load(f)
            self.assertNotIn("sitios", escrito)
            self.assertEqual(Almacen(ruta).cfg, cfg)

    def test_ida_y_vuelta(self):
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"]),
                               Perfil("Trabajo", apps=["discord.exe"], partes=["instagram_reels"])],
                     horarios=[Horario([0], "09:00", "17:00", "Trabajo"), Horario([5], "10:00", "11:00", "Principal")],
                     sesion_fin="2026-11-16T12:00:00", sesion_perfil="Trabajo",
                     pomodoro=Pomodoro("2026-11-16T10:00:00", 50, 10, 20, 6, "Trabajo"),
                     pausa=AjustesPausa(False, 2, 10), limites=[simple("app:steam.exe", 30)])
        with tempfile.TemporaryDirectory() as carpeta:
            alm = Almacen(os.path.join(carpeta, "config.json"))
            alm.cfg = cfg
            alm.guardar()
            self.assertEqual(Almacen(alm.ruta).cfg, cfg)
            with open(alm.ruta, encoding="utf-8") as f:
                d = json.load(f)
        self.assertEqual(d["perfiles"][1], {"nombre": "Trabajo", "sitios": [], "apps": ["discord.exe"],
                                            "partes": ["instagram_reels"]})
        self.assertEqual(d["pomodoro"], {"inicio": "2026-11-16T10:00:00", "enfoque": 50, "descanso": 10,
                                         "descanso_largo": 20, "ciclos": 6, "perfil": "Trabajo"})
        self.assertEqual(d["sesion_perfil"], "Trabajo")
        self.assertEqual(d["pausa"], {"activa": False, "por_dia": 2, "minutos": 10})
        self.assertEqual(Config.desde_dict(cfg.a_dict()).a_dict(), cfg.a_dict())

    def test_lee_perfiles_con_errores(self):
        d = {"perfiles": [{"nombre": " Trabajo ", "sitios": ["a.com"]}, {"nombre": "TRABAJO", "apps": ["X.exe"]},
                          {"nombre": "", "sitios": ["b.com", "malo"]}, {"nombre": "x" * 31}, "roto"],
             "sitios": ["ignorado.com"],   # con perfiles, lo de arriba no se lee
             "horarios": [{"dias": [0], "inicio": "09:00", "fin": "10:00", "perfil": "trabajo"},
                          {"dias": [1], "inicio": "09:00", "fin": "10:00", "perfil": "No existe"},
                          {"dias": [2], "inicio": "09:00", "fin": "10:00"}, "roto"],
             "sesion_perfil": "perfil 3",
             "pomodoro": {"perfil": "nadie", "enfoque": 4, "ciclos": 13, "descanso": 2, "inicio": "ayer"},
             "pausa": {"activa": "sí", "por_dia": 11, "minutos": 15}}
        cfg = Config.desde_dict(d)
        self.assertEqual(cfg.perfiles, [Perfil("Trabajo", ["a.com"], ["x.exe"]), Perfil("Perfil 3", ["b.com"]),
                                        Perfil("Perfil 4")])
        self.assertEqual([h.perfil for h in cfg.horarios], ["Trabajo", "Trabajo", "Trabajo"])
        self.assertEqual(cfg.sesion_perfil, "Perfil 3")
        self.assertEqual(cfg.pomodoro, Pomodoro(None, 25, 2, 15, 4, "Trabajo"))
        self.assertEqual(cfg.pausa, AjustesPausa(True, 3, 15))
        self.assertEqual(Config.desde_dict({"perfiles": [], "apps": ["a.exe"]}).perfiles,
                         [Perfil("Principal", apps=["a.exe"])])
        self.assertEqual(Config(perfiles=[]).perfiles, [Perfil("Principal")])   # siempre hay al menos uno
        self.assertEqual(Config.desde_dict({"pausa": "roto", "pomodoro": 3}).pausa, AjustesPausa())

    def test_union_de_los_perfiles_activos(self):
        t = LUNES.replace(hour=10)
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"]), Perfil("Trabajo", ["c.com/x"], ["discord.exe"]),
                               Perfil("Noche", partes=["youtube_shorts"]), Perfil("Otro", ["z.com"])],
                     horarios=[Horario([0], "09:00", "12:00", "Trabajo"), Horario([0], "20:00", "23:00", "Noche")],
                     sesion_fin=minutos(t, 30).isoformat(), sesion_perfil="principal",
                     pomodoro=Pomodoro(t.isoformat(), perfil="Noche"))
        e = cfg.estado(minutos(t, 1))
        self.assertEqual(e.perfiles, {"Principal": ["sesión"], "Trabajo": ["horario"], "Noche": ["Pomodoro"]})
        self.assertEqual(e.motivo, "sesión, horario y Pomodoro")
        self.assertEqual(e.hasta, LUNES.replace(hour=12))
        self.assertEqual(cfg.objetivos_de_listas(e.perfiles),
                         {"sitio:a.com", "sitio:c.com/x", "app:discord.exe", "parte:youtube_shorts"})
        self.assertEqual(cfg.dominios_de_listas(e.perfiles), ["a.com"])   # sin rutas ni otros perfiles
        self.assertIn("sitio:z.com", cfg.objetivos_medidos())               # se mide lo de todos los perfiles
        self.assertEqual(set(cfg.estado(minutos(t, 26)).perfiles), {"Principal", "Trabajo"})   # descanso
        # Hasta cuándo sigue bloqueado cada perfil.
        self.assertEqual(cfg.estado(t, "Principal").hasta, minutos(t, 30))
        self.assertEqual(cfg.estado(t, "noche").hasta, minutos(t, 25))
        self.assertEqual(cfg.estado(t, "noche").motivo, "Pomodoro")
        self.assertFalse(cfg.estado(t, "Otro").activo)
        self.assertTrue(config.perfil_en_uso(e, "trabajo"))
        self.assertFalse(config.perfil_en_uso(e, "Otro"))
        self.assertEqual(config.unir(["a"]), "a")
        self.assertEqual(config.unir(["a", "b"]), "a y b")

    def test_renombrar_actualiza_las_referencias(self):
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"]), Perfil("Trabajo")],
                     horarios=[Horario([0], "09:00", "10:00", "Principal"), Horario([1], "09:00", "10:00", "Trabajo"),
                               Horario([2], "09:00", "10:00", "Fantasma")],
                     sesion_perfil="principal", pomodoro=Pomodoro(perfil="Trabajo"))
        self.assertIsNone(cfg.renombrar_perfil("principal", "  Casa   de campo "))
        self.assertEqual(cfg.nombres_perfiles(), ["Casa de campo", "Trabajo"])
        # Uno que no existía era del primero: ahora lo dice con su nombre.
        self.assertEqual([h.perfil for h in cfg.horarios], ["Casa de campo", "Trabajo", "Casa de campo"])
        self.assertEqual((cfg.sesion_perfil, cfg.pomodoro.perfil), ("Casa de campo", "Trabajo"))
        self.assertEqual(cfg.renombrar_perfil("Casa de campo", "trabajo"), "Ya hay un perfil llamado «Trabajo».")
        self.assertEqual(cfg.renombrar_perfil("Casa de campo", "   "), config.ERROR_NOMBRE_PERFIL)
        self.assertEqual(cfg.renombrar_perfil("Casa de campo", "x" * 31), config.ERROR_NOMBRE_PERFIL)
        self.assertIsNotNone(cfg.renombrar_perfil("Nadie", "Otro"))
        self.assertIsNone(cfg.renombrar_perfil("trabajo", "TRABAJO"))   # solo las mayúsculas del mismo
        self.assertEqual((cfg.pomodoro.perfil, cfg.horarios[1].perfil), ("TRABAJO", "TRABAJO"))
        self.assertEqual(cfg.usos_de_perfil("trabajo"), ["el horario Mar  ·  09:00 → 10:00"])
        cfg.pomodoro.inicio = "2026-11-16T10:00:00"
        self.assertEqual(cfg.usos_de_perfil("trabajo"), ["el horario Mar  ·  09:00 → 10:00", "el Pomodoro"])

    def test_agregar_y_borrar(self):
        cfg = Config()
        self.assertEqual(cfg.agregar_perfil(" Trabajo "), (Perfil("Trabajo"), None))
        self.assertEqual(cfg.agregar_perfil("PRINCIPAL"), (None, "Ya hay un perfil llamado «Principal»."))
        self.assertEqual(cfg.agregar_perfil(""), (None, config.ERROR_NOMBRE_PERFIL))
        cfg.horarios = [Horario([0], "09:00", "10:00", "Trabajo")]
        cfg.pomodoro.perfil = cfg.sesion_perfil = "Trabajo"
        self.assertIsNone(cfg.borrar_perfil("trabajo"))
        self.assertEqual(cfg.nombres_perfiles(), ["Principal"])
        self.assertEqual((cfg.horarios[0].perfil, cfg.pomodoro.perfil, cfg.sesion_perfil), ("Principal",) * 3)
        self.assertEqual(cfg.borrar_perfil("Principal"), "Siempre tiene que haber al menos un perfil.")
        cfg.agregar_perfil("Noche")
        self.assertIsNone(cfg.borrar_perfil("Principal"))   # lo del primero pasa al que queda primero
        self.assertEqual((cfg.nombres_perfiles(), cfg.horarios[0].perfil), (["Noche"], "Noche"))
        self.assertIsNotNone(cfg.borrar_perfil("Nadie"))


class TestPomodoro(unittest.TestCase):
    T = LUNES.replace(hour=9)

    def fase(self, enfoque, numero, ciclos, fin, largo=False):
        return config.FasePomodoro(enfoque, numero, ciclos, largo, minutos(self.T, fin))

    def test_fases_y_final(self):
        p = Pomodoro(self.T.isoformat(), 25, 5, 15, 4)
        self.assertEqual(p.duracion(), 4 * 25 + 3 * 5)   # con 4 ciclos no hay descanso largo
        self.assertEqual(p.fin(), minutos(self.T, 115))
        casos = {0: self.fase(True, 1, 4, 25), 24.9: self.fase(True, 1, 4, 25), 25: self.fase(False, 1, 4, 30),
                 30: self.fase(True, 2, 4, 55), 89: self.fase(False, 3, 4, 90), 90: self.fase(True, 4, 4, 115),
                 114.99: self.fase(True, 4, 4, 115), 115: None, 300: None}
        for m, esperado in casos.items():
            with self.subTest(minuto=m):
                self.assertEqual(p.fase(self.T + timedelta(minutes=m)), esperado)
        self.assertTrue(p.corriendo(minutos(self.T, 114)))
        self.assertFalse(p.corriendo(minutos(self.T, 115)))
        self.assertIsNone(Pomodoro().fase(self.T))   # sin inicio no corre
        self.assertEqual(self.fase(True, 1, 4, 25).nombre, "Enfoque")
        self.assertEqual(self.fase(False, 1, 4, 30).nombre, "Descanso")

    def test_descanso_largo_cada_4_si_quedan_mas(self):
        p = Pomodoro(self.T.isoformat(), 25, 5, 15, 8)
        self.assertEqual(p.duracion(), 8 * 25 + 6 * 5 + 15)
        self.assertEqual(p.fase(minutos(self.T, 115)), self.fase(False, 4, 8, 130, largo=True))
        self.assertEqual(p.fase(minutos(self.T, 130)), self.fase(True, 5, 8, 155))
        self.assertEqual(p.fase(minutos(self.T, 155)), self.fase(False, 5, 8, 160))   # el 5.º es corto
        self.assertEqual(p.fase(minutos(self.T, 244)), self.fase(True, 8, 8, 245))
        self.assertIsNone(p.fase(minutos(self.T, 245)))
        largos = [n for enfoque, n, _, largo in Pomodoro(ciclos=12).fases() if largo]
        self.assertEqual(largos, [4, 8])   # después del 12.º no hay descanso: termina
        self.assertEqual(Pomodoro(ciclos=1).fases(), [(True, 1, 25, False)])

    def test_sobrevive_a_un_reinicio(self):
        with tempfile.TemporaryDirectory() as carpeta:
            alm = Almacen(os.path.join(carpeta, "config.json"))
            alm.cfg.pomodoro = Pomodoro(self.T.isoformat(), 30, 10, 20, 3)
            alm.guardar()
            otra = Almacen(alm.ruta).cfg.pomodoro
        self.assertEqual(otra, alm.cfg.pomodoro)
        self.assertEqual(otra.fase(minutos(self.T, 35)), self.fase(False, 1, 3, 40))
        # Si atrasaron el reloj, cuenta como el primer enfoque (no lo deja libre).
        self.assertEqual(otra.fase(self.T - timedelta(hours=1)), self.fase(True, 1, 3, 30))
        # Un inicio con zona horaria se lee como hora local (se compara con horas sin zona).
        self.assertIsNone(Pomodoro("2026-11-16T09:00:00+00:00").momento_inicio().tzinfo)

    def test_solo_se_para_en_un_descanso(self):
        p = Pomodoro(self.T.isoformat())
        self.assertFalse(p.se_puede_parar(minutos(self.T, 10)))   # enfoque
        self.assertTrue(p.se_puede_parar(minutos(self.T, 26)))    # descanso
        self.assertFalse(p.se_puede_parar(minutos(self.T, 200)))  # ya terminó
        self.assertFalse(Pomodoro().se_puede_parar(self.T))

    def test_estado_durante_el_enfoque(self):
        cfg = Config(pomodoro=Pomodoro(self.T.isoformat()))
        e = cfg.estado(minutos(self.T, 1))
        self.assertEqual((e.activo, e.motivo, e.hasta, e.perfiles),
                         (True, "Pomodoro", minutos(self.T, 25), {"Principal": ["Pomodoro"]}))
        self.assertFalse(cfg.estado(minutos(self.T, 26)).activo)   # en el descanso no bloquea nada


class TestMotorFase3(unittest.TestCase):
    """El motor con perfiles, Pomodoro y pausas. No ve ni cierra programas de verdad."""
    setUp = TestMotorLimitesNuevos.setUp
    terminar = TestMotorLimitesNuevos.terminar
    motor = TestMotorLimitesNuevos.motor
    T = LUNES.replace(hour=10)

    def hosts_txt(self):
        return leer(self.ruta_hosts)

    def test_bloquea_la_union_de_los_perfiles_activos(self):
        self.abiertos = [(1, "Juego.exe"), (2, "Notas.exe")]
        perfiles = [Perfil("Principal", ["a.com"]), Perfil("Trabajo", ["b.com", "c.com/x"], ["juego.exe"]),
                    Perfil("Noche", ["d.com"], ["notas.exe"])]
        m = self.motor([], VentanaFalsa(programa="explorer.exe", titulo="Escritorio"), perfiles=perfiles,
                       horarios=[Horario([0], "09:00", "12:00", "Trabajo"), Horario([0], "20:00", "22:00", "Noche")],
                       sesion_fin=minutos(self.T, 30).isoformat(), sesion_perfil="Principal")
        estado, cerradas = m.paso(self.T)
        self.assertEqual(set(estado.perfiles), {"Principal", "Trabajo"})
        self.assertEqual((cerradas, self.cerrados), (["Juego.exe"], [1]))   # notas.exe es de otro perfil
        texto = self.hosts_txt()
        for dominio in ("a.com", "b.com"):
            self.assertIn(f"0.0.0.0 {dominio}", texto)
        for otro in ("c.com", "d.com"):   # una ruta no va al hosts; d.com es de un perfil que no está activo
            self.assertNotIn(otro, texto)

    def test_pomodoro_bloquea_en_el_enfoque_y_el_motor_lo_termina(self):
        m = self.motor([], VentanaFalsa(programa="explorer.exe", titulo="Escritorio"),
                       perfiles=listas(sitios=["youtube.com"]), pomodoro=Pomodoro(self.T.isoformat(), 25, 5, 15, 2))
        estado, _ = m.paso(minutos(self.T, 0, 1))
        self.assertEqual((estado.activo, estado.motivo), (True, "Pomodoro"))
        self.assertIn("0.0.0.0 youtube.com", self.hosts_txt())
        self.assertIsNone(m.fase_nueva)   # el primer paso no avisa
        estado, _ = m.paso(minutos(self.T, 25))
        self.assertFalse(estado.activo)   # descanso: no bloquea nada
        self.assertNotIn("youtube", self.hosts_txt())
        self.assertEqual(m.fase_nueva, config.FasePomodoro(False, 1, 2, False, minutos(self.T, 30)))
        m.paso(minutos(self.T, 25, 1))
        self.assertIsNone(m.fase_nueva)
        estado, _ = m.paso(minutos(self.T, 30))
        self.assertTrue(estado.activo)
        self.assertEqual((m.fase_nueva.enfoque, m.fase_nueva.numero), (True, 2))
        self.assertFalse(m.pomodoro_terminado)
        estado, _ = m.paso(minutos(self.T, 55))   # terminó el último enfoque
        self.assertFalse(estado.activo)
        self.assertIsNone(m.almacen.cfg.pomodoro.inicio)
        self.assertTrue(m.pomodoro_terminado)
        self.assertIsNone(Almacen(m.almacen.ruta).cfg.pomodoro.inicio)   # quedó guardado
        self.assertEqual(Almacen(m.almacen.ruta).cfg.pomodoro.ciclos, 2)  # con los últimos ajustes
        m.paso(minutos(self.T, 56))
        self.assertFalse(m.pomodoro_terminado)

    def test_pausa_de_un_horario_y_vuelve_a_bloquear(self):
        self.abiertos = [(4242, "Juego.exe")]
        limite = simple("app:juego.exe", 60)
        m = self.motor([limite], VentanaFalsa(programa="juego.exe", titulo="Juego"),
                       perfiles=listas(sitios=["x.com"], apps=["juego.exe"]), horarios=[Horario([0], "09:00", "12:00")])
        m.paso(self.T)
        self.assertEqual(self.cerrados, [4242])                       # lo bloquea el horario
        self.assertEqual(pausa.pausables(m.almacen.cfg, m.motivos, m.uso.datos, self.T), ["app:juego.exe", "sitio:x.com"])
        self.assertEqual(pausa.pausar(m.almacen.cfg, m.uso.datos, "app:juego.exe", self.T), minutos(self.T, 5))
        self.abiertos = [(4243, "Juego.exe")]
        for s in range(1, 11):
            m.paso(minutos(self.T, 0, s))
        self.assertEqual(self.cerrados, [4242])                       # en pausa no se cierra
        self.assertEqual(m.uso.datos.usados(limite), 10)              # y se mide igual
        self.assertEqual(m.pausados, {"app:juego.exe"})
        self.assertIn("0.0.0.0 x.com", self.hosts_txt())              # lo demás sigue bloqueado
        m.paso(minutos(self.T, 3, 59))
        self.assertEqual(m.pausas_por_terminar, [])
        m.paso(minutos(self.T, 4))                                    # queda un minuto: se avisa una vez
        self.assertEqual(m.pausas_por_terminar, ["app:juego.exe"])
        m.paso(minutos(self.T, 4, 1))
        self.assertEqual(m.pausas_por_terminar, [])
        _, cerradas = m.paso(minutos(self.T, 5))                      # terminó: se vuelve a cerrar
        self.assertEqual((m.pausas_terminadas, cerradas, self.cerrados), (["app:juego.exe"], ["Juego.exe"], [4242, 4243]))
        guardado = uso.AlmacenUso(os.path.join(self.dir, "uso.json")).datos
        self.assertEqual((guardado.pausas_activas, guardado.dias["2026-11-16"].pausas), ({}, 1))

    def test_pausa_de_una_sesion(self):
        self.abiertos = [(7, "Juego.exe")]
        m = self.motor([], VentanaFalsa(programa="juego.exe", titulo="Juego"),
                       perfiles=listas(sitios=["x.com"], apps=["juego.exe"]), sesion_fin=minutos(self.T, 60).isoformat())
        m.paso(self.T)
        self.assertEqual(self.cerrados, [7])                          # lo bloquea la sesión
        self.assertEqual(m.motivos, {"app:juego.exe": {"sesión"}, "sitio:x.com": {"sesión"}})
        self.assertEqual(pausa.pausables(m.almacen.cfg, m.motivos, m.uso.datos, self.T), ["app:juego.exe", "sitio:x.com"])
        self.assertEqual(pausa.pausar(m.almacen.cfg, m.uso.datos, "app:juego.exe", self.T), minutos(self.T, 5))
        self.abiertos = [(8, "Juego.exe")]
        m.paso(minutos(self.T, 0, 1))
        self.assertEqual(self.cerrados, [7])                          # en pausa no se cierra
        self.assertIn("0.0.0.0 x.com", self.hosts_txt())              # lo demás de la sesión sigue bloqueado
        self.assertEqual(m.uso.datos.pausas_hoy(), 1)                 # cuenta como cualquier pausa
        _, cerradas = m.paso(minutos(self.T, 5))                      # terminó: la sesión vuelve a cerrarlo
        self.assertEqual((cerradas, self.cerrados), (["Juego.exe"], [7, 8]))

    def test_una_sesion_que_empieza_durante_la_pausa_no_la_corta(self):
        self.abiertos = [(7, "Juego.exe")]
        m = self.motor([], VentanaFalsa(programa="juego.exe", titulo="Juego"), perfiles=listas(apps=["juego.exe"]),
                       horarios=[Horario([0], "09:00", "12:00")])
        m.paso(self.T)
        pausa.pausar(m.almacen.cfg, m.uso.datos, "app:juego.exe", self.T)
        self.abiertos = [(8, "Juego.exe")]
        m.paso(minutos(self.T, 0, 1))
        self.assertEqual(self.cerrados, [7])
        m.almacen.cfg.sesion_fin = minutos(self.T, 60).isoformat()
        m.paso(minutos(self.T, 0, 2))
        self.assertEqual(self.cerrados, [7])                          # la sesión no le gana a la pausa
        self.assertEqual((m.motivos, m.pausados), ({"app:juego.exe": {"horario", "sesión"}}, {"app:juego.exe"}))
        _, cerradas = m.paso(minutos(self.T, 5))                      # al terminar la pausa, sí bloquea
        self.assertEqual((cerradas, self.cerrados), (["Juego.exe"], [7, 8]))

    def test_un_enfoque_que_empieza_durante_la_pausa_bloquea(self):
        self.abiertos = [(7, "Juego.exe")]
        m = self.motor([], VentanaFalsa(programa="juego.exe", titulo="Juego"), perfiles=listas(apps=["juego.exe"]),
                       sesion_fin=minutos(self.T, 60).isoformat())
        m.paso(self.T)
        pausa.pausar(m.almacen.cfg, m.uso.datos, "app:juego.exe", self.T)
        self.abiertos = [(8, "Juego.exe")]
        m.paso(minutos(self.T, 0, 1))
        self.assertEqual(self.cerrados, [7])
        m.almacen.cfg.pomodoro.inicio = minutos(self.T, 0, 2).isoformat()
        m.paso(minutos(self.T, 0, 2))
        self.assertEqual(self.cerrados, [7, 8])                       # el enfoque del Pomodoro manda sobre la pausa
        self.assertEqual((m.motivos, m.pausados), ({"app:juego.exe": {"sesión", "Pomodoro"}}, {"app:juego.exe"}))
        self.assertFalse(pausa.se_puede_pausar(m.motivos["app:juego.exe"]))

    def test_pausa_en_un_compartido_libera_solo_ese_objetivo(self):
        redes = Limite(["sitio:instagram.com", "sitio:x.com"], "Redes", aperturas=1)
        ventana = VentanaFalsa(titulo="Inicio • Instagram - Google Chrome")
        m = self.motor([redes], ventana)
        m.uso.datos.al_dia(self.T)
        m.uso.datos.hoy.aperturas["grupo:Redes"] = 1                  # ya usó su única apertura
        m.paso(self.T)
        self.assertEqual((m.agotados, m.pestanas_cerradas), ([redes], ["sitio:instagram.com"]))
        self.assertIsNotNone(pausa.pausar(m.almacen.cfg, m.uso.datos, "sitio:instagram.com", minutos(self.T, 0, 1)))
        self.assertIn("grupo:Redes", m.uso.datos.hoy.choques)          # pausar algo de un límite es chocar con él
        ventana.ver("Inicio • Instagram - Google Chrome")
        for s in range(2, 100):
            m.paso(minutos(self.T, 0, s))
        datos = m.uso.datos
        self.assertEqual(m.agotados, [redes])                         # la pausa no lo desagota
        self.assertEqual(datos.abiertas(redes), 1)                    # ni suma aperturas al grupo
        self.assertEqual(datos.segundos("grupo:Redes"), 99)           # pero el tiempo se mide
        self.assertEqual(ventana.pestanas, [7])
        texto = self.hosts_txt()
        self.assertIn("0.0.0.0 x.com", texto)                         # el resto del grupo sigue bloqueado
        self.assertNotIn("instagram", texto)
        m.paso(minutos(self.T, 5, 1))                                 # terminó la pausa
        self.assertEqual(m.pestanas_cerradas, ["sitio:instagram.com"])
        self.assertIn("0.0.0.0 instagram.com", self.hosts_txt())

    def test_al_terminar_la_pausa_de_un_sitio_entero_se_cierra_su_pestana(self):
        ventana = VentanaFalsa(titulo="Inicio / X", url="x.com/home")
        m = self.motor([], ventana, perfiles=listas(sitios=["x.com"]), horarios=[Horario([0], "09:00", "12:00")])
        m.paso(self.T)
        self.assertEqual(m.pestanas_cerradas, [])                     # el hosts frena los sitios enteros
        pausa.pausar(m.almacen.cfg, m.uso.datos, "sitio:x.com", self.T)
        m.paso(minutos(self.T, 0, 3))
        self.assertNotIn("x.com", self.hosts_txt())
        m.paso(minutos(self.T, 5))
        self.assertEqual((m.pausas_terminadas, m.pestanas_cerradas), (["sitio:x.com"], ["sitio:x.com"]))
        self.assertIn("0.0.0.0 x.com", self.hosts_txt())
        ventana.ver("Inicio / X", "x.com/home")
        m.paso(minutos(self.T, 5, 3))
        self.assertEqual(m.pestanas_cerradas, [])                     # solo una vez: después, el hosts


class TestPausa(unittest.TestCase):
    T = LUNES.replace(hour=10)

    def test_frase(self):
        for bien in [pausa.FRASE, "elijo usar esto ahora a proposito", "  ELIJO   usar esto\tahora a PROPÓSITO ",
                     "Élijo usar ésto ahora á propósito"]:
            with self.subTest(bien=bien):
                self.assertTrue(pausa.frase_correcta(bien))
        for mal in ["", "Elijo usar esto ahora", "Elijo usar esto ahora a propósito.", "Elijo usar esto ahora a propositos"]:
            with self.subTest(mal=mal):
                self.assertFalse(pausa.frase_correcta(mal))
        self.assertEqual(pausa.normalizar_frase("  Él   ÁRBOL\nñandú "), "el arbol nandu")

    def test_que_se_puede_pausar(self):
        t = self.T
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"], ["discord.exe"]),
                               Perfil("Trabajo", ["b.com"], partes=["youtube_shorts"]), Perfil("Foco", ["c.com"])],
                     horarios=[Horario([0], "09:00", "12:00", "Trabajo"), Horario([0], "09:00", "12:00", "Foco")],
                     sesion_fin=minutos(t, 60).isoformat(), sesion_perfil="Principal",
                     pomodoro=Pomodoro(t.isoformat(), perfil="Foco"),
                     limites=[simple("app:steam.exe", 0), simple("sitio:a.com", 0)])
        u = de_hoy()
        u.al_dia(t)
        agotados = [l for l in cfg.limites if u.agotado(l)]
        motivos = pausa.motivos_de_bloqueo(cfg, cfg.estado(t), agotados)
        self.assertEqual(motivos, {"sitio:a.com": {"sesión", "límite"}, "app:discord.exe": {"sesión"},
                                   "sitio:b.com": {"horario"}, "parte:youtube_shorts": {"horario"},
                                   "sitio:c.com": {"horario", "Pomodoro"}, "app:steam.exe": {"límite"}})
        # Sí: lo de la sesión, un horario (también una parte) o un límite. No: lo del enfoque del
        # Pomodoro, aunque además lo bloquee un horario.
        self.assertEqual(pausa.pausables(cfg, motivos, u, t), ["app:discord.exe", "app:steam.exe", "parte:youtube_shorts",
                                                              "sitio:a.com", "sitio:b.com"])
        cfg.pausa = AjustesPausa(False)
        self.assertEqual(pausa.pausables(cfg, motivos, u, t), [])
        cfg.pausa = AjustesPausa(True, 2, 5)
        u.hoy.pausas = 2
        self.assertEqual((pausa.quedan(cfg, u), pausa.pausables(cfg, motivos, u, t)), (0, []))
        u.hoy.pausas = 1
        u.pausas_activas["sitio:b.com"] = minutos(t, 3)
        self.assertEqual(pausa.pausables(cfg, motivos, u, t), ["app:discord.exe", "app:steam.exe", "parte:youtube_shorts",
                                                              "sitio:a.com"])
        self.assertEqual(pausa.bloqueados(motivos, {"sitio:b.com", "sitio:c.com", "app:discord.exe"}),
                         set(motivos) - {"sitio:b.com", "app:discord.exe"})
        self.assertEqual(pausa.texto_motivos({"límite", "horario"}), "horario y límite diario")
        self.assertEqual(pausa.texto_motivos({"límite", "sesión"}), "sesión de concentración y límite diario")

    def test_la_sesion_se_puede_pausar_pero_no_el_enfoque(self):
        t = self.T
        cfg = Config(perfiles=listas(sitios=["x.com"], apps=["discord.exe"]), sesion_fin=minutos(t, 60).isoformat(),
                     pausa=AjustesPausa(True, 3, 5))
        u = Uso()
        # Solo la sesión: se pausa igual que un horario o un límite (mismos minutos, misma cuenta del día).
        motivos = pausa.motivos_de_bloqueo(cfg, cfg.estado(t), [])
        self.assertEqual(motivos, {"app:discord.exe": {"sesión"}, "sitio:x.com": {"sesión"}})
        self.assertEqual(pausa.pausables(cfg, motivos, u, t), ["app:discord.exe", "sitio:x.com"])
        self.assertEqual(pausa.pausar(cfg, u, "app:discord.exe", t), minutos(t, 5))
        self.assertEqual((u.pausas_hoy(), pausa.quedan(cfg, u)), (1, 2))
        self.assertEqual(pausa.bloqueados(motivos, u.pausados(t)), {"sitio:x.com"})
        # La sesión y el enfoque del Pomodoro a la vez: no se puede pausar, y el enfoque manda sobre
        # la pausa que ya estaba en curso.
        cfg.pomodoro = Pomodoro(t.isoformat())
        motivos = pausa.motivos_de_bloqueo(cfg, cfg.estado(t), [])
        self.assertEqual(motivos, {"app:discord.exe": {"sesión", "Pomodoro"}, "sitio:x.com": {"sesión", "Pomodoro"}})
        self.assertEqual(pausa.pausables(cfg, motivos, u, t), [])
        self.assertIsNone(pausa.pausar(cfg, u, "sitio:x.com", t))
        self.assertEqual(pausa.bloqueados(motivos, u.pausados(t)), {"app:discord.exe", "sitio:x.com"})
        # Solo el enfoque del Pomodoro, tampoco.
        cfg.sesion_fin = None
        motivos = pausa.motivos_de_bloqueo(cfg, cfg.estado(t), [])
        self.assertEqual(motivos, {"app:discord.exe": {"Pomodoro"}, "sitio:x.com": {"Pomodoro"}})
        self.assertEqual(pausa.pausables(cfg, motivos, u, t), [])
        self.assertIsNone(pausa.pausar(cfg, u, "sitio:x.com", t))
        self.assertEqual(u.pausas_hoy(), 1)

    def test_pausar_cuenta_y_vence(self):
        t = self.T
        cfg = Config(limites=[Limite(["app:steam.exe", "sitio:x.com"], "Juegos", 0)], pausa=AjustesPausa(True, 1, 5))
        u = Uso()
        self.assertIsNone(pausa.pausar(cfg, u, "app:discord.exe", t))   # no está bloqueado
        self.assertEqual(pausa.pausar(cfg, u, "app:steam.exe", t), minutos(t, 5))
        self.assertEqual((u.pausas_hoy(), u.hoy.choques), (1, ["grupo:Juegos"]))
        self.assertEqual(u.pausados(minutos(t, 4, 59)), {"app:steam.exe"})
        self.assertEqual(u.pausados(minutos(t, 5)), set())
        self.assertIsNone(pausa.pausar(cfg, u, "sitio:x.com", t))       # no quedan pausas hoy
        self.assertEqual(u.terminar_pausas(minutos(t, 4)), [])
        self.assertEqual(u.terminar_pausas(minutos(t, 5)), ["app:steam.exe"])
        self.assertEqual(u.pausas_activas, {})
        self.assertIsNotNone(pausa.pausar(cfg, u, "sitio:x.com", t + timedelta(days=1)))   # otro día, otra pausa
        self.assertEqual(u.pausas_hoy(), 1)

    def test_del_mismo_servicio(self):
        self.assertEqual(pausa.del_mismo_servicio("sitio:x.com"), {"sitio:twitter.com"})
        self.assertEqual(pausa.del_mismo_servicio("sitio:twitter.com"), {"sitio:x.com"})
        self.assertEqual(pausa.del_mismo_servicio("sitio:mobile.twitter.com"), {"sitio:x.com", "sitio:twitter.com"})
        self.assertEqual(pausa.del_mismo_servicio("sitio:youtube.com"), set())          # un servicio de un dominio
        for nada in ["sitio:x.com/home", "sitio:notx.com", "sitio:ejemplo.com", "app:x.com", "parte:youtube_shorts"]:
            with self.subTest(nada=nada):
                self.assertEqual(pausa.del_mismo_servicio(nada), set())
        # La interfaz usa los mismos datos para los sitios rápidos.
        self.assertIs(config.SITIOS_RAPIDOS, pausa.SITIOS_RAPIDOS)
        if interfaz is not None:
            self.assertIs(interfaz.SITIOS_RAPIDOS, config.SITIOS_RAPIDOS)

    def test_pausar_un_sitio_pausa_todo_su_servicio(self):
        t = self.T
        cfg = Config(perfiles=listas(sitios=["x.com", "twitter.com", "instagram.com"]),
                     horarios=[Horario([0], "09:00", "12:00")], pausa=AjustesPausa(True, 3, 5))
        u = Uso()
        fin = pausa.pausar(cfg, u, "sitio:x.com", t)
        self.assertEqual(fin, minutos(t, 5))
        self.assertEqual(u.pausas_activas, {"sitio:x.com": fin, "sitio:twitter.com": fin})   # instagram, no
        self.assertEqual(u.pausas_hoy(), 1)                                                # una sola pausa
        self.assertEqual(u.terminar_pausas(fin), ["sitio:twitter.com", "sitio:x.com"])
        # Desde el otro dominio, o desde un subdominio, también.
        cfg.perfiles[0].sitios.append("mobile.twitter.com")
        fin = pausa.pausar(cfg, u, "sitio:mobile.twitter.com", minutos(t, 10))
        self.assertEqual(u.pausas_activas, {"sitio:mobile.twitter.com": fin, "sitio:x.com": fin,
                                            "sitio:twitter.com": fin})
        self.assertEqual(u.pausas_hoy(), 2)

    def test_el_resto_del_servicio_se_pausa_solo_si_se_puede(self):
        t = self.T
        # twitter.com lo bloquea la sesión: se pausa junto con x.com (aunque a x.com lo bloquee un horario).
        cfg = Config(perfiles=[Perfil("Principal", ["x.com"]), Perfil("Foco", ["twitter.com"])],
                     horarios=[Horario([0], "09:00", "12:00")], sesion_fin=minutos(t, 60).isoformat(),
                     sesion_perfil="Foco")
        u = Uso()
        fin = pausa.pausar(cfg, u, "sitio:x.com", t)
        self.assertEqual(u.pausas_activas, {"sitio:x.com": fin, "sitio:twitter.com": fin})
        # twitter.com lo bloquea el enfoque del Pomodoro: no se pausa. Lo que no está bloqueado tampoco.
        cfg = Config(perfiles=[Perfil("Principal", ["x.com"]), Perfil("Foco", ["twitter.com"])],
                     horarios=[Horario([0], "09:00", "12:00")], pomodoro=Pomodoro(t.isoformat(), perfil="Foco"))
        u = Uso()
        fin = pausa.pausar(cfg, u, "sitio:x.com", t)
        self.assertEqual(u.pausas_activas, {"sitio:x.com": fin})
        self.assertIsNone(pausa.pausar(cfg, u, "sitio:twitter.com", t))
        # Ya en pausa: no se reemplaza su fin.
        cfg = Config(perfiles=listas(sitios=["x.com", "twitter.com"]), horarios=[Horario([0], "09:00", "12:00")])
        u = Uso()
        u.pausas_activas["sitio:twitter.com"] = minutos(t, 2)
        fin = pausa.pausar(cfg, u, "sitio:x.com", t)
        self.assertEqual(u.pausas_activas, {"sitio:x.com": fin, "sitio:twitter.com": minutos(t, 2)})
        # Una dirección con ruta no es el servicio entero.
        cfg = Config(perfiles=listas(sitios=["x.com/home", "twitter.com"]), horarios=[Horario([0], "09:00", "12:00")])
        u = Uso()
        fin = pausa.pausar(cfg, u, "sitio:x.com/home", t)
        self.assertEqual(u.pausas_activas, {"sitio:x.com/home": fin})

    def test_pausar_un_servicio_choca_con_los_limites_de_todos_sus_dominios(self):
        t = self.T
        cfg = Config(limites=[simple("sitio:x.com", 0), simple("sitio:twitter.com", 0), simple("sitio:reddit.com", 0)])
        u = Uso()
        fin = pausa.pausar(cfg, u, "sitio:x.com", t)
        self.assertEqual(u.pausas_activas, {"sitio:x.com": fin, "sitio:twitter.com": fin})
        self.assertEqual((u.pausas_hoy(), sorted(u.hoy.choques)), (1, ["sitio:twitter.com", "sitio:x.com"]))

    def test_pausas_activas_en_disco(self):
        u = Uso()
        u.pausar("app:discord.exe", LUNES.replace(hour=18, second=30, microsecond=5), 5)
        d = json.loads(json.dumps(u.a_dict()))
        self.assertEqual(d["pausas_activas"], {"app:discord.exe": "2026-11-16T18:05:30"})
        self.assertEqual(d["dias"]["2026-11-16"]["pausas"], 1)
        self.assertEqual(Uso.desde_dict(d).pausas_activas, {"app:discord.exe": datetime(2026, 11, 16, 18, 5, 30)})
        raro = Uso.desde_dict({"dias": {}, "pausas_activas": {"a": "malo", "b": 3, "c": "2026-11-16T18:00:00"}})
        self.assertEqual(raro.pausas_activas, {"c": datetime(2026, 11, 16, 18)})
        self.assertEqual(Uso.desde_dict({"dias": {}, "pausas_activas": "roto"}).pausas_activas, {})
        self.assertEqual(Uso.desde_dict({"fecha": "2026-11-16", "segundos": {}}).pausas_activas, {})   # uso viejo


class TestAflojarFase3(unittest.TestCase):
    def test_cambiar_el_perfil_de_un_horario(self):
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"], ["juego.exe"], ["youtube_shorts"]),
                               Perfil("Mas", ["a.com", "b.com"], ["juego.exe", "otro.exe"], ["youtube_shorts"]),
                               Perfil("SinApp", ["a.com", "b.com"], [], ["youtube_shorts"]),
                               Perfil("SinParte", ["a.com"], ["juego.exe"]), Perfil("Vacio")])
        self.assertFalse(cfg.cambio_de_perfil_afloja("Principal", "Principal"))
        self.assertFalse(cfg.cambio_de_perfil_afloja("Principal", "mas"))        # sin distinguir mayúsculas
        for afloja in ["SinApp", "SinParte", "Vacio"]:
            with self.subTest(afloja=afloja):
                self.assertTrue(cfg.cambio_de_perfil_afloja("Principal", afloja))
        self.assertFalse(cfg.cambio_de_perfil_afloja("Vacio", "SinApp"))
        h = Horario([0], "09:00", "12:00")
        en_curso, fuera = LUNES.replace(hour=10), LUNES.replace(hour=13)
        self.assertTrue(cfg.se_puede_cambiar_perfil(h, "Mas", en_curso))         # endurece: también en curso
        self.assertFalse(cfg.se_puede_cambiar_perfil(h, "SinApp", en_curso))     # afloja: solo sin el bloqueo
        self.assertTrue(cfg.se_puede_cambiar_perfil(h, "SinApp", fuera))
        self.assertTrue(cfg.se_puede_cambiar_perfil(h, "Vacio", fuera))
    def test_que_afloja_la_pausa(self):
        base = AjustesPausa(True, 3, 5)
        for despues in [AjustesPausa(True, 4, 5), AjustesPausa(True, 3, 6), AjustesPausa(True, 10, 15)]:
            with self.subTest(despues=despues):
                self.assertTrue(config.afloja_pausa(base, despues))
        for despues in [AjustesPausa(True, 2, 5), AjustesPausa(True, 3, 1), AjustesPausa(False, 10, 15), base]:
            with self.subTest(despues=despues):
                self.assertFalse(config.afloja_pausa(base, despues))
        self.assertTrue(config.afloja_pausa(AjustesPausa(False, 3, 5), AjustesPausa(True, 1, 1)))   # activarla
        self.assertFalse(config.afloja_pausa(AjustesPausa(False, 3, 5), AjustesPausa(False, 10, 15)))

    def test_cuando_se_puede_aflojar_la_pausa(self):
        self.assertTrue(de_hoy().se_puede_aflojar_pausa())
        for dia in [{"agotados": ["app:x.exe"]}, {"choques": ["parte:youtube_shorts"]}, {"pausas": 1}]:
            with self.subTest(dia=dia):
                self.assertFalse(de_hoy(**dia).se_puede_aflojar_pausa())
        u = de_hoy()
        u.pausas_activas["app:x.exe"] = datetime.now() + timedelta(minutes=2)
        self.assertFalse(u.se_puede_aflojar_pausa())
        if interfaz is None:
            return
        ahora = datetime.now()
        self.assertIsNone(interfaz.no_se_puede_aflojar_pausa(Config(), de_hoy(), ahora))
        con_sesion = Config(sesion_fin=(ahora + timedelta(minutes=10)).isoformat())
        self.assertIn("bloqueo está activo", interfaz.no_se_puede_aflojar_pausa(con_sesion, de_hoy(), ahora))
        con_enfoque = Config(pomodoro=Pomodoro(ahora.isoformat()))
        self.assertIn("bloqueo está activo", interfaz.no_se_puede_aflojar_pausa(con_enfoque, de_hoy(), ahora))
        self.assertIn("mañana", interfaz.no_se_puede_aflojar_pausa(Config(), de_hoy(pausas=1), ahora))


class TestCuentaFase3(unittest.TestCase):
    def test_pomodoro_y_pausas(self):
        t = LUNES.replace(hour=10)
        ahora = minutos(t, 12, 26)
        fase = Pomodoro(t.isoformat()).fase(ahora)
        lineas = cuenta.lineas_temporizadores(fase, {"app:discord.exe": minutos(t, 17), "parte:youtube_shorts": minutos(t, 13),
                                                     "sitio:x.com": minutos(t, 12)}, ahora)   # la vencida no sale
        self.assertEqual(cuenta.texto_cuenta(lineas), "Enfoque 12:34\nYouTube Shorts   Pausa 0:34\ndiscord   Pausa 4:34")
        self.assertTrue(cuenta.en_aviso(lineas))           # a una pausa le queda menos de un minuto
        self.assertFalse(cuenta.en_aviso(lineas[:1] + lineas[2:]))
        casi = Pomodoro(t.isoformat()).fase(minutos(t, 24, 30))
        self.assertFalse(cuenta.en_aviso(cuenta.lineas_temporizadores(casi, {}, minutos(t, 24, 30))))   # nunca rojo
        descanso = Pomodoro(t.isoformat()).fase(minutos(t, 26, 39))
        self.assertEqual(cuenta.texto_cuenta(cuenta.lineas_temporizadores(descanso, {}, minutos(t, 26, 39))),
                         "Descanso 3:21")
        con_limite = lineas[:1] + [("instagram.com", 300.0)]
        self.assertEqual(cuenta.texto_cuenta(con_limite), "Enfoque 12:34\ninstagram.com   5:00")
        self.assertEqual(cuenta.lineas_temporizadores(None, {}, t), [])


@unittest.skipIf(interfaz is None, "tkinter no está disponible")
class TestInterfazFase3(unittest.TestCase):
    def ventana(self, cfg, perfil="Principal", uso_hoy=None, **extra):
        """Un objeto con lo mínimo que usan los métodos de App, sin abrir ninguna ventana."""
        v = types.SimpleNamespace(
            almacen=types.SimpleNamespace(cfg=cfg), _pie=mock.Mock(), _guardar_y_aplicar=mock.Mock(), _ciclo=mock.Mock(),
            motor=types.SimpleNamespace(uso=types.SimpleNamespace(datos=uso_hoy or de_hoy()), guardar_uso=mock.Mock(),
                                        motivos={}),
            var_perfil=Var(perfil), var_perfil_sesion=Var(perfil), var_perfil_horario=Var(perfil),
            var_horas=Valor("0"), var_minutos=Valor("30"),
            lista_sitios=types.SimpleNamespace(seleccion=lambda: [0]),
            lista_apps=types.SimpleNamespace(seleccion=lambda: [0]),
            lista_horarios=types.SimpleNamespace(seleccion=lambda: [0]), **extra)
        for nombre in ("_perfil_elegido", "_perfil_bloqueado", "_perfil_de_sesion", "_ya_hay_bloqueo_mas_largo",
                       "_hay_bloqueo", "_mostrar_ajustes_pausa", "_con_pausa", "_agregar_sitios"):
            setattr(v, nombre, types.MethodType(getattr(interfaz.App, nombre), v))
        return v

    def test_quitar_solo_de_un_perfil_que_no_esta_en_uso(self):
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"], ["juego.exe"]), Perfil("Noche", ["b.com"], ["notas.exe"])],
                     sesion_fin=(datetime.now() + timedelta(minutes=10)).isoformat(timespec="seconds"),
                     sesion_perfil="Principal")
        v = self.ventana(cfg)
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._quitar_sitios(v)
            interfaz.App._quitar_apps(v)
        self.assertEqual(aviso.call_count, 2)
        self.assertIn("«Principal» está bloqueando", aviso.call_args.args[1])
        self.assertEqual((cfg.perfiles[0].sitios, cfg.perfiles[0].apps), (["a.com"], ["juego.exe"]))
        v._agregar_sitios(["c.com"])                                   # agregar siempre se puede
        self.assertEqual(cfg.perfiles[0].sitios, ["a.com", "c.com"])
        v.var_perfil = Var("Noche")                                    # otro perfil: sí
        interfaz.App._quitar_sitios(v)
        interfaz.App._quitar_apps(v)
        self.assertEqual((cfg.perfiles[1].sitios, cfg.perfiles[1].apps), ([], []))

    def test_borrar_perfil(self):
        dia = (datetime.now().weekday() + 3) % 7   # un horario que no está en curso ahora
        cfg = Config(perfiles=[Perfil("Principal"), Perfil("Noche", ["b.com"])],
                     horarios=[Horario([dia], "21:00", "22:00", "Noche")], sesion_perfil="Noche",
                     sesion_fin=(datetime.now() + timedelta(minutes=10)).isoformat(timespec="seconds"))
        v = self.ventana(cfg, "Noche")
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso, \
                mock.patch.object(interfaz.messagebox, "askyesno") as pregunta:
            interfaz.App._borrar_perfil(v)                             # en uso: no
        aviso.assert_called_once()
        pregunta.assert_not_called()
        cfg.sesion_fin = None
        with mock.patch.object(interfaz.messagebox, "askyesno", return_value=True) as pregunta:
            interfaz.App._borrar_perfil(v)
        self.assertIn(f"Lo usa el horario {config.DIAS[dia]}  ·  21:00 → 22:00: pasará a usar «Principal».",
                      pregunta.call_args.args[1])
        self.assertEqual((cfg.nombres_perfiles(), cfg.horarios[0].perfil, cfg.sesion_perfil),
                         (["Principal"], "Principal", "Principal"))
        self.assertEqual(v.var_perfil.get(), "Principal")
        with mock.patch.object(interfaz.messagebox, "showinfo") as info:
            interfaz.App._borrar_perfil(v)                             # el último no
        info.assert_called_once()
        self.assertEqual(len(cfg.perfiles), 1)

    def test_crear_y_renombrar_perfil(self):
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"])],
                     sesion_fin=(datetime.now() + timedelta(minutes=10)).isoformat(timespec="seconds"))
        v = self.ventana(cfg)
        with mock.patch.object(interfaz.simpledialog, "askstring", return_value=" Noche "):
            interfaz.App._nuevo_perfil(v)                              # crear, también durante un bloqueo
        self.assertEqual((cfg.nombres_perfiles(), v.var_perfil.get()), (["Principal", "Noche"], "Noche"))
        v.var_perfil = Var("Principal")
        v.var_perfil_horario = Var("Noche")
        with mock.patch.object(interfaz.simpledialog, "askstring", return_value="Casa"):
            interfaz.App._renombrar_perfil(v)                          # renombrar no afloja: también
        self.assertEqual(cfg.nombres_perfiles(), ["Casa", "Noche"])
        self.assertEqual((v.var_perfil.get(), v.var_perfil_sesion.get(), v.var_perfil_horario.get()),
                         ("Casa", "Casa", "Noche"))
        self.assertTrue(cfg.estado().activo)                           # la sesión sigue con su perfil
        self.assertEqual(cfg.estado().perfiles, {"Casa": ["sesión"]})
        with mock.patch.object(interfaz.simpledialog, "askstring", return_value="noche"), \
                mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._renombrar_perfil(v)
        self.assertIn("Ya hay un perfil", aviso.call_args.args[1])

    def test_cambiar_el_perfil_de_un_horario(self):
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"]), Perfil("Noche")],
                     horarios=[Horario([0], "09:00", "12:00"), Horario([1], "09:00", "12:00")])
        v = self.ventana(cfg, "Noche")
        with mock.patch.object(interfaz, "datetime", Reloj(LUNES.replace(hour=10))), \
                mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._cambiar_perfil_horarios(v)                   # el del lunes está en curso
            aviso.assert_called_once()
            self.assertEqual(cfg.horarios[0].perfil, "Principal")
            v.lista_horarios = types.SimpleNamespace(seleccion=lambda: [1])
            interfaz.App._cambiar_perfil_horarios(v)                   # el del martes, no
        self.assertEqual(cfg.horarios[1].perfil, "Noche")

    def test_cambiar_el_perfil_de_un_horario_en_curso_a_uno_mas_estricto(self):
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"], ["juego.exe"]), Perfil("Noche", ["b.com"]),
                               Perfil("Todo", ["a.com", "b.com"], ["juego.exe"], ["youtube_shorts"])],
                     horarios=[Horario([0], "09:00", "12:00")])
        v = self.ventana(cfg, "Todo")
        v.lista_horarios = types.SimpleNamespace(seleccion=lambda: [0])
        with mock.patch.object(interfaz, "datetime", Reloj(LUNES.replace(hour=10))), \
                mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._cambiar_perfil_horarios(v)                   # tiene todo lo de Principal: sí
            aviso.assert_not_called()
            self.assertEqual(cfg.horarios[0].perfil, "Todo")
            v.var_perfil_horario = Var("Noche")
            interfaz.App._cambiar_perfil_horarios(v)                   # a Noche le falta lo de Todo: no
            aviso.assert_called_once()
        self.assertEqual(cfg.horarios[0].perfil, "Todo")
        v._guardar_y_aplicar.assert_called_once()

    def test_sesion_con_perfil(self):
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"]), Perfil("Vacio"), Perfil("Trabajo", ["b.com"])],
                     horarios=[Horario([0], "09:00", "12:00", "Principal")])
        v = self.ventana(cfg, "Vacio")
        reloj = Reloj(LUNES.replace(hour=10))
        with mock.patch.object(interfaz, "datetime", reloj), \
                mock.patch.object(interfaz.messagebox, "showinfo") as info, \
                mock.patch.object(interfaz.messagebox, "askyesno", return_value=True) as pregunta:
            interfaz.App._iniciar_sesion(v)                            # un perfil vacío no bloquea nada
            self.assertIn("del perfil «Vacio»", info.call_args.args[1])
            v.var_perfil_sesion = Var("Principal")                     # su horario ya dura más
            interfaz.App._iniciar_sesion(v)
            self.assertEqual(info.call_args.args[0], "Ya hay un bloqueo más largo")
            pregunta.assert_not_called()
            v.var_perfil_sesion = Var("Trabajo")                       # otro perfil: el horario no lo cubre
            interfaz.App._iniciar_sesion(v)
            self.assertIn("Se bloquearán 1 sitio y 0 aplicaciones del perfil «Trabajo» durante 30 minutos",
                          pregunta.call_args.args[1])
            self.assertEqual((cfg.sesion_fin, cfg.sesion_perfil), ("2026-11-16T10:30:00", "Trabajo"))
            v.var_perfil_sesion, v.var_horas = Var("Principal"), Valor("1")
            interfaz.App._iniciar_sesion(v)                            # extender no cambia el perfil
        self.assertEqual((cfg.sesion_fin, cfg.sesion_perfil), ("2026-11-16T11:30:00", "Trabajo"))

    def test_pomodoro(self):
        cfg = Config(perfiles=[Perfil("Principal", ["a.com"]), Perfil("Vacio")])
        v = self.ventana(cfg)
        reloj = Reloj(LUNES.replace(hour=10))
        with mock.patch.object(interfaz, "datetime", reloj), \
                mock.patch.object(interfaz.messagebox, "askyesno", return_value=True) as pregunta, \
                mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._empezar_pomodoro(v)
            self.assertIn("4 enfoques de 25 minutos, con descansos de 5 minutos. Termina hoy a las 11:55.",
                          pregunta.call_args.args[1])
            self.assertEqual(cfg.pomodoro.inicio, "2026-11-16T10:00:00")
            reloj.actual = LUNES.replace(hour=10, minute=10)
            interfaz.App._parar_pomodoro(v)                            # en un enfoque no se para
            self.assertEqual(aviso.call_count, 1)
            self.assertFalse(interfaz.App._guardar_pomodoro(v, Pomodoro(enfoque=50)))   # ni se ajusta
            self.assertEqual((aviso.call_count, cfg.pomodoro.enfoque), (2, 25))
            reloj.actual = LUNES.replace(hour=10, minute=26)
            interfaz.App._parar_pomodoro(v)                            # en el descanso, sí
            self.assertIsNone(cfg.pomodoro.inicio)
            self.assertTrue(interfaz.App._guardar_pomodoro(v, Pomodoro("2026-11-16T10:00:00", 50, 10, 20, 2, "Vacio")))
            self.assertEqual(cfg.pomodoro, Pomodoro(None, 50, 10, 20, 2, "Vacio"))
            pregunta.reset_mock()
            with mock.patch.object(interfaz.messagebox, "showinfo") as info:
                interfaz.App._empezar_pomodoro(v)                      # su perfil está vacío
            info.assert_called_once()
            pregunta.assert_not_called()
            self.assertIsNone(cfg.pomodoro.inicio)

    def test_ajustes_de_la_pausa(self):
        cfg = Config(pausa=AjustesPausa(True, 3, 5))
        u = de_hoy()
        v = self.ventana(cfg, uso_hoy=u, var_pausa_activa=Var(True), var_pausa_por_dia=Var("2"),
                         var_pausa_minutos=Var("5"))
        interfaz.App._guardar_pausa(v)                                 # bajar siempre se puede
        self.assertEqual(cfg.pausa, AjustesPausa(True, 2, 5))
        cfg.sesion_fin = (datetime.now() + timedelta(minutes=10)).isoformat(timespec="seconds")
        v.var_pausa_por_dia.set("4")
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            interfaz.App._guardar_pausa(v)                             # subir durante un bloqueo, no
            self.assertEqual((cfg.pausa, v.var_pausa_por_dia.get()), (AjustesPausa(True, 2, 5), "2"))
            cfg.sesion_fin = None
            u.hoy.pausas = 1
            v.var_pausa_minutos.set("10")
            interfaz.App._guardar_pausa(v)                             # ni un día en que usaste una pausa
            self.assertEqual(cfg.pausa, AjustesPausa(True, 2, 5))
            self.assertEqual(aviso.call_count, 2)
            u.hoy.pausas = 0
            v.var_pausa_minutos.set("10")
            interfaz.App._guardar_pausa(v)
            self.assertEqual(cfg.pausa, AjustesPausa(True, 2, 10))
            v.var_pausa_activa.set(False)
            u.hoy.choques.append("app:x.exe")
            interfaz.App._guardar_pausa(v)                             # desactivarla, siempre
            self.assertFalse(cfg.pausa.activa)
            v.var_pausa_activa.set(True)
            interfaz.App._guardar_pausa(v)                             # activarla es aflojar
            self.assertFalse(cfg.pausa.activa)
            self.assertFalse(v.var_pausa_activa.get())
            v.var_pausa_por_dia.set("11")
            interfaz.App._guardar_pausa(v)
            self.assertEqual(aviso.call_args.args[1], interfaz.ERROR_PAUSA)
        self.assertEqual(aviso.call_count, 4)

    def test_pausar_y_avisos(self):
        cfg = Config(limites=[simple("app:steam.exe", 0)])
        v = self.ventana(cfg, uso_hoy=Uso())
        self.assertTrue(interfaz.App._pausar(v, "app:steam.exe"))
        v.motor.guardar_uso.assert_called_once()
        v._ciclo.assert_called_once()
        self.assertIn("Pausa de 5 min para steam.exe", v._pie.call_args.args[0])
        with mock.patch.object(interfaz.messagebox, "showwarning") as aviso:
            self.assertFalse(interfaz.App._pausar(v, "app:steam.exe"))   # ya está en pausa
            self.assertFalse(interfaz.App._pausar(v, "app:discord.exe"))  # no está bloqueado
        self.assertEqual(aviso.call_count, 2)
        v = self.ventana(Config(limites=[simple("sitio:x.com", 0), simple("sitio:twitter.com", 0)]), uso_hoy=Uso())
        self.assertTrue(interfaz.App._pausar(v, "sitio:x.com"))      # con los otros dominios del servicio
        self.assertIn("Pausa de 5 min para x.com y twitter.com", v._pie.call_args.args[0])
        # El aviso de "se cerró" menciona la pausa solo si se puede pausar.
        u = de_hoy(pausas=1)
        v = self.ventana(Config(), uso_hoy=u)
        v.motor.motivos = {"app:steam.exe": {"límite"}, "app:x.exe": {"sesión", "horario"},
                           "app:y.exe": {"sesión", "Pomodoro"}, "app:z.exe": {"Pomodoro"}}
        ahora = datetime(2026, 11, 16, 10)
        con = "Vuelve mañana.\nSi de verdad lo necesitas: «Pausa consciente…» en el Bloqueador (2 de 3 hoy)."
        self.assertEqual(v._con_pausa("app:steam.exe", "Vuelve mañana.", ahora), con)
        self.assertEqual(v._con_pausa("app:x.exe", "Vuelve mañana.", ahora), con)          # la sesión, también
        for fijo in ("app:y.exe", "app:z.exe"):                                            # el enfoque, no
            self.assertEqual(v._con_pausa(fijo, "Vuelve mañana.", ahora), "Vuelve mañana.")
        self.assertTrue(v._con_pausa("app:steam.exe", None, ahora).startswith("Si de verdad"))
        u.hoy.pausas = 3
        self.assertEqual(v._con_pausa("app:steam.exe", "Vuelve mañana.", ahora), "Vuelve mañana.")
        self.assertEqual(v._con_pausa("app:x.exe", "Vuelve mañana.", ahora), "Vuelve mañana.")

    def test_espera_y_frase(self):
        self.assertFalse(interfaz.listo_para_pausar(29.9, pausa.FRASE, True))
        self.assertTrue(interfaz.listo_para_pausar(30, "elijo usar esto ahora a proposito", True))
        self.assertFalse(interfaz.listo_para_pausar(31, pausa.FRASE, False))
        self.assertFalse(interfaz.listo_para_pausar(31, "Elijo", True))

    def test_textos(self):
        t = LUNES.replace(hour=10)
        e = interfaz.origen_bloqueo
        self.assertEqual(e(Estado(True, None, "sesión")), "Sesión de concentración")
        self.assertEqual(e(Estado(True, None, "Pomodoro")), "Pomodoro")
        self.assertEqual(e(Estado(True, None, "sesión y horario")), "Sesión y horario")
        self.assertEqual(e(Estado(True, None, "sesión, horario y Pomodoro")), "Sesión, horario y Pomodoro")
        self.assertEqual(interfaz.texto_perfiles_activos(
            Estado(True, None, "", perfiles={"Trabajo": ["sesión"], "Principal": ["horario", "Pomodoro"]})),
            "Trabajo (sesión), Principal (horario y Pomodoro)")
        dos = Config(perfiles=[Perfil("Principal"), Perfil("Noche")])
        self.assertEqual(interfaz.texto_horario(Horario([0], "09:00", "10:00", "noche"), dos),
                         "Lun  ·  09:00 → 10:00  ·  perfil Noche")
        self.assertEqual(interfaz.texto_horario(Horario([0], "09:00", "10:00"), Config()), "Lun  ·  09:00 → 10:00")
        p = interfaz.texto_pomodoro
        self.assertEqual(p(Pomodoro(), t, Config()), "4 enfoques de 25 min, descansos de 5 min")
        self.assertEqual(p(Pomodoro(ciclos=8, perfil="noche"), t, dos),
                         "8 enfoques de 25 min, descansos de 5 min (largo: 15 min) · Noche")
        corriendo = Pomodoro(t.isoformat(), ciclos=2)
        self.assertEqual(p(corriendo, minutos(t, 12, 26)), "Enfoque 1 de 2 · quedan 12:34 · no se puede parar")
        self.assertEqual(p(corriendo, minutos(t, 26)), "Descanso · quedan 4:00 · después, enfoque 2 de 2")
        self.assertEqual(p(corriendo, minutos(t, 31)), "Enfoque 2 de 2 · quedan 24:00 · es el último")
        self.assertEqual(interfaz.pomodoro_elegido("50", "10", "20", "6", "Noche", Pomodoro("x")),
                         (Pomodoro(None, 50, 10, 20, 6, "Noche"), None))
        for malo in [("4", "5", "15", "4"), ("25", "0", "15", "4"), ("25", "5", "61", "4"), ("25", "5", "15", "13"),
                     ("x", "5", "15", "4")]:
            with self.subTest(malo=malo):
                self.assertEqual(interfaz.pomodoro_elegido(*malo, "Principal", Pomodoro()), (None, interfaz.ERROR_POMODORO))
        self.assertEqual(interfaz.pausa_elegida(True, " 3 ", "5"), (AjustesPausa(True, 3, 5), None))
        for por_dia, mins in [("0", "5"), ("11", "5"), ("3", "0"), ("3", "16"), ("a", "5")]:
            self.assertEqual(interfaz.pausa_elegida(True, por_dia, mins), (None, interfaz.ERROR_PAUSA))
        cfg = Config()
        self.assertEqual(interfaz.texto_pausas(cfg, de_hoy(pausas=1)), "Te quedan 2 de 3 pausas hoy.")
        self.assertEqual(interfaz.texto_pausas(cfg, de_hoy(pausas=2)), "Te queda 1 de 3 pausas hoy.")
        self.assertEqual(interfaz.texto_pausas(cfg, de_hoy(pausas=3)), "Ya usaste las 3 pausas de hoy.")
        self.assertEqual(interfaz.texto_pausas_historial(cfg, de_hoy(pausas=1)), "Pausas conscientes hoy: 1 de 3.")
        cfg.pausa.activa = False
        self.assertIn("desactivada", interfaz.texto_pausas(cfg, de_hoy()))
        self.assertIn("desactivada", interfaz.texto_pausas_historial(cfg, de_hoy()))
        self.assertIn("algo que bloquea una sesión, un horario o un límite (no el enfoque del Pomodoro)",
                      interfaz.COMO_FUNCIONA)

    def test_cuenta_con_el_pomodoro_aunque_no_haya_nada_a_la_vista(self):
        v = TestInterfazCuenta.ventana(self, en_pantalla=[])
        v.almacen.cfg.pomodoro.inicio = datetime.now().isoformat(timespec="seconds")
        v._actualizar_cuenta()
        lineas = v.cuenta.mostrar.call_args.args[0]
        self.assertEqual((len(lineas), lineas[0][0], lineas[0][1].etiqueta), (1, "", "Enfoque"))
        v.cuenta.ocultar.assert_not_called()


if __name__ == "__main__":
    unittest.main()
