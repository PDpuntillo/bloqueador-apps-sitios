package com.bloqueador.android.dominio

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Pruebas del modelo de los límites: objetivos, formato guardado (viejo y nuevo) y qué cambios los aflojan.

class LimitesTest {

    private companion object {
        val IG_APP = Objetivo.app("com.instagram.android")
        val IG_WEB = Objetivo.sitio("instagram.com")
        val X_WEB = Objetivo.sitio("x.com")
        val INSTAGRAM = Limite.simple(IG_APP, minutos = 30)
        val YOUTUBE = Limite.simple(Objetivo.sitio("youtube.com"), minutos = 15)
        val REDES = Limite(listOf(IG_WEB, IG_APP), grupo = "Redes", minutos = 30, minutosFinde = 60, aperturas = 10).normalizado()
    }

    // ---------- objetivos ----------

    @Test
    fun clavesDeLosObjetivos() {
        assertEquals("app:com.instagram.android", IG_APP.clave)
        assertEquals(IG_APP, Objetivo.desdeClave("app:com.instagram.android"))
        assertEquals(Objetivo.app("com.UCMobile.intl"), Objetivo.desdeClave("app: com.UCMobile.intl "))   // mayúsculas intactas
        assertEquals(IG_WEB, Objetivo.desdeClave("sitio:https://www.Instagram.com"))
        assertEquals(Objetivo.sitio("reddit.com/r/popular"), Objetivo.desdeClave("sitio:Reddit.com/r/Popular/"))
        assertEquals(Objetivo(TipoObjetivo.PARTE, "youtube_shorts"), Objetivo.desdeClave("parte:youtube_shorts"))
        assertEquals("YouTube Shorts", Objetivo.desdeClave("parte:youtube_shorts")?.nombreVisible)
        assertTrue(IG_WEB.sitioEntero)
        assertFalse(Objetivo.sitio("reddit.com/r/popular").sitioEntero)
        listOf("", "app:", "app:a b", "sitio:no es", "parte:tiktok", "carpeta:x", "instagram.com").forEach {
            assertNull(it, Objetivo.desdeClave(it))
        }
    }

    // ---------- formato guardado ----------

    @Test
    fun formatoNuevoTalCualSeGuarda() {
        val o = JSONObject(Config(limites = listOf(REDES, INSTAGRAM)).aJson()).getJSONArray("limites")
        val redes = o.getJSONObject(0)
        assertEquals(listOf("app:com.instagram.android", "sitio:instagram.com"), redes.getJSONArray("objetivos").cadenas())
        assertEquals("Redes", redes.getString("grupo"))
        assertEquals(30, redes.getInt("minutos"))
        assertEquals(60, redes.getInt("minutos_finde"))
        assertEquals(10, redes.getInt("aperturas"))
        assertTrue(redes.has("aperturas_finde") && redes.isNull("aperturas_finde"))
        val simple = o.getJSONObject(1)
        assertTrue(simple.has("grupo") && simple.isNull("grupo"))
        assertTrue(simple.isNull("aperturas"))
    }

    @Test
    fun leeElFormatoNuevo() {
        val json = """{"limites": [
            {"objetivos": ["sitio:instagram.com", "app:com.instagram.android"], "grupo": " Redes ",
             "minutos": 30, "minutos_finde": 60, "aperturas": 10, "aperturas_finde": null},
            {"objetivos": ["parte:youtube_shorts"], "grupo": null, "minutos": 0, "minutos_finde": 20},
            {"objetivos": ["app:com.x"], "aperturas": 5}
        ]}"""
        assertEquals(
            listOf(
                REDES,
                Limite.simple(Objetivo.app("com.x"), aperturas = 5),
                Limite(listOf(Objetivo(TipoObjetivo.PARTE, "youtube_shorts")), minutos = 0, minutosFinde = 20),
            ),
            Config.desdeJson(json).limites,
        )
    }

    @Test
    fun descartaLimitesNoValidosYDejaElMasEstricto() {
        // Formato viejo: tipo, nombre y minutos (de 1 a 1439).
        val json = """{"limites": [
            {"tipo": "sitio", "nombre": "YouTube.com", "minutos": 30},
            {"tipo": "sitio", "nombre": "youtube.com", "minutos": 15},
            {"tipo": "app", "nombre": "com.UCMobile.intl", "minutos": 20},
            {"tipo": "app", "nombre": "com.x", "minutos": 0},
            {"tipo": "app", "nombre": "com.y", "minutos": 1440},
            {"tipo": "carpeta", "nombre": "z", "minutos": 10},
            {"tipo": "app", "minutos": 10}
        ]}"""
        assertEquals(
            listOf(Limite.simple(Objetivo.app("com.UCMobile.intl"), minutos = 20), YOUTUBE),
            Config.desdeJson(json).limites,
        )
    }

    @Test
    fun descartaLosNuevosQueNoValen() {
        val json = """{"limites": [
            {"objetivos": ["app:a.b", "app:c.d"], "minutos": 10},
            {"objetivos": ["app:a.b", "app:c.d"], "grupo": "  ", "minutos": 10},
            {"objetivos": [], "minutos": 10},
            {"objetivos": ["app:a.b"]},
            {"objetivos": ["app:a.b"], "minutos": 1440},
            {"objetivos": ["app:a.b"], "minutos": -1},
            {"objetivos": ["app:a.b"], "aperturas": 0},
            {"objetivos": ["app:a.b"], "aperturas": 1000},
            {"objetivos": ["app:a.b"], "minutos": "diez"},
            {"objetivos": ["carpeta:x"], "minutos": 10}
        ]}"""
        assertEquals(emptyList<Limite>(), Config.desdeJson(json).limites)
    }

    @Test
    fun repetidosSeUnenEnElMasEstricto() {
        val json = """{"limites": [
            {"objetivos": ["app:com.instagram.android", "x.com", "sitio:x.com"], "grupo": "Redes", "minutos": 30},
            {"objetivos": ["sitio:instagram.com", "app:com.instagram.android"], "grupo": "Redes",
             "minutos": 60, "minutos_finde": 20, "aperturas": 5},
            {"tipo": "app", "nombre": "com.instagram.android", "minutos": 45},
            {"objetivos": ["app:com.instagram.android"], "aperturas": 8}
        ]}"""
        assertEquals(
            listOf(
                Limite(listOf(IG_APP, IG_WEB, X_WEB), "Redes", minutos = 30, minutosFinde = 20, aperturas = 5).normalizado(),
                Limite.simple(IG_APP, minutos = 45, aperturas = 8),
            ),
            Config.desdeJson(json).limites,
        )
    }

    @Test
    fun simpleConUnSoloObjetivoValidoPierdeElNombre() {
        val json = """{"limites": [{"objetivos": ["app:a.b", "parte:tiktok"], "grupo": "G", "minutos": 10}]}"""
        assertEquals(listOf(Limite.simple(Objetivo.app("a.b"), minutos = 10)), Config.desdeJson(json).limites)
    }

    @Test
    fun clavesDeLosLimites() {
        assertEquals("app:com.instagram.android", INSTAGRAM.clave)
        assertEquals("grupo:Redes", REDES.clave)
        assertTrue(REDES.compartido)
        assertFalse(INSTAGRAM.compartido)
        assertTrue(REDES.distintoFinde)
        assertFalse(INSTAGRAM.distintoFinde)
        // El fin de semana igual que la semana se guarda como null.
        assertNull(Limite(listOf(IG_APP), minutos = 30, minutosFinde = 30).normalizado().minutosFinde)
    }

    @Test
    fun validez() {
        assertTrue(INSTAGRAM.valido)
        assertTrue(Limite.simple(IG_APP, minutos = 0).valido)
        assertTrue(Limite.simple(IG_APP, aperturas = 1).valido)
        assertFalse(Limite.simple(IG_APP).valido)                                   // sin ningún tope
        assertFalse(Limite(listOf(IG_APP), minutosFinde = 20).valido)               // ídem de lunes a viernes
        assertFalse(Limite(listOf(IG_APP, IG_WEB), minutos = 10).valido)            // compartido sin nombre
        assertFalse(Limite(listOf(IG_APP, IG_WEB), "x".repeat(41), minutos = 10).valido)
        assertFalse(Limite.simple(IG_APP, aperturas = 1000).valido)
        assertFalse(Limite(emptyList(), minutos = 10).valido)
    }

    @Test
    fun conTopeParaLaRacha() {
        assertTrue(INSTAGRAM.conTope)
        assertTrue(Limite.simple(IG_APP, aperturas = 3).conTope)
        assertFalse(Limite.simple(IG_APP, minutos = 0).conTope)
        assertTrue(Limite(listOf(IG_APP), minutos = 0, minutosFinde = 20).conTope)
        assertFalse(Limite.simple(IG_APP, minutos = 0, aperturas = 3).conTope)
    }

    // ---------- aflojar ----------

    @Test
    fun queAfloja() {
        assertTrue(afloja(INSTAGRAM, null))                                        // borrarlo
        assertTrue(afloja(INSTAGRAM, INSTAGRAM.copy(minutos = 31)))                // subir
        assertFalse(afloja(INSTAGRAM, INSTAGRAM.copy(minutos = 29)))               // bajar
        assertTrue(afloja(INSTAGRAM, INSTAGRAM.copy(minutos = null, aperturas = 50)))   // sin tope de tiempo
        assertFalse(afloja(INSTAGRAM, INSTAGRAM.copy(aperturas = 50)))             // agregar un tope
        assertTrue(afloja(INSTAGRAM, INSTAGRAM.copy(minutosFinde = 60)))           // subir el fin de semana
        assertFalse(afloja(INSTAGRAM, INSTAGRAM.copy(minutosFinde = 10)))
        assertTrue(afloja(REDES, REDES.copy(aperturas = 11)))
        assertTrue(afloja(REDES, REDES.copy(aperturasFinde = 12)))
        assertFalse(afloja(REDES, REDES.copy(aperturasFinde = 2)))
        // Sin valor de fin de semana es "igual que la semana": de 60 a 30 minutos, endurece.
        assertFalse(afloja(REDES, REDES.copy(minutosFinde = null)))
        assertTrue(afloja(INSTAGRAM, Limite.simple(Objetivo.app("otra.app"), minutos = 30)))   // otro objetivo
    }

    @Test
    fun objetivosYNombreDeUnCompartido() {
        val conX = REDES.copy(objetivos = REDES.objetivos + X_WEB).normalizado()
        assertFalse(afloja(REDES, conX))                                           // agregar objetivos
        assertTrue(afloja(conX, REDES))                                            // quitarlos
        assertFalse(afloja(REDES, REDES.copy(grupo = "Social")))                   // renombrar
        assertTrue(afloja(REDES, REDES.copy(grupo = "Social", minutos = 40)))
    }

    @Test
    fun describir() {
        assertEquals("30 min por día", INSTAGRAM.describir())
        assertEquals("Lun a Vie: 30 min y 10 aperturas · Sáb y Dom: 1 h y 10 aperturas", REDES.describir())
        assertEquals("Bloqueado todo el día", Limite.simple(IG_APP, minutos = 0).describir())
        assertEquals(
            "Lun a Vie: bloqueado todo el día · Sáb y Dom: 20 min",
            Limite(listOf(IG_APP), minutos = 0, minutosFinde = 20).describir(),
        )
        assertEquals("1 apertura por día", Limite.simple(IG_APP, aperturas = 1).describir())
    }

    private fun org.json.JSONArray.cadenas(): List<String> = (0 until length()).map { getString(it) }
}
