package com.bloqueador.android.dominio

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneOffset

// Pruebas de la pausa consciente: la frase, sus ajustes y la regla para aflojarlos, qué se puede
// pausar, cómo se guardan las pausas en curso y qué deja de bloquear una pausa.

class PausaTest {

    private companion object {
        val UTC: ZoneOffset = ZoneOffset.UTC
        val LUNES: LocalDate = LocalDate.of(2026, 11, 16)
        val DIEZ: LocalDateTime = LUNES.atTime(10, 0)
        val IG = Objetivo.app("com.instagram.android")
        val X = Objetivo.sitio("x.com")
        val SHORTS = Objetivo.parte("youtube_shorts")
        val TT = Objetivo.app("com.zhiliaoapp.musically")
        const val MIN = 60_000L

        val TRABAJO = Perfil("Trabajo", Listas(sitios = listOf("x.com"), apps = listOf(IG.nombre), partes = listOf("youtube_shorts")))
        val SESION = Perfil("Sesión", Listas(apps = listOf(TT.nombre, IG.nombre)))

        /** Un horario de "Trabajo" de 9 a 12 los lunes; [extra] agrega lo demás. */
        fun config(extra: (Config) -> Config = { it }): Config =
            extra(Config(perfiles = listOf(Perfil(PERFIL_PRINCIPAL), TRABAJO, SESION), horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Trabajo"))))
    }

    private fun sePuede(o: Objetivo, cfg: Config, hoy: UsoHoy = UsoHoy(LUNES), ahora: LocalDateTime = DIEZ): Boolean =
        sePuedePausar(o, cfg, cfg.estado(ahora, UTC), hoy)

    // ---------- la frase ----------

    @Test
    fun laFraseSinMayusculasNiTildesNiEspaciosDeMas() {
        assertTrue(esLaFrase(FRASE_PAUSA))
        assertTrue(esLaFrase("elijo usar esto ahora a proposito"))
        assertTrue(esLaFrase("  ELIJO   usar esto\tahora a PROPÓSITO "))
        assertFalse(esLaFrase("Elijo usar esto ahora"))
        assertFalse(esLaFrase("Elijo usar esto ahora a propósito."))
        assertFalse(esLaFrase(""))
        assertEquals("elijo usar esto ahora a proposito", normalizarFrase(FRASE_PAUSA))
        assertEquals("canon nino", normalizarFrase("Cañón  NIÑO"))
    }

    // ---------- ajustes ----------

    @Test
    fun ajustesSeGuardanYSeLeen() {
        val a = AjustesPausa(activa = false, porDia = 10, minutos = 15)
        assertEquals(a, AjustesPausa.desdeJson(JSONObject(a.aJson().toString())))
        assertEquals(AjustesPausa(true, 3, 5), AjustesPausa.desdeJson(null))
        assertEquals(AjustesPausa(), Config.desdeJson("""{"sitios": ["a.com"]}""").pausa)
        // Fuera de rango: de fábrica.
        assertEquals(
            AjustesPausa(activa = false),
            AjustesPausa.desdeJson(JSONObject("""{"activa": false, "por_dia": 11, "minutos": 0}""")),
        )
    }

    @Test
    fun subirOActivarEsAflojar() {
        val base = AjustesPausa(activa = true, porDia = 3, minutos = 5)
        assertTrue(aflojaPausa(base, base.copy(porDia = 4)))
        assertTrue(aflojaPausa(base, base.copy(minutos = 6)))
        assertTrue(aflojaPausa(base.copy(activa = false), base))
        assertFalse(aflojaPausa(base, base.copy(porDia = 2, minutos = 1)))
        assertFalse(aflojaPausa(base, base.copy(activa = false)))
        assertFalse(aflojaPausa(base, base))
    }

    @Test
    fun aflojarSoloSinBloqueoYSiHoyNoChocasteConNada() {
        val base = AjustesPausa(porDia = 3)
        val mas = base.copy(porDia = 5)
        val limpio = UsoHoy(LUNES)
        assertTrue(sePuedeCambiarPausa(base, mas, bloqueoActivo = false, hoy = limpio))
        assertFalse(sePuedeCambiarPausa(base, mas, bloqueoActivo = true, hoy = limpio))
        // Hoy se acabó un límite, uno bloqueó algo, usaste una pausa o hay una en curso: no.
        for (chocado in listOf(
            UsoHoy(LUNES, DiaUso(agotados = setOf("app:a"))),
            UsoHoy(LUNES, DiaUso(choques = setOf("app:a"))),
            UsoHoy(LUNES, DiaUso(pausas = 1)),
            UsoHoy(LUNES, pausados = setOf("app:a")),
        )) {
            assertTrue(chocasteHoy(chocado))
            assertFalse(sePuedeCambiarPausa(base, mas, bloqueoActivo = false, hoy = chocado))
            assertFalse(sePuedeCambiarPausa(base.copy(activa = false), base, bloqueoActivo = false, hoy = chocado))
        }
        // Un límite de 0 minutos que no bloqueó nada no cuenta (no está en agotados ni en choques).
        assertFalse(chocasteHoy(UsoHoy(LUNES)))
        // Endurecer, siempre.
        val chocado = UsoHoy(LUNES, DiaUso(pausas = 3, choques = setOf("app:a")))
        assertTrue(sePuedeCambiarPausa(base, base.copy(porDia = 1), bloqueoActivo = true, hoy = chocado))
        assertTrue(sePuedeCambiarPausa(base, base.copy(activa = false), bloqueoActivo = true, hoy = chocado))
    }

    // ---------- qué se puede pausar ----------

    @Test
    fun loDeUnHorarioSePuedePausar() {
        val cfg = config()
        assertTrue(sePuede(IG, cfg))
        assertTrue(sePuede(X, cfg))
        assertTrue(sePuede(SHORTS, cfg))
        // Lo que no está bloqueado, no.
        assertFalse(sePuede(TT, cfg))
        assertFalse(sePuede(IG, cfg, ahora = LUNES.atTime(13, 0)))
    }

    @Test
    fun loDeLaSesionSePuedePausar() {
        val conSesion = config { it.copy(sesionFin = DIEZ.plusHours(1).toInstant(UTC), sesionPerfil = "Sesión") }
        // Solo lo bloquea la sesión: sí.
        assertTrue(sePuede(TT, conSesion))
        // Lo bloquean el horario y además la sesión: también.
        assertTrue(sePuede(IG, conSesion))
        // Lo que solo bloquea el horario, sí.
        assertTrue(sePuede(X, conSesion))
        // Con las mismas reglas: hacen falta pausas.
        assertFalse(sePuede(TT, conSesion, UsoHoy(LUNES, DiaUso(pausas = 3))))
        assertFalse(sePuede(TT, conSesion.copy(pausa = AjustesPausa(activa = false))))
        // Terminada la sesión, ya no está bloqueado: no hay nada que pausar.
        assertFalse(sePuede(TT, conSesion, ahora = DIEZ.plusHours(1)))
    }

    @Test
    fun loDelEnfoqueDelPomodoroNoSePausa() {
        val enEnfoque = config { it.copy(pomodoro = Pomodoro(DIEZ.minusMinutes(5).toInstant(UTC), perfil = "Trabajo")) }
        assertFalse(sePuede(X, enEnfoque))
        // En el descanso del Pomodoro manda el horario: sí.
        assertTrue(sePuede(X, enEnfoque, ahora = DIEZ.plusMinutes(22)))
        // Solo el enfoque (sin horario), aunque además lo bloquee un límite: no.
        val soloEnfoque = Config(
            perfiles = listOf(Perfil(PERFIL_PRINCIPAL), TRABAJO),
            pomodoro = Pomodoro(DIEZ.minusMinutes(5).toInstant(UTC), perfil = "Trabajo"),
            limites = listOf(Limite.simple(X, minutos = 0)),
        )
        assertFalse(sePuede(X, soloEnfoque))
        assertFalse(sePuede(IG, soloEnfoque))
        assertEquals(emptyList<Objetivo>(), objetivosAPausar(X, soloEnfoque, soloEnfoque.estado(DIEZ, UTC), UsoHoy(LUNES)))
        // En el descanso queda solo el límite: sí.
        assertTrue(sePuede(X, soloEnfoque, ahora = DIEZ.plusMinutes(22)))
    }

    @Test
    fun loDeLaSesionYElEnfoqueALaVezNoSePausa() {
        // La sesión con "Sesión" (TikTok e Instagram) y el enfoque con "Trabajo" (x.com, Instagram, Shorts).
        val ambos = config {
            it.copy(
                sesionFin = DIEZ.plusHours(1).toInstant(UTC),
                sesionPerfil = "Sesión",
                pomodoro = Pomodoro(DIEZ.minusMinutes(5).toInstant(UTC), perfil = "Trabajo"),
            )
        }
        assertTrue(sePuede(TT, ambos))    // solo la sesión
        assertFalse(sePuede(IG, ambos))   // la sesión y el enfoque
        assertFalse(sePuede(X, ambos))    // el horario y el enfoque
        // La sesión y el enfoque con el mismo perfil: lo de ese perfil, no.
        val mismoPerfil = config {
            it.copy(
                sesionFin = DIEZ.plusHours(1).toInstant(UTC),
                sesionPerfil = "Sesión",
                pomodoro = Pomodoro(DIEZ.minusMinutes(5).toInstant(UTC), perfil = "Sesión"),
            )
        }
        assertFalse(sePuede(TT, mismoPerfil))
        assertFalse(sePuede(IG, mismoPerfil))
        assertTrue(sePuede(X, mismoPerfil))   // solo el horario
    }

    @Test
    fun unaPausaSigueSiDespuesEmpiezaUnaSesion() {
        // A las 10:00 se pausa x.com (lo bloquea el horario de "Trabajo").
        val cfg = config()
        assertTrue(sePuede(X, cfg))
        val pausados = setOf(X.clave)
        // A las 10:05 empieza una sesión con "Trabajo" (que también tiene x.com) hasta las 11:05.
        val conSesion = cfg.conSesion(DIEZ.plusMinutes(65).toInstant(UTC), "Trabajo", DIEZ.plusMinutes(5).toInstant(UTC))
        val durante = conSesion.estado(DIEZ.plusMinutes(6), UTC)
        assertTrue(MOTIVO_SESION in durante.perfiles.getValue("Trabajo"))
        val bloqueadas = durante.bloqueadas(pausados)
        assertFalse(bloqueadas.contiene(X))
        assertFalse("x.com" in bloqueadas.sitiosEnteros)   // la VPN tampoco lo bloquea
        assertTrue(bloqueadas.contiene(IG))                 // lo demás, sí
        // Ya pausado: no hace falta otra pausa.
        assertFalse(sePuede(X, conSesion, UsoHoy(LUNES, pausados = pausados), DIEZ.plusMinutes(6)))
        // Lo mismo con una sesión sola, sin horario (de 12:15 a 13:00; la pausa empezó antes).
        val otraSesion = Config(
            perfiles = listOf(Perfil(PERFIL_PRINCIPAL), TRABAJO),
            sesionFin = LUNES.atTime(13, 0).toInstant(UTC),
            sesionPerfil = "Trabajo",
        )
        assertFalse(otraSesion.estado(LUNES.atTime(12, 30), UTC).bloqueadas(pausados).contiene(X))
        // Pero si empieza un enfoque del Pomodoro con x.com, vuelve a bloquearse.
        val conEnfoque = conSesion.copy(pomodoro = Pomodoro(DIEZ.plusMinutes(5).toInstant(UTC), perfil = "Trabajo"))
        val enEnfoque = conEnfoque.estado(DIEZ.plusMinutes(6), UTC).bloqueadas(pausados)
        assertTrue(enEnfoque.contiene(X))
        assertTrue("x.com" in enEnfoque.sitiosEnteros)
    }

    @Test
    fun loDeUnLimiteSePuedePausar() {
        val prohibido = Limite.simple(TT, minutos = 0)
        val tiktok = Limite.simple(Objetivo.app("com.b"), minutos = 30)
        val cfg = Config(limites = listOf(prohibido, tiktok))
        assertTrue(sePuede(TT, cfg))   // 0 minutos hoy
        assertFalse(sePuede(Objetivo.app("com.b"), cfg))   // todavía le queda
        val agotado = UsoHoy(LUNES, DiaUso(ms = mapOf(tiktok.clave to 30 * MIN)))
        assertTrue(sePuede(Objetivo.app("com.b"), cfg, agotado))
        // Si además lo bloquea la sesión, también.
        val conSesion = Config(perfiles = listOf(SESION), sesionFin = DIEZ.plusHours(1).toInstant(UTC), limites = listOf(prohibido))
        assertTrue(sePuede(TT, conSesion))
    }

    @Test
    fun hacenFaltaPausasYQueEsteActiva() {
        val cfg = config()
        assertFalse(sePuede(IG, cfg.copy(pausa = AjustesPausa(activa = false))))
        val tresUsadas = UsoHoy(LUNES, DiaUso(pausas = 3))
        assertFalse(sePuede(IG, cfg, tresUsadas))
        assertTrue(sePuede(IG, cfg.copy(pausa = AjustesPausa(porDia = 4)), tresUsadas))
        assertEquals(1, pausasQuedan(AjustesPausa(porDia = 4), tresUsadas))
        assertEquals(0, pausasQuedan(AjustesPausa(porDia = 2), tresUsadas))
        // Ya pausado: no hace falta otra.
        assertFalse(sePuede(IG, cfg, UsoHoy(LUNES, pausados = setOf(IG.clave))))
    }

    // ---------- pausas en curso ----------

    @Test
    fun pausarCuentaYSeGuarda() {
        val h = Historial(desde = LUNES).conPausa(LUNES, IG.clave, 1_000_000L)
        assertEquals(1, h.dia(LUNES).pausas)
        assertEquals(mapOf(IG.clave to 1_000_000L), h.pausasActivas)
        val dos = h.conPausa(LUNES, X.clave, 2_000_000L)
        assertEquals(2, dos.dia(LUNES).pausas)
        // Ida y vuelta, con el formato: clave -> fin en ms.
        val texto = dos.aJson()
        assertEquals(dos, Historial.desdeJson(texto))
        val o = JSONObject(texto).getJSONObject("pausas_activas")
        assertEquals(1_000_000L, o.getLong(IG.clave))
        assertEquals(2_000_000L, o.getLong(X.clave))
        // El formato viejo, sin pausas; sin pausas se escribe {}.
        assertEquals(emptyMap<String, Long>(), Historial.desdeJson("""{"desde": "2026-11-16", "dias": {}}""").pausasActivas)
        assertEquals(0, JSONObject(Historial(desde = LUNES).aJson()).getJSONObject("pausas_activas").length())
    }

    @Test
    fun pausarLoDeUnLimiteLoDejaChocado() {
        // Así no se puede pausar algo y después borrar su límite.
        val ig = Limite.simple(IG, minutos = 0)
        val redes = Limite(listOf(IG, X), grupo = "Redes", minutos = 30).normalizado()
        val cfg = Config(limites = listOf(ig, redes))
        val hoy = UsoHoy(LUNES)
        assertEquals(listOf(ig), limitesQueBloquean(IG, cfg, hoy))
        val agotado = UsoHoy(LUNES, DiaUso(ms = mapOf(redes.clave to 30 * MIN)))
        assertEquals(setOf(ig, redes), limitesQueBloquean(IG, cfg, agotado).toSet())
        val h = Historial(desde = LUNES).conPausa(LUNES, IG.clave, 1_000L, limitesQueBloquean(IG, cfg, agotado).map { it.clave })
        assertEquals(setOf(ig.clave, redes.clave), h.dia(LUNES).choques)
        assertFalse(sePuedeAflojar(ig, false, UsoHoy(LUNES, h.dia(LUNES))))
        assertFalse(sePuedeCambiar(redes, null, false, UsoHoy(LUNES, h.dia(LUNES))))
    }

    @Test
    fun lasPausasVencidasSeBorran() {
        val h = Historial(desde = LUNES, pausasActivas = mapOf(IG.clave to 1_000L, X.clave to 5_000L))
        assertEquals(setOf(IG.clave, X.clave), h.pausados(999L))
        assertEquals(setOf(X.clave), h.pausados(1_000L))   // termina justo a esa hora
        assertEquals(emptySet<String>(), h.pausados(5_000L))
        assertEquals(mapOf(X.clave to 5_000L), h.sinPausasVencidas(1_000L).pausasActivas)
        assertTrue(h === h.sinPausasVencidas(500L))
    }

    @Test
    fun unaPausaLiberaSoloEseObjetivoDeLosLimites() {
        val redes = Limite(listOf(IG, X), grupo = "Redes", minutos = 0).normalizado()
        val cfg = Config(limites = listOf(redes, Limite.simple(SHORTS, minutos = 0)))
        val hoy = UsoHoy(LUNES, pausados = setOf(IG.clave))
        assertFalse(hoy.bloquea(redes, IG))
        assertTrue(hoy.bloquea(redes, X))   // en un compartido, la pausa libera solo ese objetivo
        assertNull(tapadoALaVista(cfg, Listas.VACIAS, null, emptySet(), hoy))
        assertEquals(Tapado(X, redes), tapadoALaVista(cfg, Listas.VACIAS, Direccion.leer("x.com"), emptySet(), hoy))
        val shortsPausado = UsoHoy(LUNES, pausados = setOf(SHORTS.clave))
        assertNull(tapadoALaVista(cfg, Listas.VACIAS, Direccion.leer("youtube.com/shorts/1"), emptySet(), shortsPausado))
        assertEquals(emptySet<String>(), partesBloqueadas(cfg, Listas.VACIAS, shortsPausado))
        assertEquals(setOf("youtube_shorts"), partesBloqueadas(cfg, Listas.VACIAS, hoy))
        assertFalse(hayQueMirarNavegador(Config(limites = listOf(Limite.simple(SHORTS, minutos = 0))), Listas.VACIAS, shortsPausado))
    }

    @Test
    fun loPausadoSeMideYSumaAlLimite() {
        val ig = Limite.simple(IG, minutos = 10)
        val h = Historial(desde = LUNES, dias = mapOf(LUNES to DiaUso(ms = mapOf(ig.clave to 10 * MIN))))
        // Agotado y sin pausa: lo que tapa no suma.
        val sinPausa = registrarUso(h, emptyMap(), listOf(ig), setOf(IG.clave), 3_000L, LUNES, 1_000_000L)
        assertEquals(10 * MIN, sinPausa.historial.dia(LUNES).usadosMs(ig.clave))
        // Pausado: se usa, así que suma (al objetivo, al límite y al total).
        val conPausa = registrarUso(h, emptyMap(), listOf(ig), setOf(IG.clave), 3_000L, LUNES, 1_000_000L, setOf(IG.clave))
        assertEquals(10 * MIN + 3_000L, conPausa.historial.dia(LUNES).usadosMs(ig.clave))
        // Pero el límite agotado no cuenta la apertura.
        assertEquals(0, conPausa.historial.dia(LUNES).abiertas(ig.clave))
    }

    @Test
    fun unCompartidoAgotadoSigueAgotadoDuranteLaPausa() {
        // Redes: 3 aperturas, todas usadas y hace más de un minuto: agotado, tapa Instagram y x.com.
        val redes = Limite(listOf(IG, X), grupo = "Redes", aperturas = 3).normalizado()
        val h = Historial(desde = LUNES, dias = mapOf(LUNES to DiaUso(aperturas = mapOf(redes.clave to 3))))
        val pausados = setOf(IG.clave)
        var vistos = emptyMap<String, Long>()
        var historial = h
        var reloj = 1_000_000L
        // Se usa Instagram (pausado) un buen rato.
        repeat(40) {
            reloj += 3_000L
            val c = registrarUso(historial, vistos, listOf(redes), setOf(IG.clave), 3_000L, LUNES, reloj, pausados)
            historial = c.historial
            vistos = c.vistos
        }
        val dia = historial.dia(LUNES)
        assertEquals(120_000L, dia.usadosMs(redes.clave))   // el tiempo suma al grupo...
        assertEquals(3, dia.abiertas(redes.clave))          // ...pero no las aperturas
        assertFalse(redes.clave in vistos)                  // ni se renueva la gracia de 60 s
        // Así el grupo sigue agotado y x.com sigue tapado; Instagram no, por la pausa.
        val hoy = UsoHoy(LUNES, dia, vistos, reloj, pausados)
        assertTrue(hoy.agotado(redes))
        assertTrue(hoy.bloquea(redes, X))
        assertFalse(hoy.bloquea(redes, IG))
    }

    // ---------- la pausa de todo un servicio ----------

    private val igWeb = Objetivo.sitio("instagram.com")
    private val igCdn = Objetivo.sitio("cdninstagram.com")

    @Test
    fun losObjetivosDeUnMismoServicio() {
        val candidatos = listOf(IG, igWeb, igCdn, Objetivo.sitio("m.instagram.com"), X, TT, SHORTS, Objetivo.sitio("instagram.com/reels"))
        assertEquals(listOf(igWeb, igCdn, Objetivo.sitio("m.instagram.com")), objetivosDelMismoServicio(IG, candidatos))
        assertEquals(listOf(IG, igCdn, Objetivo.sitio("m.instagram.com")), objetivosDelMismoServicio(igWeb, candidatos))
        // Un subdominio también es del servicio: mobile.twitter.com es de X / Twitter.
        val tw = Objetivo.sitio("mobile.twitter.com")
        assertEquals("X / Twitter", servicioDe(tw)?.nombre)
        assertEquals(listOf(X), objetivosDelMismoServicio(tw, candidatos))
        // Un sitio con ruta no arrastra a su servicio (ni lo arrastran); las partes tampoco.
        assertNull(servicioDe(Objetivo.sitio("x.com/home")))
        assertEquals(emptyList<Objetivo>(), objetivosDelMismoServicio(Objetivo.sitio("instagram.com/reels"), candidatos))
        assertEquals(emptyList<Objetivo>(), objetivosDelMismoServicio(SHORTS, candidatos))
        // Lo que no es de ningún servicio, ni un dominio que solo termina igual.
        assertNull(servicioDe(Objetivo.sitio("noinstagram.com")))
        assertEquals(emptyList<Objetivo>(), objetivosDelMismoServicio(Objetivo.app("com.otra"), candidatos))
    }

    @Test
    fun pausarLaAppPausaTambienSusSitiosBloqueados() {
        val redes = Perfil("Redes", Listas(sitios = listOf("cdninstagram.com", "instagram.com", "x.com"), apps = listOf(IG.nombre)))
        val cfg = Config(perfiles = listOf(Perfil(PERFIL_PRINCIPAL), redes), horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Redes")))
        val estado = cfg.estado(DIEZ, UTC)
        val hoy = UsoHoy(LUNES)
        assertEquals(listOf(IG, igCdn, igWeb), objetivosAPausar(IG, cfg, estado, hoy))
        assertEquals(listOf(igCdn, IG, igWeb), objetivosAPausar(igCdn, cfg, estado, hoy))
        assertEquals("Instagram", servicioDePausa(objetivosAPausar(IG, cfg, estado, hoy)))
        // Lo de otro servicio, no; y lo que no es de un servicio va solo.
        assertEquals(listOf(X), objetivosAPausar(X, cfg, estado, hoy))
        assertNull(servicioDePausa(listOf(X)))
        // Lo ya pausado no se agrega; lo que no se puede pausar devuelve vacío.
        assertEquals(listOf(IG, igCdn), objetivosAPausar(IG, cfg, estado, UsoHoy(LUNES, pausados = setOf(igWeb.clave))))
        assertEquals(emptyList<Objetivo>(), objetivosAPausar(IG, cfg, estado, UsoHoy(LUNES, DiaUso(pausas = 3))))
        // Fuera del horario no hay nada bloqueado.
        assertEquals(emptyList<Objetivo>(), objetivosAPausar(IG, cfg, cfg.estado(LUNES.atTime(13, 0), UTC), hoy))
    }

    /**
     * Instagram (la app) lo bloquea un horario; instagram.com, el horario y además lo que se pase
     * en [cambio] (la sesión o el enfoque del Pomodoro con el perfil "Otro"); cdninstagram.com, un
     * límite de 0 minutos.
     */
    private fun configServicio(cambio: (Config) -> Config): Config {
        val horario = Perfil("Horario", Listas(apps = listOf(IG.nombre), sitios = listOf("instagram.com")))
        val otro = Perfil("Otro", Listas(sitios = listOf("instagram.com")))
        return cambio(
            Config(
                perfiles = listOf(Perfil(PERFIL_PRINCIPAL), horario, otro),
                horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Horario")),
                limites = listOf(Limite.simple(igCdn, minutos = 0)),
            )
        )
    }

    @Test
    fun loDelServicioQueBloqueaLaSesionTambienSePausa() {
        val cfg = configServicio { it.copy(sesionFin = DIEZ.plusHours(1).toInstant(UTC), sesionPerfil = "Otro") }
        val estado = cfg.estado(DIEZ, UTC)
        val hoy = UsoHoy(LUNES)
        val objetivos = objetivosAPausar(IG, cfg, estado, hoy)
        assertEquals(listOf(IG, igCdn, igWeb), objetivos)
        // El límite que bloqueaba cdninstagram.com queda chocado; es una sola pausa para todo.
        val choques = objetivos.flatMap { o -> limitesQueBloquean(o, cfg, hoy).map { it.clave } }
        val h = Historial(desde = LUNES).conPausa(LUNES, objetivos.map { it.clave }, 9_000L, choques)
        assertEquals(1, h.dia(LUNES).pausas)
        assertEquals(setOf(Limite.simple(igCdn, minutos = 0).clave), h.dia(LUNES).choques)
        assertEquals(mapOf(IG.clave to 9_000L, igCdn.clave to 9_000L, igWeb.clave to 9_000L), h.pausasActivas)
        // Durante la pausa, la sesión no bloquea instagram.com (tampoco en la VPN).
        assertFalse("instagram.com" in estado.bloqueadas(h.pausados(0L)).sitiosEnteros)
    }

    @Test
    fun loDelServicioQueBloqueaElEnfoqueNoSePausa() {
        // instagram.com lo bloquea además el enfoque: queda bloqueado; cdninstagram.com, de un límite, se pausa.
        val cfg = configServicio { it.copy(pomodoro = Pomodoro(DIEZ.minusMinutes(5).toInstant(UTC), perfil = "Otro")) }
        val estado = cfg.estado(DIEZ, UTC)
        val hoy = UsoHoy(LUNES)
        assertEquals(listOf(IG, igCdn), objetivosAPausar(IG, cfg, estado, hoy))
        assertEquals(emptyList<Objetivo>(), objetivosAPausar(igWeb, cfg, estado, hoy))
        assertTrue("instagram.com" in estado.bloqueadas(setOf(IG.clave, igCdn.clave, igWeb.clave)).sitiosEnteros)
    }

    @Test
    fun laPausaDeUnServicioSeMuestraUnaVez() {
        val pausas = mapOf(IG.clave to 5_000L, igWeb.clave to 5_000L, igCdn.clave to 5_000L, X.clave to 2_000L)
        assertEquals(
            listOf(
                PausaEnCurso(listOf(X.clave), null, 2_000L),
                PausaEnCurso(listOf(IG.clave, igCdn.clave, igWeb.clave), "Instagram", 5_000L),
            ),
            pausasEnCurso(pausas),
        )
        // Una sola clave de un servicio (o dos pausas distintas) no se juntan ni llevan el nombre del servicio.
        assertEquals(listOf(PausaEnCurso(listOf(igWeb.clave), null, 5_000L)), pausasEnCurso(mapOf(igWeb.clave to 5_000L)))
        assertEquals(2, pausasEnCurso(mapOf(IG.clave to 5_000L, igWeb.clave to 6_000L)).size)
    }

    @Test
    fun laCuentaMuestraLaPausa() {
        val una = lineasPausa(listOf("instagram.com" to 300_000L), 48_000L)
        assertEquals("instagram.com   Pausa 4:12", textoCuenta(una))
        assertFalse(enAviso(una))
        // En el último minuto se pone roja.
        assertTrue(enAviso(lineasPausa(listOf("instagram.com" to 300_000L), 240_000L)))
        // Con varias, la que termina antes primero.
        assertEquals(
            "b.com   Pausa 1:00\na.com   Pausa 2:00",
            textoCuenta(lineasPausa(listOf("a.com" to 120_000L, "b.com" to 60_000L), 0L)),
        )
    }
}
