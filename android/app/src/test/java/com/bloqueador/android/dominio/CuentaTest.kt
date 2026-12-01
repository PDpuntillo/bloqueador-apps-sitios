package com.bloqueador.android.dominio

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

// Pruebas de la cuenta regresiva: formato, qué se muestra y cómo se guardan sus opciones.

class CuentaTest {

    private companion object {
        val LUNES: LocalDate = LocalDate.of(2026, 11, 16)
        val INSTAGRAM = Limite.simple(Objetivo.app("com.instagram.android"), minutos = 30)
        val YOUTUBE = Limite.simple(Objetivo.sitio("youtube.com"), minutos = 60)
        val REDES = Limite(
            listOf(Objetivo.app("com.twitter.android"), Objetivo.sitio("x.com")),
            grupo = "Redes",
            aperturas = 10,
        )
        const val MIN = 60_000L
    }

    private fun nombre(l: Limite): String = if (l.compartido) l.grupo.orEmpty() else l.objetivos.first().nombre

    @Test
    fun formatoDelTiempoQueQueda() {
        val casos = mapOf(
            1_499_000L to "24:59",
            1_499_200L to "25:00",   // redondea hacia arriba
            59_200L to "1:00",
            400L to "0:01",
            0L to "0:00",
            -3_000L to "0:00",
            3_600_000L to "1:00:00",
            3_723_000L to "1:02:03",
        )
        casos.forEach { (ms, texto) -> assertEquals("$ms ms", texto, textoRestante(ms)) }
    }

    @Test
    fun lineasYAviso() {
        val lineas = listOf(LineaCuenta("Instagram", 5 * MIN), LineaCuenta("youtube.com", 60 * MIN))
        assertEquals("Instagram   5:00\nyoutube.com   1:00:00", textoCuenta(lineas))
        assertTrue(enAviso(lineas))
        assertFalse(enAviso(lineas.drop(1)))
    }

    @Test
    fun restantesDescuentaLoPendienteYOrdena() {
        val uso = UsoHoy(LUNES, DiaUso(ms = mapOf(INSTAGRAM.clave to 20 * MIN)))
        val r = lineasCuenta(listOf(YOUTUBE, INSTAGRAM), uso, 2_000L, ::nombre)
        assertEquals(
            listOf(LineaCuenta("com.instagram.android", 10 * MIN - 2_000L), LineaCuenta("youtube.com", 60 * MIN - 2_000L)),
            r,
        )
        // Nunca baja de cero, y lo pendiente negativo no suma.
        assertEquals(0L, lineasCuenta(listOf(INSTAGRAM), uso, 11 * MIN, ::nombre).single().ms)
        assertEquals(10 * MIN, lineasCuenta(listOf(INSTAGRAM), uso, -5_000L, ::nombre).single().ms)
    }

    @Test
    fun soloAperturasMuestraCuantasVan() {
        val uso = UsoHoy(LUNES, DiaUso(ms = mapOf(INSTAGRAM.clave to 20 * MIN), aperturas = mapOf(REDES.clave to 3)))
        val lineas = lineasCuenta(listOf(REDES, INSTAGRAM), uso, 0L, ::nombre)
        assertEquals(listOf(LineaCuenta("com.instagram.android", 10 * MIN), LineaCuenta("Redes", abiertas = 3, tope = 10)), lineas)
        assertEquals("com.instagram.android   10:00\nRedes   3/10 aperturas", textoCuenta(lineas))
        assertFalse(enAviso(lineas))
        // Se pone roja en la última apertura.
        assertTrue(enAviso(listOf(LineaCuenta("Redes", abiertas = 10, tope = 10))))
    }

    @Test
    fun opcionesSeGuardanYSeLeen() {
        val config = Config(cuenta = AjustesCuenta(false, TamanoCuenta.GRANDE, PosicionCuenta.ABAJO_IZQ))
        assertEquals(config, Config.desdeJson(config.aJson()))
    }

    @Test
    fun opcionesNoValidasOViejasQuedanDeFabrica() {
        assertEquals(AjustesCuenta(true, TamanoCuenta.MEDIANO, PosicionCuenta.ARRIBA_DER), Config().cuenta)
        assertEquals(AjustesCuenta(), Config.desdeJson("""{"sitios": ["a.com"]}""").cuenta)
        assertEquals(
            AjustesCuenta(visible = false),
            Config.desdeJson("""{"cuenta": {"visible": false, "tamano": "enorme", "posicion": "centro"}}""").cuenta,
        )
        assertEquals(AjustesCuenta(), Config.desdeJson("""{"cuenta": "roto"}""").cuenta)
    }

    @Test
    fun posicionesSonLasCuatroEsquinas() {
        assertEquals(
            setOf(true to true, true to false, false to true, false to false),
            PosicionCuenta.entries.map { it.arriba to it.izquierda }.toSet(),
        )
    }
}
