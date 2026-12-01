package com.bloqueador.android.dominio

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneOffset

// Pruebas del Pomodoro: fases (con los descansos largos y el final), bloqueo durante el enfoque,
// cuándo se puede detener o configurar, y cómo se guarda.

class PomodoroTest {

    private companion object {
        val UTC: ZoneOffset = ZoneOffset.UTC

        /** Lunes 16/11/2026 a las 09:00. */
        val NUEVE: LocalDateTime = LocalDateTime.of(2026, 11, 16, 9, 0)
        val INICIO: Instant = NUEVE.toInstant(UTC)

        fun min(m: Long): Instant = INICIO.plusSeconds(m * 60)

        val TRABAJO = Perfil("Trabajo", Listas(apps = listOf("com.a")))
    }

    /** (enfoque, número, largo) de la fase en el minuto [m], o null si no hay. */
    private fun Pomodoro.en(m: Long): Triple<Boolean, Int, Boolean>? = fase(min(m))?.let { Triple(it.enfoque, it.numero, it.largo) }

    @Test
    fun cuatroEnfoquesSinDescansoLargoAlFinal() {
        val p = Pomodoro(INICIO)   // 25 / 5 / 15 x 4
        assertEquals(Triple(true, 1, false), p.en(0))
        assertEquals(Triple(true, 1, false), p.en(24))
        assertEquals(Triple(false, 1, false), p.en(25))
        assertEquals(Triple(true, 2, false), p.en(30))
        assertEquals(Triple(false, 3, false), p.en(85))
        assertEquals(Triple(true, 4, false), p.en(90))
        assertEquals(Triple(true, 4, false), p.en(114))
        // Termina al acabar el último enfoque: no hay descanso después.
        assertNull(p.en(115))
        assertEquals(115, p.minutosTotales)
        assertEquals(min(115), p.fin)
        assertTrue(p.terminado(min(115)))
        assertFalse(p.terminado(min(114)))
    }

    @Test
    fun cadaCuatroEnfoquesElDescansoEsLargo() {
        val p = Pomodoro(INICIO, ciclos = 9)
        // Enfoque 4 termina a los 115 min; el descanso largo dura 15.
        assertEquals(Triple(false, 4, true), p.en(115))
        assertEquals(Triple(false, 4, true), p.en(129))
        assertEquals(Triple(true, 5, false), p.en(130))
        // Enfoque 8 termina a los 130 + 4 * 25 + 3 * 5 = 245: otro largo, porque queda el 9.
        assertEquals(Triple(false, 8, true), p.en(245))
        assertEquals(Triple(true, 9, false), p.en(260))
        assertNull(p.en(285))
        assertEquals(285, p.minutosTotales)
        // Con 8 enfoques, después del octavo no hay descanso: termina.
        val ocho = Pomodoro(INICIO, ciclos = 8)
        assertEquals(245, ocho.minutosTotales)
        assertNull(ocho.en(245))
        assertTrue(ocho.descansoLargoTras(4))
        assertFalse(ocho.descansoLargoTras(8))
    }

    @Test
    fun otrosValores() {
        val p = Pomodoro(INICIO, enfoque = 50, descanso = 10, descansoLargo = 30, ciclos = 1)
        assertEquals(Triple(true, 1, false), p.en(49))
        assertNull(p.en(50))
        assertEquals(50, p.minutosTotales)
        val fase = Pomodoro(INICIO).fase(min(10))
        assertNotNull(fase)
        assertEquals(15 * 60_000L, fase!!.restanteMs(min(10)))
        assertEquals("Enfoque", fase.nombre())
        assertEquals("Descanso largo", Pomodoro(INICIO, ciclos = 5).fase(min(120))!!.nombre())
    }

    @Test
    fun sinEmpezarOConElRelojAtrasado() {
        assertNull(Pomodoro().fase(INICIO))
        assertNull(Pomodoro().fin)
        assertFalse(Pomodoro().terminado(INICIO))
        // Si el reloj quedó antes del inicio, cuenta como el primer enfoque.
        assertEquals(Triple(true, 1, false), Pomodoro(INICIO).en(-10))
    }

    @Test
    fun elEnfoqueBloqueaSuPerfilYElDescansoNo() {
        val cfg = Config(perfiles = listOf(Perfil(PERFIL_PRINCIPAL), TRABAJO), pomodoro = Pomodoro(INICIO, perfil = "Trabajo"))
        val e = cfg.estado(NUEVE.plusMinutes(10), UTC)
        assertTrue(e.activo)
        assertEquals(MOTIVO_POMODORO, e.motivo)
        assertEquals(mapOf("Trabajo" to setOf(MOTIVO_POMODORO)), e.perfiles)
        assertEquals(TRABAJO.listas, e.listas)
        assertEquals(TRABAJO.listas, e.firmes)       // no se puede pausar
        assertEquals(NUEVE.plusMinutes(25), e.hasta)
        assertFalse(cfg.estado(NUEVE.plusMinutes(27), UTC).activo)   // descanso
        assertTrue(cfg.estado(NUEVE.plusMinutes(30), UTC).activo)    // enfoque 2
        assertFalse(cfg.estado(NUEVE.plusMinutes(115), UTC).activo)  // terminó
    }

    @Test
    fun unBloqueoQueTerminaCuandoEmpiezaUnEnfoqueSeEncadena() {
        // La sesión termina a las 09:30, justo cuando empieza el enfoque 2 (hasta las 09:55).
        val cfg = Config(sesionFin = NUEVE.plusMinutes(30).toInstant(UTC), pomodoro = Pomodoro(INICIO))
        val e = cfg.estado(NUEVE.plusMinutes(27), UTC)
        assertEquals("sesión y Pomodoro", e.motivo)
        assertEquals(NUEVE.plusMinutes(55), e.hasta)
        // Durante el enfoque 1 sin sesión, el bloqueo termina con el enfoque.
        assertEquals(NUEVE.plusMinutes(25), Config(pomodoro = Pomodoro(INICIO)).estado(NUEVE, UTC).hasta)
    }

    @Test
    fun soloSeDetieneEnUnDescanso() {
        val cfg = Config(pomodoro = Pomodoro(INICIO))
        assertFalse(cfg.pomodoro.sePuedeDetener(min(10)))
        assertNull(cfg.conPomodoroDetenido(min(10)))
        assertTrue(cfg.pomodoro.sePuedeDetener(min(26)))
        assertNull(cfg.conPomodoroDetenido(min(26))!!.pomodoro.inicio)
        // Parar no cambia los ajustes (quedan como los últimos usados).
        assertEquals(cfg.pomodoro.copy(inicio = null), cfg.conPomodoroDetenido(min(26))!!.pomodoro)
    }

    @Test
    fun soloSeConfiguraYSeEmpiezaSinPomodoroCorriendo() {
        val cfg = Config(perfiles = listOf(Perfil(PERFIL_PRINCIPAL), TRABAJO))
        val empezado = cfg.conPomodoroIniciado(Pomodoro(enfoque = 50, perfil = "trabajo"), INICIO)
        assertNotNull(empezado)
        assertEquals(INICIO, empezado!!.pomodoro.inicio)
        assertEquals("Trabajo", empezado.pomodoro.perfil)
        assertEquals(50, empezado.pomodoro.enfoque)
        // Corriendo (también en un descanso), no se cambia ni se vuelve a empezar.
        assertNull(empezado.conPomodoroIniciado(Pomodoro(), min(10)))
        assertNull(empezado.conAjustesPomodoro(Pomodoro(enfoque = 30), min(52)))
        // Ajustes fuera de rango: no.
        assertNull(cfg.conAjustesPomodoro(Pomodoro(enfoque = 4), INICIO))
        assertNull(cfg.conPomodoroIniciado(Pomodoro(ciclos = 13), INICIO))
        assertEquals(30, cfg.conAjustesPomodoro(Pomodoro(enfoque = 30), INICIO)!!.pomodoro.enfoque)
        assertNull(cfg.conAjustesPomodoro(Pomodoro(enfoque = 30), INICIO)!!.pomodoro.inicio)
    }

    @Test
    fun alTerminarSePoneEnNull() {
        val cfg = Config(pomodoro = Pomodoro(INICIO))
        assertEquals(cfg, cfg.sinVencidos(min(100)))
        assertNull(cfg.sinVencidos(min(115)).pomodoro.inicio)
        assertEquals(25, cfg.sinVencidos(min(115)).pomodoro.enfoque)
    }

    @Test
    fun seGuardaYSeLee() {
        val p = Pomodoro(INICIO, enfoque = 45, descanso = 10, descansoLargo = 20, ciclos = 6, perfil = "Trabajo")
        val o = p.aJson()
        assertEquals(INICIO.toEpochMilli(), o.getLong("inicio_ms"))
        assertEquals(p, Pomodoro.desdeJson(JSONObject(o.toString())))
        assertNull(Pomodoro.desdeJson(Pomodoro().aJson()).inicio)
        // Fuera de rango o roto: de fábrica.
        val malo = JSONObject("""{"inicio_ms": "no", "enfoque": 4, "descanso": 61, "descanso_largo": 0, "ciclos": 13}""")
        assertEquals(Pomodoro(perfil = ""), Pomodoro.desdeJson(malo))
        assertEquals(
            Pomodoro(enfoque = 180, descanso = 1, descansoLargo = 60, ciclos = 12, perfil = ""),
            Pomodoro.desdeJson(JSONObject("""{"enfoque": 180, "descanso": 1, "descanso_largo": 60, "ciclos": 12}""")),
        )
    }

    @Test
    fun laCuentaMuestraLaFase() {
        val p = Pomodoro(INICIO)
        val enfoque = lineaPomodoro(p, min(10).plusSeconds(26))!!
        assertEquals("Enfoque", enfoque.nombre)
        assertEquals("Enfoque   14:34", textoCuenta(listOf(enfoque)))
        // Nunca se pone roja, aunque queden menos de 5 minutos.
        assertFalse(enAviso(listOf(lineaPomodoro(p, min(24))!!)))
        assertEquals("Descanso   3:21", textoCuenta(listOf(lineaPomodoro(p, min(26).plusSeconds(39))!!)))
        assertNull(lineaPomodoro(p, min(115)))
        assertNull(lineaPomodoro(Pomodoro(), INICIO))
    }
}
