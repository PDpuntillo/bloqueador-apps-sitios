package com.bloqueador.android.dominio

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Pruebas de las direcciones vistas en la barra del navegador: cómo se leen, con qué sitios y
// direcciones con ruta coinciden, y cómo se reconocen las partes (Shorts, Reels) en el navegador.

class DireccionesTest {

    // ---------- leer la barra de direcciones ----------

    @Test
    fun leeLasFormasDeLaBarra() {
        val esperada = Direccion("youtube.com", "/shorts/abc")
        listOf(
            "https://www.youtube.com/shorts/abc",
            "http://youtube.com/shorts/abc/",
            "youtube.com/shorts/abc",
            "YouTube.com/Shorts/ABC?feature=share",
            "youtube.com/shorts/abc#comentarios",
            "  youtube.com/shorts/abc  ",
            "‎youtube.com/shorts/abc‎",
            "youtube.com:443/shorts/abc",
        ).forEach { assertEquals(it, esperada, Direccion.leer(it)) }
        assertEquals(Direccion("m.youtube.com", "/shorts/abc"), Direccion.leer("m.youtube.com/shorts/abc"))
        // Solo el sitio, como muestran algunos navegadores, o la página principal.
        assertEquals(Direccion("youtube.com"), Direccion.leer("youtube.com"))
        assertEquals(Direccion("youtube.com"), Direccion.leer("https://www.youtube.com/"))
        assertEquals(Direccion("youtube.com"), Direccion.leer("youtube.com/?app=desktop"))
    }

    @Test
    fun loQueNoEsUnaDireccion() {
        listOf(null, "", "   ", "videos de gatos", "Buscar o escribir una dirección", "about:blank", "192.168.0.1/admin")
            .forEach { assertNull("texto: $it", Direccion.leer(it)) }
    }

    // ---------- sitios y direcciones con ruta ----------

    @Test
    fun sitioEnteroConSubdominios() {
        assertTrue(Direccion.leer("youtube.com/watch?v=1")!!.esDe("youtube.com"))
        assertTrue(Direccion.leer("m.youtube.com")!!.esDe("youtube.com"))
        assertTrue(Direccion.leer("https://www.youtube.com/shorts/x")!!.esDe("youtube.com"))
        assertTrue(Direccion.leer("www-youtube-com.translate.goog/shorts/x")!!.esDe("youtube.com"))
        assertFalse(Direccion.leer("notyoutube.com")!!.esDe("youtube.com"))
        assertFalse(Direccion.leer("youtube.com.ejemplo.net")!!.esDe("youtube.com"))
    }

    @Test
    fun direccionConRutaRespetaLosTramos() {
        val sitio = "reddit.com/r/popular"
        assertTrue(Direccion.leer("reddit.com/r/popular")!!.esDe(sitio))
        assertTrue(Direccion.leer("https://www.reddit.com/r/popular/")!!.esDe(sitio))
        assertTrue(Direccion.leer("old.reddit.com/r/popular/top/?t=day")!!.esDe(sitio))
        assertTrue(Direccion.leer("reddit.com/r/popular?feed=home")!!.esDe(sitio))
        assertTrue(Direccion.leer("reddit.com/r/popular#arriba")!!.esDe(sitio))
        assertTrue(Direccion.leer("REDDIT.com/R/Popular")!!.esDe(sitio))
        assertFalse(Direccion.leer("reddit.com/r/popularity")!!.esDe(sitio))
        assertFalse(Direccion.leer("reddit.com/r")!!.esDe(sitio))
        assertFalse(Direccion.leer("reddit.com")!!.esDe(sitio))
        assertFalse(Direccion.leer("noreddit.com/r/popular")!!.esDe(sitio))
        // El sitio entero incluye todas sus rutas.
        assertTrue(Direccion.leer("reddit.com/r/popular")!!.esDe("reddit.com"))
    }

    @Test
    fun normalizaLoEscrito() {
        assertEquals("youtube.com", normalizarSitio("https://www.YouTube.com/"))
        assertEquals("youtube.com", normalizarSitio("youtube.com/?app=desktop"))
        assertEquals("reddit.com/r/popular", normalizarSitio("https://www.Reddit.com/r/Popular/?feed=home"))
        assertEquals("reddit.com/r/popular", normalizarSitio("reddit.com//r/popular//"))
        assertEquals("m.facebook.com/reel", normalizarSitio("m.facebook.com/reel#x"))
        assertNull(normalizarSitio("reddit.com/r/mi sub"))
        assertNull(normalizarSitio("no es un sitio"))
        assertNull(normalizarSitio(""))
        // Las claves de los límites se normalizan igual.
        assertEquals(Objetivo.sitio("reddit.com/r/popular"), Objetivo.desdeClave("sitio:https://reddit.com/r/popular/?x=1"))
    }

    // ---------- partes en el navegador ----------

    @Test
    fun youtubeShortsEnElNavegador() {
        fun shorts(texto: String) = parteEnDireccion("youtube_shorts", Direccion.leer(texto)!!)
        assertTrue(shorts("https://www.youtube.com/shorts/abc123"))
        assertTrue(shorts("m.youtube.com/shorts/abc123?feature=share"))
        assertTrue(shorts("youtube.com/shorts"))
        assertFalse(shorts("youtube.com/shortsalgo"))
        assertFalse(shorts("youtube.com/watch?v=abc123"))
        assertFalse(shorts("youtube.com/@canal/shorts"))
        assertFalse(shorts("youtube.com"))
        assertFalse(shorts("vimeo.com/shorts/abc"))
    }

    @Test
    fun instagramReelsEnElNavegador() {
        fun reels(texto: String) = parteEnDireccion("instagram_reels", Direccion.leer(texto)!!)
        assertTrue(reels("instagram.com/reels/C1abc/"))
        assertTrue(reels("https://www.instagram.com/reel/C1abc/?igsh=x"))
        assertTrue(reels("instagram.com/reels"))
        assertTrue(reels("instagram.com/reel"))
        assertFalse(reels("instagram.com/reelsomething"))
        assertFalse(reels("instagram.com/reelz/abc"))
        assertFalse(reels("instagram.com/usuario/reels"))
        assertFalse(reels("instagram.com/p/C1abc"))
    }

    @Test
    fun facebookReelsEnElNavegador() {
        fun reels(texto: String) = parteEnDireccion("facebook_reels", Direccion.leer(texto)!!)
        assertTrue(reels("facebook.com/reel/123456"))
        assertTrue(reels("m.facebook.com/reel/123456"))
        assertTrue(reels("web.facebook.com/reels/"))
        assertTrue(reels("https://www.facebook.com/reel/123?mibextid=x"))
        assertFalse(reels("facebook.com/reelsomething"))
        assertFalse(reels("facebook.com/watch/?v=1"))
        assertFalse(reels("instagram.com/reel/123"))
    }

    @Test
    fun objetivosEnUnaDireccion() {
        val d = Direccion.leer("m.youtube.com/shorts/abc")!!
        assertTrue(Objetivo.parte("youtube_shorts").seVeEn(d))
        assertTrue(Objetivo.sitio("youtube.com").seVeEn(d))
        assertFalse(Objetivo.parte("instagram_reels").seVeEn(d))
        assertFalse(Objetivo.app("com.android.chrome").seVeEn(d))
    }
}
