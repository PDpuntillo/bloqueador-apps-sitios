package com.bloqueador.android.dominio

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

// Pruebas del detector de partes dentro de las apps (YouTube Shorts, Instagram Reels, Facebook
// Reels) con un árbol de vistas de mentira, y de la tabla de ids.

class PartesTest {

    private companion object {
        const val YOUTUBE = "com.google.android.youtube"
        const val INSTAGRAM = "com.instagram.android"
        const val FACEBOOK = "com.facebook.katana"
        val TODAS = PARTES.keys
    }

    /** Un árbol de mentira: los nodos de cada id y los de cada texto. Anota qué se preguntó. */
    private class ArbolFalso(
        val porIds: Map<String, List<NodoVista>> = emptyMap(),
        val porTextos: Map<String, List<NodoVista>> = emptyMap(),
    ) : ArbolVistas {
        val preguntas = mutableListOf<String>()

        override fun porId(id: String): List<NodoVista> {
            preguntas += id
            return porIds[id].orEmpty()
        }

        override fun porTexto(texto: String): List<NodoVista> {
            preguntas += "texto:$texto"
            return porTextos[texto].orEmpty()
        }
    }

    private val visible = NodoVista(visible = true)

    @Test
    fun youtubeShortsPorId() {
        val arbol = ArbolFalso(porIds = mapOf("$YOUTUBE:id/reel_watch_player" to listOf(visible)))
        assertEquals(setOf("youtube_shorts"), partesEnPantalla(YOUTUBE, TODAS, arbol))
    }

    @Test
    fun instagramReelsPorId() {
        val arbol = ArbolFalso(porIds = mapOf("$INSTAGRAM:id/clips_viewer_view_pager" to listOf(visible)))
        assertEquals(setOf("instagram_reels"), partesEnPantalla(INSTAGRAM, TODAS, arbol))
    }

    @Test
    fun unaVistaQueNoSeVeNoCuenta() {
        // Por ejemplo, la pestaña de Shorts que quedó cargada detrás de otra.
        val arbol = ArbolFalso(porIds = mapOf("$YOUTUBE:id/reel_recycler" to listOf(NodoVista(visible = false))))
        assertEquals(emptySet<String>(), partesEnPantalla(YOUTUBE, TODAS, arbol))
    }

    @Test
    fun sinLaParteNoHayNada() {
        val arbol = ArbolFalso()
        assertEquals(emptySet<String>(), partesEnPantalla(YOUTUBE, TODAS, arbol))
        // Preguntó por los ids de Shorts y nada más (ni por texto).
        assertEquals(PARTES_EN_APPS.getValue("youtube_shorts").ids.map { "$YOUTUBE:id/$it" }, arbol.preguntas)
    }

    @Test
    fun dejaDeBuscarAlEncontrarla() {
        val primero = PARTES_EN_APPS.getValue("youtube_shorts").ids.first()
        val arbol = ArbolFalso(porIds = mapOf("$YOUTUBE:id/$primero" to listOf(visible)))
        assertEquals(setOf("youtube_shorts"), partesEnPantalla(YOUTUBE, TODAS, arbol))
        assertEquals(listOf("$YOUTUBE:id/$primero"), arbol.preguntas)
    }

    @Test
    fun soloLasPartesBuscadasYDeEsaApp() {
        val arbol = ArbolFalso(porIds = mapOf("$YOUTUBE:id/reel_recycler" to listOf(visible)))
        // Shorts no se busca: no se pregunta nada al árbol.
        assertEquals(emptySet<String>(), partesEnPantalla(YOUTUBE, listOf("instagram_reels"), arbol))
        assertTrue(arbol.preguntas.isEmpty())
        // Los ids de YouTube no valen en otra app.
        assertEquals(emptySet<String>(), partesEnPantalla(INSTAGRAM, listOf("youtube_shorts"), arbol))
        assertTrue(arbol.preguntas.isEmpty())
    }

    @Test
    fun facebookReelsPorLaPestanaSeleccionada() {
        val pestana = NodoVista(visible = true, seleccionado = true, descripcion = "Reels, pestaña 2 de 6")
        assertEquals(setOf("facebook_reels"), partesEnPantalla(FACEBOOK, TODAS, ArbolFalso(porTextos = mapOf("Reels" to listOf(pestana)))))
        // La pestaña sin seleccionar, oculta, o un texto que solo menciona Reels no cuentan.
        listOf(
            pestana.copy(seleccionado = false),
            pestana.copy(visible = false),
            NodoVista(visible = true, seleccionado = true, descripcion = null),
            NodoVista(visible = true, seleccionado = true, descripcion = "Inicio"),
        ).forEach { n ->
            assertEquals(n.toString(), emptySet<String>(), partesEnPantalla(FACEBOOK, TODAS, ArbolFalso(porTextos = mapOf("Reels" to listOf(n)))))
        }
        // Mayúsculas aparte.
        val minusculas = pestana.copy(descripcion = "reels")
        assertEquals(setOf("facebook_reels"), partesEnPantalla(FACEBOOK, TODAS, ArbolFalso(porTextos = mapOf("Reels" to listOf(minusculas)))))
    }

    @Test
    fun facebookReelsPorId() {
        val arbol = ArbolFalso(porIds = mapOf("$FACEBOOK:id/reels_viewer_container" to listOf(visible)))
        assertEquals(setOf("facebook_reels"), partesEnPantalla(FACEBOOK, TODAS, arbol))
        // Con el id ya está: no hace falta buscar la pestaña.
        assertTrue(arbol.preguntas.none { it.startsWith("texto:") })
    }

    @Test
    fun idsCompletos() {
        assertEquals("$YOUTUBE:id/reel_recycler", idCompleto(YOUTUBE, "reel_recycler"))
        assertEquals("com.otra.app:id/vista", idCompleto(YOUTUBE, "com.otra.app:id/vista"))
    }

    @Test
    fun laTablaCubreTodasLasPartes() {
        assertEquals(PARTES.keys, PARTES_EN_APPS.keys)
        assertEquals(PARTES.keys, DIRECCIONES_DE_PARTES.keys)
        assertEquals(setOf(YOUTUBE, INSTAGRAM, FACEBOOK), PAQUETES_CON_PARTES)
        assertTrue(PARTES_EN_APPS.values.all { it.ids.isNotEmpty() || it.pestanas.isNotEmpty() })
        assertEquals(listOf("youtube_shorts"), partesDeApp(YOUTUBE, TODAS))
        assertEquals(emptyList<String>(), partesDeApp("com.android.chrome", TODAS))
    }
}
