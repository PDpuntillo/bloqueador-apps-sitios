package com.bloqueador.android.dominio

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime
import java.time.ZoneOffset

// Pruebas de los perfiles: lectura del formato viejo, ida y vuelta, unión de los perfiles activos,
// referencias (horarios, sesión, Pomodoro), renombrar, borrar y reglas para aflojar.

class PerfilesTest {

    private companion object {
        /** Lunes 16/11/2026 a las 00:00. */
        val LUNES: LocalDateTime = LocalDateTime.of(2026, 11, 16, 0, 0)
        val UTC: ZoneOffset = ZoneOffset.UTC

        fun dia(dias: Long, hora: Int = 0, minuto: Int = 0): LocalDateTime =
            LUNES.plusDays(dias).withHour(hora).withMinute(minuto)

        val PRINCIPAL = Perfil(PERFIL_PRINCIPAL, Listas(apps = listOf("com.c")))
        val TRABAJO = Perfil("Trabajo", Listas(sitios = listOf("x.com", "y.com/z"), apps = listOf("com.a")))
        val NOCHE = Perfil("Noche", Listas(apps = listOf("com.b"), partes = listOf("youtube_shorts")))
        val TRES = listOf(PRINCIPAL, TRABAJO, NOCHE)
    }

    // ---------- JSON ----------

    @Test
    fun configViejaPasaAlPerfilPrincipal() {
        val vieja = """
            {
              "sitios": ["x.com", "reddit.com/r/popular"],
              "apps": ["com.a"],
              "partes": ["youtube_shorts"],
              "horarios": [{"dias": [0], "inicio": "09:00", "fin": "10:00"}],
              "sesion_fin_ms": 1763290800000,
              "modo_estricto": true
            }
        """.trimIndent()
        val cfg = Config.desdeJson(vieja)
        assertEquals(
            listOf(Perfil(PERFIL_PRINCIPAL, Listas(listOf("reddit.com/r/popular", "x.com"), listOf("com.a"), listOf("youtube_shorts")))),
            cfg.perfiles,
        )
        assertEquals(PERFIL_PRINCIPAL, cfg.horarios.single().perfil)
        assertNull(cfg.sesionPerfil)   // hasta la primera sesión con perfiles
        assertEquals(PERFIL_PRINCIPAL, cfg.perfil(cfg.sesionPerfil).nombre)
        assertEquals(PERFIL_PRINCIPAL, cfg.pomodoro.perfil)
        // Las listas ya no se escriben arriba: van en el perfil.
        val o = JSONObject(cfg.aJson())
        assertFalse(o.has("sitios") || o.has("apps") || o.has("partes"))
        assertEquals(PERFIL_PRINCIPAL, o.getJSONArray("perfiles").getJSONObject(0).getString("nombre"))
        assertEquals(cfg, Config.desdeJson(cfg.aJson()))
    }

    @Test
    fun idaYVueltaConPerfilesPomodoroYPausa() {
        val cfg = Config(
            perfiles = TRES,
            horarios = listOf(Horario(setOf(0, 1), "09:00", "17:00", "Trabajo"), Horario(setOf(6), "22:00", "07:00", "Noche")),
            sesionFin = aInstante(dia(0, 12), UTC),
            sesionPerfil = "Noche",
            pomodoro = Pomodoro(aInstante(dia(0, 9), UTC), enfoque = 50, descanso = 10, descansoLargo = 30, ciclos = 6, perfil = "Trabajo"),
            pausa = AjustesPausa(activa = false, porDia = 2, minutos = 10),
        )
        assertEquals(cfg, Config.desdeJson(cfg.aJson()))
    }

    @Test
    fun formatoGuardado() {
        val cfg = Config(
            perfiles = listOf(PRINCIPAL, TRABAJO),
            horarios = listOf(Horario(setOf(0), "07:00", "19:00", "Trabajo")),
            sesionPerfil = "Trabajo",
        )
        val o = JSONObject(cfg.aJson())
        val trabajo = o.getJSONArray("perfiles").getJSONObject(1)
        assertEquals("Trabajo", trabajo.getString("nombre"))
        assertEquals("x.com", trabajo.getJSONArray("sitios").getString(0))
        assertEquals("com.a", trabajo.getJSONArray("apps").getString(0))
        assertEquals(0, trabajo.getJSONArray("partes").length())
        assertEquals("Trabajo", o.getJSONArray("horarios").getJSONObject(0).getString("perfil"))
        assertEquals("Trabajo", o.getString("sesion_perfil"))
        assertTrue(o.isNull("sesion_fin_ms"))
        val pomodoro = o.getJSONObject("pomodoro")
        assertTrue(pomodoro.isNull("inicio_ms"))
        assertEquals(25, pomodoro.getInt("enfoque"))
        assertEquals(5, pomodoro.getInt("descanso"))
        assertEquals(15, pomodoro.getInt("descanso_largo"))
        assertEquals(4, pomodoro.getInt("ciclos"))
        assertEquals(PERFIL_PRINCIPAL, pomodoro.getString("perfil"))
        val pausa = o.getJSONObject("pausa")
        assertTrue(pausa.getBoolean("activa"))
        assertEquals(3, pausa.getInt("por_dia"))
        assertEquals(5, pausa.getInt("minutos"))
    }

    @Test
    fun referenciasQueNoExistenVanAlPrimero() {
        val texto = """
            {
              "perfiles": [{"nombre": "Trabajo", "apps": ["com.a"]}, {"nombre": "Noche"}],
              "horarios": [
                {"dias": [0], "inicio": "09:00", "fin": "10:00", "perfil": "noche"},
                {"dias": [1], "inicio": "09:00", "fin": "10:00", "perfil": "Fantasma"},
                {"dias": [2], "inicio": "09:00", "fin": "10:00"}
              ],
              "sesion_perfil": "NOCHE",
              "pomodoro": {"perfil": "Otro"}
            }
        """.trimIndent()
        val cfg = Config.desdeJson(texto)
        // Sin distinguir mayúsculas se encuentra; si no existe (o falta), el primero.
        assertEquals(listOf("Noche", "Trabajo", "Trabajo"), cfg.horarios.map { it.perfil })
        assertEquals("Noche", cfg.sesionPerfil)
        assertEquals("Trabajo", cfg.pomodoro.perfil)
        assertEquals("Trabajo", cfg.perfil("nada").nombre)
        assertEquals("Noche", cfg.perfil("nOcHe").nombre)
    }

    @Test
    fun perfilesDanadosORepetidos() {
        val texto = """
            {
              "perfiles": [
                {"nombre": "  Trabajo  ", "apps": ["com.b"]},
                {"nombre": "", "apps": ["com.c"]},
                {"nombre": "TRABAJO", "apps": ["com.a"], "sitios": ["x.com"]},
                {"nombre": "Un nombre larguísimo que pasa de los treinta caracteres"},
                {"nombre": 5, "apps": ["com.d"]},
                {"nombre": "perfil 6"},
                {"apps": ["com.e"]},
                "no es un perfil"
              ],
              "sitios": ["arriba.com"]
            }
        """.trimIndent()
        val cfg = Config.desdeJson(texto)
        // Los repetidos se unen en el primero; los nombres que no valen pasan a ser "Perfil N" (su
        // posición, o el siguiente libre), con sus listas; con "perfiles", las de arriba no se leen.
        assertEquals(
            listOf(
                Perfil("Trabajo", Listas(listOf("x.com"), listOf("com.a", "com.b"))),
                Perfil("Perfil 2", Listas(apps = listOf("com.c"))),
                Perfil("Perfil 4"),
                Perfil("Perfil 5", Listas(apps = listOf("com.d"))),
                Perfil("perfil 6"),
                Perfil("Perfil 7", Listas(apps = listOf("com.e"))),
            ),
            cfg.perfiles,
        )
        assertTrue(cfg.perfiles.all { it.nombre.length <= MAX_LARGO_PERFIL })
        assertEquals(
            listOf(Perfil("Perfil 1", Listas(sitios = listOf("a.com")))),
            Config.desdeJson("""{"perfiles": [{"nombre": " ", "sitios": ["a.com"]}], "sitios": ["b.com"]}""").perfiles,
        )
        // Sin ningún perfil, queda "Principal" con las listas de arriba.
        assertEquals(
            listOf(Perfil(PERFIL_PRINCIPAL, Listas(sitios = listOf("a.com")))),
            Config.desdeJson("""{"perfiles": [], "sitios": ["a.com"]}""").perfiles,
        )
        assertEquals(listOf(Perfil(PERFIL_PRINCIPAL)), Config().perfiles)
    }

    @Test
    fun nombresDePerfil() {
        val perfiles = listOf(PRINCIPAL, TRABAJO)
        assertEquals("Noche" to null, nombreDePerfil("  Noche ", perfiles))
        assertEquals("Mi perfil" to null, nombreDePerfil("Mi   perfil", perfiles))
        assertEquals(null to ErrorNombrePerfil.VACIO, nombreDePerfil("   ", perfiles))
        assertEquals(null to ErrorNombrePerfil.LARGO, nombreDePerfil("x".repeat(MAX_LARGO_PERFIL + 1), perfiles))
        assertEquals("x".repeat(MAX_LARGO_PERFIL) to null, nombreDePerfil("x".repeat(MAX_LARGO_PERFIL), perfiles))
        assertEquals(null to ErrorNombrePerfil.REPETIDO, nombreDePerfil("trabajo", perfiles))
        // Al renombrar, su propio nombre (con otras mayúsculas) vale.
        assertEquals("TRABAJO" to null, nombreDePerfil("TRABAJO", perfiles, actual = "Trabajo"))
        assertEquals(null to ErrorNombrePerfil.REPETIDO, nombreDePerfil("principal", perfiles, actual = "Trabajo"))
    }

    // ---------- listas ----------

    @Test
    fun listasSeUnenYSeOrdenan() {
        val a = Listas(listOf("b.com"), listOf("com.z"), listOf("youtube_shorts"))
        val b = Listas(listOf("a.com", "b.com"), listOf("com.a"))
        assertEquals(Listas(listOf("a.com", "b.com"), listOf("com.a", "com.z"), listOf("youtube_shorts")), a + b)
        assertSame(a, a + Listas.VACIAS)
        assertTrue((a + b).incluye(a))
        assertFalse(a.incluye(b))
        assertEquals(Listas(apps = listOf("com.z")), a.sin(setOf("sitio:b.com", "parte:youtube_shorts")))
        assertTrue(a.contiene(Objetivo.sitio("b.com")))
        assertFalse(a.contiene(Objetivo.sitio("b.com/ruta")))
        assertEquals(
            Listas(listOf("a.com"), listOf("com.a"), listOf("instagram_reels")),
            Listas.normalizadas(listOf("a.com", "a.com"), listOf("com.a"), listOf("INSTAGRAM_REELS", "tiktok")),
        )
    }

    @Test
    fun conListasCambiaSoloEsePerfil() {
        val cfg = Config(perfiles = TRES)
        val nueva = cfg.conListas("Noche") { it.copy(apps = it.apps + "com.a" + "com.b") }
        assertEquals(listOf("com.a", "com.b"), nueva.listasDe("Noche").apps)
        assertEquals(TRABAJO.listas, nueva.listasDe("Trabajo"))
        assertEquals(PRINCIPAL.listas, nueva.listasDe(PERFIL_PRINCIPAL))
    }

    @Test
    fun loMedidoSonLasListasDeTodosLosPerfilesYLosLimites() {
        val cfg = Config(perfiles = TRES, limites = listOf(Limite.simple(Objetivo.sitio("w.com"), minutos = 10)))
        assertEquals(
            setOf("app:com.a", "app:com.b", "app:com.c", "sitio:w.com", "sitio:x.com", "sitio:y.com/z", "parte:youtube_shorts"),
            cfg.medidos.map { it.clave }.toSet(),
        )
        assertEquals(setOf("youtube_shorts"), cfg.partesMedidas)
    }

    // ---------- perfiles activos ----------

    @Test
    fun seBloqueaLaUnionDeLosPerfilesActivos() {
        val cfg = Config(
            perfiles = TRES,
            horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Trabajo")),
            sesionFin = aInstante(dia(0, 11), UTC),
            sesionPerfil = "Noche",
        )
        val e = cfg.estado(dia(0, 10), UTC)
        assertTrue(e.activo)
        assertEquals("sesión y horario", e.motivo)
        assertEquals(mapOf("Trabajo" to setOf(MOTIVO_HORARIO), "Noche" to setOf(MOTIVO_SESION)), e.perfiles)
        assertEquals(TRABAJO.listas + NOCHE.listas, e.listas)
        assertFalse(e.listas.contiene(Objetivo.app("com.c")))   // "Principal" no está activo
        // Lo de la sesión y lo del horario se pueden pausar: nada es firme.
        assertEquals(Listas.VACIAS, e.firmes)
        // Terminada la sesión, solo queda el horario.
        val despues = cfg.estado(dia(0, 11, 30), UTC)
        assertEquals(mapOf("Trabajo" to setOf(MOTIVO_HORARIO)), despues.perfiles)
        assertEquals(TRABAJO.listas, despues.listas)
        assertEquals(Listas.VACIAS, despues.firmes)
        // Sin bloqueo, nada.
        assertEquals(Estado.LIBRE, cfg.estado(dia(0, 13), UTC))
    }

    @Test
    fun unPerfilConVariosMotivos() {
        val cfg = Config(
            perfiles = TRES,
            horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Noche")),
            sesionFin = aInstante(dia(0, 11), UTC),
            sesionPerfil = "Noche",
            pomodoro = Pomodoro(aInstante(dia(0, 10), UTC), perfil = "Noche"),
        )
        val e = cfg.estado(dia(0, 10, 5), UTC)
        assertEquals(mapOf("Noche" to setOf(MOTIVO_SESION, MOTIVO_HORARIO, MOTIVO_POMODORO)), e.perfiles)
        assertEquals("sesión, horario y Pomodoro", e.motivo)
        assertEquals(NOCHE.listas, e.listas)
        // Con el enfoque, lo del perfil no se puede pausar.
        assertEquals(NOCHE.listas, e.firmes)
    }

    @Test
    fun lasPausasLiberanLoDelHorarioYLoDeLaSesionPeroNoLoDelEnfoque() {
        val cfg = Config(
            perfiles = TRES,
            horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Trabajo")),
            sesionFin = aInstante(dia(0, 11), UTC),
            sesionPerfil = "Principal",
        )
        val e = cfg.estado(dia(0, 10), UTC)
        assertEquals(e.listas, e.bloqueadas(emptySet()))
        val pausados = setOf("sitio:x.com", "app:com.c")
        val sinX = e.bloqueadas(pausados)
        assertFalse(sinX.contiene(Objetivo.sitio("x.com")))   // del horario: pausado
        assertFalse(sinX.contiene(Objetivo.app("com.c")))     // de la sesión: pausado
        assertTrue(sinX.contiene(Objetivo.app("com.a")))
        // Con un enfoque del Pomodoro de "Principal", com.c vuelve a bloquearse; x.com sigue pausado.
        val conEnfoque = cfg.copy(pomodoro = Pomodoro(aInstante(dia(0, 10), UTC), perfil = "Principal"))
        val enEnfoque = conEnfoque.estado(dia(0, 10, 5), UTC).bloqueadas(pausados)
        assertTrue(enEnfoque.contiene(Objetivo.app("com.c")))
        assertFalse(enEnfoque.contiene(Objetivo.sitio("x.com")))
    }

    // ---------- referencias, renombrar y borrar ----------

    @Test
    fun renombrarActualizaLasReferencias() {
        val cfg = Config(
            perfiles = TRES,
            horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Trabajo"), Horario(setOf(1), "09:00", "12:00", "Noche")),
            sesionPerfil = "Trabajo",
            pomodoro = Pomodoro(perfil = "Trabajo"),
        )
        val nueva = cfg.renombrarPerfil("trabajo", "Oficina")
        assertEquals(listOf(PERFIL_PRINCIPAL, "Oficina", "Noche"), nueva.perfiles.map { it.nombre })
        assertEquals(listOf("Oficina", "Noche"), nueva.horarios.map { it.perfil })
        assertEquals("Oficina", nueva.sesionPerfil)
        assertEquals("Oficina", nueva.pomodoro.perfil)
        // No afloja: lo que bloquea cada referencia es lo mismo.
        assertEquals(cfg.listasDe("Trabajo"), nueva.listasDe("Oficina"))
        assertEquals(cfg.estado(dia(0, 10), UTC).listas, nueva.estado(dia(0, 10), UTC).listas)
    }

    @Test
    fun borrarPasaLasReferenciasAlPrimero() {
        val cfg = Config(
            perfiles = TRES,
            horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Trabajo"), Horario(setOf(0), "09:00", "12:00", PERFIL_PRINCIPAL)),
            sesionPerfil = "Trabajo",
            pomodoro = Pomodoro(perfil = "Noche"),
        )
        val sinTrabajo = cfg.sinPerfil("Trabajo")
        assertEquals(listOf(PERFIL_PRINCIPAL, "Noche"), sinTrabajo.perfiles.map { it.nombre })
        // Los dos horarios quedan iguales: se unen en uno.
        assertEquals(listOf(Horario(setOf(0), "09:00", "12:00", PERFIL_PRINCIPAL)), sinTrabajo.horarios)
        assertEquals(PERFIL_PRINCIPAL, sinTrabajo.sesionPerfil)
        assertEquals("Noche", sinTrabajo.pomodoro.perfil)
        // Si se borra el primero, lo suyo pasa al que queda primero.
        val sinPrincipal = cfg.sinPerfil(PERFIL_PRINCIPAL)
        assertEquals("Trabajo", sinPrincipal.horarios.last().perfil)
        // Siempre queda al menos uno.
        val uno = Config(perfiles = listOf(TRABAJO))
        assertSame(uno, uno.sinPerfil("Trabajo"))
    }

    @Test
    fun laSesionEnCursoNoCambiaDePerfil() {
        val ahora = aInstante(dia(0, 10), UTC)
        val cfg = Config(perfiles = TRES, sesionPerfil = "Trabajo")
        // Sin sesión: guarda el fin y el perfil (el nombre como está en la lista).
        val empezada = cfg.conSesion(ahora.plusSeconds(3600), "noche", ahora)
        assertEquals("Noche", empezada.sesionPerfil)
        assertEquals(ahora.plusSeconds(3600), empezada.sesionFin)
        // En curso: se alarga, pero sigue con su perfil.
        val alargada = empezada.conSesion(ahora.plusSeconds(7200), "Trabajo", ahora.plusSeconds(60))
        assertEquals("Noche", alargada.sesionPerfil)
        assertEquals(ahora.plusSeconds(7200), alargada.sesionFin)
        // Nunca se acorta.
        assertSame(alargada, alargada.conSesion(ahora.plusSeconds(600), "Noche", ahora.plusSeconds(120)))
        // Terminada, la siguiente puede ser con otro perfil.
        val otra = alargada.conSesion(ahora.plusSeconds(9000), "Trabajo", ahora.plusSeconds(7200))
        assertEquals("Trabajo", otra.sesionPerfil)
        // Una sesión en curso de antes de los perfiles (sin perfil guardado) sigue con el primero.
        val vieja = Config(perfiles = TRES, sesionFin = ahora.plusSeconds(600))
        assertEquals(PERFIL_PRINCIPAL, vieja.conSesion(ahora.plusSeconds(3600), "Noche", ahora).sesionPerfil)
    }

    @Test
    fun elPerfilDeLaSesionEsNullHastaLaPrimera() {
        val o = JSONObject(Config().aJson())
        assertTrue(o.has("sesion_perfil"))
        assertTrue(o.isNull("sesion_perfil"))
        assertNull(Config.desdeJson(Config().aJson()).sesionPerfil)
        assertNull(Config.desdeJson("""{"sesion_perfil": ""}""").sesionPerfil)
        // Con un nombre que no existe, el primero (como los horarios).
        assertEquals(PERFIL_PRINCIPAL, Config.desdeJson("""{"sesion_perfil": "Otro"}""").sesionPerfil)
    }

    // ---------- bloqueado por perfil ----------

    @Test
    fun hastaCuandoEstaBloqueadoCadaPerfil() {
        val cfg = Config(
            perfiles = TRES,
            horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Trabajo"), Horario(setOf(0), "12:00", "14:00", "Noche")),
            sesionFin = aInstante(dia(0, 11), UTC),
            sesionPerfil = "Noche",
        )
        // En conjunto, el bloqueo sigue hasta las 14:00 (el horario de "Noche" se encadena).
        assertEquals(dia(0, 14), cfg.estado(dia(0, 10), UTC).hasta)
        // "Trabajo" solo hasta las 12:00: su horario; la sesión y el otro horario son de "Noche".
        val trabajo = cfg.soloPerfil("trabajo")
        assertEquals(listOf(Horario(setOf(0), "09:00", "12:00", "Trabajo")), trabajo.horarios)
        assertNull(trabajo.sesionFin)
        assertEquals(dia(0, 12), trabajo.estado(dia(0, 10), UTC).hasta)
        // "Noche": la sesión hasta las 11:00 y, sin pausa, no hay horario suyo hasta las 12:00.
        assertEquals(dia(0, 11), cfg.soloPerfil("Noche").estado(dia(0, 10), UTC).hasta)
        // "Principal" no está bloqueado: un horario de otro perfil no impide una sesión con él.
        assertFalse(cfg.soloPerfil(PERFIL_PRINCIPAL).estado(dia(0, 10), UTC).activo)
        // El Pomodoro solo cuenta para su perfil.
        val conPomodoro = Config(perfiles = TRES, pomodoro = Pomodoro(aInstante(dia(0, 10), UTC), perfil = "Noche"))
        assertTrue(conPomodoro.soloPerfil("Noche").estado(dia(0, 10, 5), UTC).activo)
        assertFalse(conPomodoro.soloPerfil("Trabajo").estado(dia(0, 10, 5), UTC).activo)
    }

    // ---------- aflojar ----------

    @Test
    fun cambiarElPerfilDeUnHorario() {
        val cfg = Config(
            perfiles = listOf(PRINCIPAL, TRABAJO, Perfil("Más", TRABAJO.listas + NOCHE.listas)),
            horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Trabajo")),
        )
        // A uno con lo mismo o más: endurece. A uno al que le falta algo: afloja.
        assertFalse(cambioDePerfilAfloja(cfg, "Trabajo", "Más"))
        assertFalse(cambioDePerfilAfloja(cfg, "Trabajo", "Trabajo"))
        assertTrue(cambioDePerfilAfloja(cfg, "Más", "Trabajo"))
        assertTrue(cambioDePerfilAfloja(cfg, "Trabajo", PERFIL_PRINCIPAL))
        // Un horario en curso solo pasa a un perfil con todo lo suyo; uno que no está en curso, a cualquiera.
        val h = cfg.horarios.single()
        assertTrue(sePuedeCambiarPerfilDeHorario(cfg, h, "Más", dia(0, 10)))
        assertFalse(sePuedeCambiarPerfilDeHorario(cfg, h, PERFIL_PRINCIPAL, dia(0, 10)))
        assertTrue(sePuedeCambiarPerfilDeHorario(cfg, h, PERFIL_PRINCIPAL, dia(0, 13)))
    }

    @Test
    fun soloNoSeQuitaNadaDeUnPerfilEnUso() {
        val cfg = Config(
            perfiles = TRES,
            horarios = listOf(Horario(setOf(0), "09:00", "12:00", "Trabajo")),
            pomodoro = Pomodoro(aInstante(dia(0, 9, 50), UTC), perfil = "Noche"),
        )
        // A las 10:00: "Trabajo" por el horario y "Noche" por el enfoque del Pomodoro.
        assertTrue(cfg.perfilEnUso("Trabajo", dia(0, 10), UTC))
        assertTrue(cfg.perfilEnUso("noche", dia(0, 10), UTC))
        // "Principal" no está en uso: se le puede quitar algo o borrarlo, aunque haya un bloqueo.
        assertFalse(cfg.perfilEnUso(PERFIL_PRINCIPAL, dia(0, 10), UTC))
        // En el descanso del Pomodoro, "Noche" tampoco está en uso.
        assertFalse(cfg.perfilEnUso("Noche", dia(0, 10, 16), UTC))
        // Sin bloqueo, ninguno.
        assertFalse(cfg.perfilEnUso("Trabajo", dia(0, 13), UTC))
        // Quitar horarios (u otras cosas que no son de un perfil) sigue sin poderse durante un bloqueo.
        val soloHorario = cfg.copy(pomodoro = Pomodoro())
        assertFalse(sePuedeQuitar(soloHorario, soloHorario.copy(horarios = emptyList()), dia(0, 10)))
        assertTrue(sePuedeQuitar(soloHorario, soloHorario.copy(horarios = emptyList()), dia(0, 13)))
    }

    @Test
    fun conHorariosSinPausaSoloSeQuitanHorarios() {
        val todos = (0..6).toSet()
        val cfg = Config(perfiles = TRES, horarios = listOf(Horario(todos, "08:00", "08:00", "Trabajo")))
        assertTrue(sePuedeQuitar(cfg, cfg.copy(horarios = emptyList()), dia(0, 10)))
        assertFalse(sePuedeQuitar(cfg, cfg.sinPerfil("Noche"), dia(0, 10)))
    }

    @Test
    fun sinPerfilesHayUnoPorDefecto() {
        assertEquals(PERFIL_PRINCIPAL, Config(perfiles = emptyList()).perfil(null).nombre)
        assertNull(Config().sesionFin)
    }
}
