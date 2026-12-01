package com.bloqueador.android.dominio

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

// Pruebas del historial de uso: formato guardado, poda a 8 semanas, rachas y tabla por objetivo.

class HistorialTest {

    private companion object {
        val LUNES: LocalDate = LocalDate.of(2026, 11, 16)
        const val MIN = 60_000L
        val MALO = DiaUso(agotados = setOf("app:a.b"))
    }

    // ---------- formato guardado ----------

    @Test
    fun seGuardaYSeLee() {
        val h = Historial(
            desde = LUNES,
            mejorRacha = 5,
            dias = mapOf(
                LUNES to DiaUso(
                    ms = mapOf("app:a.b" to 123_400L, "grupo:Redes" to 400_000L),
                    aperturas = mapOf("app:a.b" to 3, "grupo:Redes" to 5),
                    agotados = setOf("grupo:Redes"),
                    choques = setOf("parte:youtube_shorts"),
                    pausas = 1,
                ),
                LUNES.plusDays(1) to DiaUso(),
            ),
        )
        assertEquals(h, Historial.desdeJson(h.aJson()))
    }

    @Test
    fun formatoNuevoTalCualSeGuarda() {
        val h = Historial(
            desde = LUNES,
            mejorRacha = 2,
            dias = mapOf(LUNES to DiaUso(ms = mapOf("app:a.b" to 1_500L), aperturas = mapOf("app:a.b" to 1))),
        )
        val o = JSONObject(h.aJson())
        assertEquals("2026-11-16", o.getString("desde"))
        assertEquals(2, o.getInt("mejor_racha"))
        val dia = o.getJSONObject("dias").getJSONObject("2026-11-16")
        assertEquals(1_500L, dia.getJSONObject("ms").getLong("app:a.b"))
        assertEquals(1, dia.getJSONObject("aperturas").getInt("app:a.b"))
        assertEquals(0, dia.getJSONArray("agotados").length())
        assertEquals(0, dia.getJSONArray("choques").length())
        assertEquals(0, dia.getInt("pausas"))
    }

    @Test
    fun totalDelDiaSeGuardaYSeLee() {
        val dia = DiaUso(ms = mapOf("sitio:youtube.com" to 10_000L, "parte:youtube_shorts" to 10_000L), total = 10_000L)
        val h = Historial(desde = LUNES, dias = mapOf(LUNES to dia, LUNES.minusDays(1) to DiaUso(ms = mapOf("app:a.b" to 5_000L))))
        val texto = h.aJson()
        assertEquals(h, Historial.desdeJson(texto))
        val dias = JSONObject(texto).getJSONObject("dias")
        assertEquals(10_000L, dias.getJSONObject("2026-11-16").getLong("total"))
        // Un día sin "total" (de antes) se guarda igual, sin él, y el gráfico usa la suma.
        assertFalse(dias.getJSONObject("2026-11-15").has("total"))
        val leido = Historial.desdeJson(texto)
        assertNull(leido.dia(LUNES.minusDays(1)).total)
        assertEquals(5_000L, leido.dia(LUNES.minusDays(1)).totalMs)
        assertEquals(10_000L, leido.dia(LUNES).totalMs)   // no 20 s: la parte y el sitio se vieron a la vez
    }

    @Test
    fun leeElFormatoViejo() {
        val viejo = """{"fecha": "2026-11-16", "ms": {"app:com.instagram.android": 125000, "sitio:x.com": 0}}"""
        assertEquals(
            Historial(desde = LUNES, dias = mapOf(LUNES to DiaUso(ms = mapOf("app:com.instagram.android" to 125_000L)))),
            Historial.desdeJson(viejo),
        )
    }

    @Test
    fun textoDanadoOVacio() {
        assertEquals(Historial(), Historial.desdeJson("{roto"))
        assertEquals(Historial(), Historial.desdeJson("""{"fecha": "ayer", "ms": {}}"""))
        assertEquals(Historial(), Historial.desdeJson(null))
        assertEquals(Historial(), Historial.desdeJson(""))
        // Días con fecha que no vale se descartan; valores negativos también.
        val raro = """{"desde": null, "mejor_racha": -3, "dias": {"ayer": {}, "2026-11-16": {"ms": {"a": -5}, "aperturas": {"a": 2}}}}"""
        assertEquals(
            Historial(dias = mapOf(LUNES to DiaUso(aperturas = mapOf("a" to 2)))),
            Historial.desdeJson(raro),
        )
    }

    // ---------- poda ----------

    @Test
    fun guardaCincuentaYSeisDias() {
        val hoy = LUNES.plusDays(100)
        val dias = (0L..70L).associate { hoy.minusDays(it) to DiaUso(ms = mapOf("a" to MIN)) }
        val h = Historial(desde = hoy.minusDays(70), dias = dias).alDia(hoy)
        assertEquals(DIAS_HISTORIAL, h.dias.size)
        assertEquals(hoy.minusDays(55), h.dias.keys.minOrNull())
        assertEquals(hoy.minusDays(70), h.desde)   // sin días malos borrados, no cambia
    }

    @Test
    fun unDiaMaloBorradoSigueCortandoLaRacha() {
        val hoy = LUNES.plusDays(100)
        val malo = hoy.minusDays(60)
        val h = Historial(desde = hoy.minusDays(90), dias = mapOf(malo to MALO)).alDia(hoy)
        assertTrue(h.dias.isEmpty())
        assertEquals(malo.plusDays(1), h.desde)
        assertEquals(60, h.racha(hoy))
    }

    @Test
    fun desdeSeFijaLaPrimeraVez() {
        assertEquals(LUNES, Historial().alDia(LUNES).desde)
        val conDatos = Historial(dias = mapOf(LUNES.minusDays(3) to DiaUso()))
        assertEquals(LUNES.minusDays(3), conDatos.alDia(LUNES).desde)
        assertEquals(LUNES.minusDays(9), Historial(desde = LUNES.minusDays(9)).alDia(LUNES).desde)
    }

    // ---------- rachas ----------

    @Test
    fun rachaCuentaDesdeElPrimerDia() {
        val h = Historial(desde = LUNES)
        assertEquals(1, h.racha(LUNES))   // hoy cuenta mientras no se acabe nada
        assertEquals(5, h.racha(LUNES.plusDays(4)))
        assertEquals(0, h.racha(LUNES.minusDays(1)))
        assertEquals(0, Historial().racha(LUNES))
    }

    @Test
    fun unDiaConLimitesAgotadosCortaLaRacha() {
        val h = Historial(desde = LUNES, dias = mapOf(LUNES.plusDays(2) to MALO))
        assertEquals(2, h.racha(LUNES.plusDays(1)))
        assertEquals(0, h.racha(LUNES.plusDays(2)))   // hoy se acabó algo
        assertEquals(2, h.racha(LUNES.plusDays(4)))   // jueves y viernes
        // Un choque (por ejemplo, con un límite de 0 minutos) no corta la racha.
        val choque = Historial(desde = LUNES, dias = mapOf(LUNES to DiaUso(choques = setOf("app:a.b"))))
        assertEquals(1, choque.racha(LUNES))
    }

    @Test
    fun mejorRachaSoloSube() {
        var h = Historial(desde = LUNES)
        h = h.conMejorRacha(LUNES.plusDays(6))
        assertEquals(7, h.mejorRacha)
        h = h.conDia(LUNES.plusDays(7), MALO).conMejorRacha(LUNES.plusDays(7))
        assertEquals(0, h.racha(LUNES.plusDays(7)))
        assertEquals(7, h.mejorRacha)
        assertEquals(7, h.conMejorRacha(LUNES.plusDays(9)).mejorRacha)   // la actual (2) no la supera
    }

    @Test
    fun registrarUsoActualizaLaMejorRacha() {
        val limite = Limite.simple(Objetivo.app("a.b"), minutos = 10)
        val h = Historial(desde = LUNES.minusDays(9))
        val c = registrarUso(h, emptyMap(), listOf(limite), setOf("app:a.b"), MIN, LUNES, 0L)
        assertEquals(10, c.historial.mejorRacha)
        val agotado = registrarUso(c.historial, c.vistos, listOf(limite), setOf("app:a.b"), 9 * MIN, LUNES, 1L)
        assertEquals(0, agotado.historial.racha(LUNES))
        assertEquals(10, agotado.historial.mejorRacha)
    }

    // ---------- choques y nombres ----------

    @Test
    fun choquesYRenombrar() {
        var h = Historial(desde = LUNES).conChoque(LUNES, "grupo:Redes")
        assertEquals(setOf("grupo:Redes"), h.dia(LUNES).choques)
        h = h.conDia(
            LUNES,
            h.dia(LUNES).copy(
                ms = mapOf("grupo:Redes" to 5 * MIN, "grupo:Social" to MIN),
                aperturas = mapOf("grupo:Redes" to 2),
                agotados = setOf("grupo:Redes"),
            ),
        )
        val renombrado = h.renombrado(LUNES, "grupo:Redes", "grupo:Social").dia(LUNES)
        assertEquals(mapOf("grupo:Social" to 6 * MIN), renombrado.ms)
        assertEquals(mapOf("grupo:Social" to 2), renombrado.aperturas)
        assertEquals(setOf("grupo:Social"), renombrado.agotados)
        assertEquals(setOf("grupo:Social"), renombrado.choques)
    }

    // ---------- tabla y gráfico ----------

    @Test
    fun promedioDeSieteDias() {
        val dias = (0L..9L).associate { LUNES.minusDays(it) to DiaUso(ms = mapOf("a" to 7 * MIN)) }
        assertEquals(7 * MIN, Historial(desde = LUNES.minusDays(30), dias = dias).promedioMs("a", LUNES))
        // Con historial desde hace 2 días, promedia esos 3 (no inventa días sin medir).
        val corto = Historial(desde = LUNES.minusDays(2), dias = mapOf(LUNES to DiaUso(ms = mapOf("a" to 9 * MIN))))
        assertEquals(3 * MIN, corto.promedioMs("a", LUNES))
        assertEquals(7, corto.ultimos(LUNES).size)
        assertEquals(LUNES, corto.ultimos(LUNES).last().first)
    }

    @Test
    fun filasDeLaTabla() {
        val redes = Limite(listOf(Objetivo.app("com.ig"), Objetivo.sitio("x.com")), "Redes", minutos = 30)
        val config = configCon(apps = listOf("com.tt"), sitios = listOf("y.com"), limites = listOf(redes))
        val h = Historial(
            desde = LUNES.minusDays(10),
            dias = mapOf(
                LUNES to DiaUso(
                    ms = mapOf("app:com.ig" to 2 * MIN, "grupo:Redes" to 2 * MIN, "app:viejo" to 9 * MIN),
                    aperturas = mapOf("app:com.ig" to 1, "grupo:Redes" to 1),
                ),
                LUNES.minusDays(3) to DiaUso(ms = mapOf("sitio:y.com" to 14 * MIN)),
                LUNES.minusDays(20) to DiaUso(ms = mapOf("app:com.tt" to MIN)),
            ),
        )
        assertEquals(
            listOf(
                FilaHistorial("app:com.ig", 2 * MIN, 2 * MIN / 7, 1),
                FilaHistorial("grupo:Redes", 2 * MIN, 2 * MIN / 7, 1),
                FilaHistorial("sitio:y.com", 0L, 2 * MIN, 0),
            ),
            filasHistorial(config, h, LUNES),
        )
    }

    @Test
    fun duracionesCortas() {
        assertEquals("0 min", duracionCorta(59_999L))
        assertEquals("25 min", duracionCorta(25 * MIN))
        assertEquals("2 h", duracionCorta(120 * MIN))
        assertEquals("1 h 05", duracionCorta(65 * MIN + 30_000L))
        assertEquals("0 min", duracionCorta(-5L))
    }

    @Test
    fun diaSinDatos() {
        val h = Historial(desde = LUNES)
        assertEquals(DiaUso(), h.dia(LUNES))
        assertFalse(h.dia(LUNES).rompeRacha)
        assertNull(h.dias[LUNES])
    }
}
