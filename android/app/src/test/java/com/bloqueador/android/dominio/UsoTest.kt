package com.bloqueador.android.dominio

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

// Pruebas de los límites diarios: tiempo de uso, aperturas, límites compartidos, avisos y reglas
// para aflojarlos.

class UsoTest {

    private companion object {
        val LUNES: LocalDate = LocalDate.of(2026, 11, 16)
        val SABADO: LocalDate = LocalDate.of(2026, 11, 21)
        val IG_APP = Objetivo.app("com.instagram.android")
        val IG_WEB = Objetivo.sitio("instagram.com")
        val X_WEB = Objetivo.sitio("x.com")
        val INSTAGRAM = Limite.simple(IG_APP, minutos = 30)
        val YOUTUBE = Limite.simple(Objetivo.sitio("youtube.com"), minutos = 15)
        val REDES = Limite(listOf(IG_APP, IG_WEB, X_WEB), grupo = "Redes", minutos = 30).normalizado()
        val SHORTS = Objetivo.parte("youtube_shorts")
        val POPULAR = Objetivo.sitio("reddit.com/r/popular")
        const val MIN = 60_000L
        const val S = 1_000L
    }

    /** Lo que bloquean las listas de [config] (su único perfil) con o sin un bloqueo [activo]. */
    private fun bloqueadas(config: Config, activo: Boolean): Listas = if (activo) config.todasLasListas else Listas.VACIAS

    /** Imita al servicio de accesibilidad: registra el uso cada [paso] ms con su reloj. */
    private class Simulador(val limites: List<Limite>, val hoy: LocalDate = LUNES) {
        var historial = Historial()
        var vistos: Map<String, Long> = emptyMap()
        var reloj = 10_000_000L

        /** [ms] más tarde, con [aLaVista] en pantalla durante ese rato. */
        fun usar(vararg aLaVista: Objetivo, ms: Long = 3 * S): CambioUso {
            reloj += ms
            val c = registrarUso(historial, vistos, limites, aLaVista.map { it.clave }.toSet(), ms, hoy, reloj)
            historial = c.historial
            vistos = c.vistos
            return c
        }

        /** [ms] más tarde, sin nada medido en pantalla. */
        fun esperar(ms: Long): CambioUso = usar(ms = ms)

        /** [ms] usando [objetivo], de a 3 segundos. */
        fun usarDurante(objetivo: Objetivo, ms: Long): List<CambioUso> =
            (0 until ms / (3 * S)).map { usar(objetivo) }

        val dia: DiaUso get() = historial.dia(hoy)
        val uso: UsoHoy get() = UsoHoy(hoy, dia, vistos, reloj)
    }

    // ---------- Config ----------

    @Test
    fun limitesSeGuardanYSeLeen() {
        val config = Config(limites = listOf(REDES, INSTAGRAM, YOUTUBE))
        assertEquals(config, Config.desdeJson(config.aJson()))
    }

    @Test
    fun conLimiteReemplazaYOrdena() {
        val c = Config().conLimite(YOUTUBE).conLimite(INSTAGRAM).conLimite(YOUTUBE.copy(minutos = 10)).conLimite(REDES)
        assertEquals(listOf(REDES, INSTAGRAM, YOUTUBE.copy(minutos = 10)), c.limites)
        assertEquals(INSTAGRAM, c.limite("app:com.instagram.android"))
        assertEquals(REDES, c.limite("grupo:Redes"))
        assertNull(c.limite("sitio:com.instagram.android"))
        // Renombrar un compartido reemplaza al del nombre viejo.
        val social = REDES.copy(grupo = "Social")
        assertEquals(listOf(social, INSTAGRAM), c.conLimite(social, reemplaza = "grupo:Redes").sinLimite(YOUTUBE.clave).limites)
    }

    @Test
    fun configViejaSinLimites() {
        assertEquals(emptyList<Limite>(), Config.desdeJson("""{"sitios": ["a.com"]}""").limites)
    }

    @Test
    fun medidosSonLasListasYLosLimites() {
        val config = configCon(sitios = listOf("a.com"), apps = listOf("com.b"), limites = listOf(REDES, YOUTUBE))
        assertEquals(
            listOf("app:com.b", "app:com.instagram.android", "sitio:a.com", "sitio:instagram.com", "sitio:x.com", "sitio:youtube.com"),
            config.medidos.map { it.clave },
        )
    }

    // ---------- tiempo ----------

    @Test
    fun sumaYSeAgota() {
        val s = Simulador(listOf(INSTAGRAM, YOUTUBE))
        s.usarDurante(IG_APP, 29 * MIN)
        assertFalse(s.uso.agotado(INSTAGRAM))
        assertEquals(MIN, s.uso.restantesMs(INSTAGRAM))
        val ultimos = s.usarDurante(IG_APP, MIN)
        assertTrue(s.uso.agotado(INSTAGRAM))
        assertEquals(0L, s.uso.restantesMs(INSTAGRAM))
        assertFalse(s.uso.agotado(YOUTUBE))
        // Se avisa una sola vez y queda anotado (rompe la racha).
        assertEquals(listOf(listOf(INSTAGRAM)), ultimos.map { it.agotados }.filter { it.isNotEmpty() })
        assertEquals(setOf(INSTAGRAM.clave), s.dia.agotados)
        // Lo agotado no suma más tiempo ni aperturas.
        s.usar(IG_APP, ms = 10 * MIN)
        assertEquals(30 * MIN, s.dia.usadosMs(INSTAGRAM.clave))
    }

    @Test
    fun cadaDiaEmpiezaDeCero() {
        val s = Simulador(listOf(INSTAGRAM))
        s.usar(IG_APP, ms = 40 * MIN)
        val lunes = UsoHoy(LUNES, s.historial.dia(LUNES))
        val martes = UsoHoy(LUNES.plusDays(1), s.historial.dia(LUNES.plusDays(1)))
        assertTrue(lunes.agotado(INSTAGRAM))
        assertFalse(martes.agotado(INSTAGRAM))
    }

    @Test
    fun avisaCuandoQuedanCincoMinutos() {
        val s = Simulador(listOf(INSTAGRAM))
        s.usar(IG_APP, ms = 25 * MIN - 2 * S)
        assertEquals(emptyList<Limite>(), s.usar(IG_APP, ms = S).porAgotarse)
        assertEquals(listOf(INSTAGRAM), s.usar(IG_APP, ms = S).porAgotarse)
        assertEquals(emptyList<Limite>(), s.usar(IG_APP, ms = S).porAgotarse)   // una sola vez
        // Un límite corto no avisa antes: 5 minutos sería la mitad.
        val corto = Limite.simple(Objetivo.app("a.b"), minutos = 10)
        val c = Simulador(listOf(corto))
        assertEquals(emptyList<Limite>(), c.usar(Objetivo.app("a.b"), ms = 5 * MIN).porAgotarse)
    }

    @Test
    fun minutosDeHoySegunElDia() {
        val shorts = Limite(listOf(IG_APP), minutos = 0, minutosFinde = 20)
        assertEquals(0, shorts.minutosDe(LUNES))
        assertEquals(0, shorts.minutosDe(LUNES.plusDays(4)))   // viernes
        assertEquals(20, shorts.minutosDe(SABADO))
        assertEquals(20, shorts.minutosDe(SABADO.plusDays(1)))   // domingo
        assertEquals(30, INSTAGRAM.minutosDe(SABADO))   // sin valor de fin de semana: el mismo
        val aperturas = Limite(listOf(IG_APP), aperturas = 5, aperturasFinde = 8)
        assertEquals(5, aperturas.aperturasDe(LUNES))
        assertEquals(8, aperturas.aperturasDe(SABADO))
        assertNull(aperturas.minutosDe(SABADO))
    }

    @Test
    fun ceroMinutosBloqueaTodoElDiaSinRomperLaRacha() {
        val shorts = Limite(listOf(IG_APP), minutos = 0, minutosFinde = 20)
        val lunes = Simulador(listOf(shorts))
        assertTrue(lunes.uso.agotado(shorts))
        assertTrue(lunes.uso.bloqueadoTodoElDia(shorts))
        assertFalse(lunes.uso.agotadoConTope(shorts))
        lunes.usar(IG_APP)
        assertEquals(0, lunes.dia.abiertas(IG_APP.clave))   // tapado: no cuenta
        assertEquals(emptySet<String>(), lunes.dia.agotados)
        assertEquals(1, lunes.historial.racha(LUNES))
        // El sábado tiene 20 minutos.
        val sabado = Simulador(listOf(shorts), SABADO)
        assertFalse(sabado.uso.agotado(shorts))
    }

    // ---------- aperturas ----------

    @Test
    fun cuentaAperturasConPausaDeUnMinuto() {
        val s = Simulador(listOf(Limite.simple(IG_APP, aperturas = 10)))
        s.usar(IG_APP)
        assertEquals(1, s.dia.abiertas(IG_APP.clave))
        s.usarDurante(IG_APP, 2 * MIN)
        assertEquals(1, s.dia.abiertas(IG_APP.clave))   // uso seguido: la misma apertura
        // Cada registro mira lo que se ve al final de sus 3 s: 56 + 3 = 59 s sin verse.
        s.esperar(56 * S)
        s.usar(IG_APP)
        assertEquals(1, s.dia.abiertas(IG_APP.clave))   // volver antes del minuto: la misma
        s.esperar(57 * S)
        s.usar(IG_APP)
        assertEquals(2, s.dia.abiertas(IG_APP.clave))   // un minuto fuera: otra
        // Lo medido sin límite (por estar en las listas) también se cuenta.
        s.esperar(2 * MIN)
        s.usar(X_WEB, ms = 5 * S)
        assertEquals(1, s.dia.abiertas(X_WEB.clave))
        assertEquals(5 * S, s.dia.usadosMs(X_WEB.clave))
    }

    @Test
    fun primeraVezEnElDiaEsUnaApertura() {
        val s = Simulador(listOf(Limite.simple(IG_APP, aperturas = 3)))
        // Visto hace un momento (por ejemplo, ayer a las 23:59), pero hoy todavía no se abrió.
        s.vistos = mapOf(IG_APP.clave to s.reloj)
        s.usar(IG_APP)
        assertEquals(1, s.dia.abiertas(IG_APP.clave))
    }

    @Test
    fun agotadoPorAperturasConLaGraciaDeUnMinuto() {
        val limite = Limite.simple(IG_APP, aperturas = 2)
        val s = Simulador(listOf(limite))
        assertEquals(emptyList<Limite>(), s.usar(IG_APP).ultimaApertura)
        s.esperar(2 * MIN)
        assertEquals(listOf(limite), s.usar(IG_APP).ultimaApertura)   // la segunda es la última
        // La última apertura no se corta mientras se usa (ni si vuelves antes del minuto).
        s.usarDurante(IG_APP, 5 * MIN)
        assertFalse(s.uso.agotado(limite))
        assertTrue(s.uso.enUltimaApertura(limite))
        s.esperar(30 * S)
        assertFalse(s.uso.agotado(limite))
        s.usar(IG_APP)
        s.esperar(59 * S)
        assertFalse(s.uso.agotado(limite))
        assertEquals(emptyList<Limite>(), s.esperar(S - 1).agotados)
        // Al pasar el minuto fuera se agota, y queda anotado aunque no esté a la vista.
        assertEquals(listOf(limite), s.esperar(1).agotados)
        assertTrue(s.uso.agotado(limite))
        assertEquals(setOf(limite.clave), s.dia.agotados)
        // Una apertura nueva con el tope alcanzado se bloquea: no suma.
        s.usar(IG_APP, ms = 10 * S)
        assertEquals(2, s.dia.abiertas(IG_APP.clave))
        assertTrue(s.uso.agotado(limite))
        assertEquals(emptyList<Limite>(), s.esperar(2 * MIN).agotados)   // se anota una sola vez
    }

    @Test
    fun sinVistaPreviaConElTopeAlcanzadoQuedaAgotado() {
        // Por ejemplo, si el proceso se reinició: no se sabe cuándo se vio por última vez.
        val limite = Limite.simple(IG_APP, aperturas = 1)
        val uso = UsoHoy(LUNES, DiaUso(aperturas = mapOf(IG_APP.clave to 1)), emptyMap(), 5_000L)
        assertTrue(uso.agotado(limite))
        assertFalse(uso.copy(vistos = mapOf(IG_APP.clave to 4_000L)).agotado(limite))
    }

    // ---------- compartidos ----------

    @Test
    fun compartidoSumaUnaSolaVez() {
        val s = Simulador(listOf(REDES))
        // La app de Instagram y x.com a la vez (por ejemplo, con la pantalla dividida).
        s.usar(IG_APP, X_WEB, ms = 10 * S)
        assertEquals(10 * S, s.dia.usadosMs("grupo:Redes"))
        assertEquals(1, s.dia.abiertas("grupo:Redes"))
        assertEquals(10 * S, s.dia.usadosMs(IG_APP.clave))
        assertEquals(10 * S, s.dia.usadosMs(X_WEB.clave))
        // Pasar de uno a otro antes del minuto es la misma apertura del grupo.
        s.usar(IG_WEB, ms = 30 * S)
        assertEquals(1, s.dia.abiertas("grupo:Redes"))
        assertEquals(1, s.dia.abiertas(IG_WEB.clave))
        assertEquals(40 * S, s.dia.usadosMs("grupo:Redes"))
    }

    @Test
    fun totalDelDiaSinLosGrupos() {
        val s = Simulador(listOf(REDES))
        s.usar(IG_APP, ms = 10 * S)
        s.usar(IG_WEB, ms = 30 * S)
        assertEquals(40 * S, s.dia.usadosMs("grupo:Redes"))
        assertEquals(40 * S, s.dia.totalMs)   // el tiempo del grupo no se cuenta dos veces
    }

    @Test
    fun compartidoAgotadoTapaATodosYSeAplicaElMasEstricto() {
        val instagramLargo = Limite.simple(IG_APP, minutos = 120)
        val s = Simulador(listOf(REDES, instagramLargo))
        s.usar(X_WEB, ms = 30 * MIN)
        assertTrue(s.uso.agotado(REDES))
        assertFalse(s.uso.agotado(instagramLargo))
        // Instagram tiene 2 horas, pero está en Redes, que se acabó: no suma (lo tapa el bloqueo).
        s.usar(IG_APP, ms = 10 * S)
        assertEquals(0L, s.dia.usadosMs(IG_APP.clave))
        assertEquals(0, s.dia.abiertas(IG_APP.clave))
    }

    @Test
    fun limitesEnUsoPorAppYPorSitio() {
        val config = Config(limites = listOf(INSTAGRAM, YOUTUBE, REDES))
        fun enUso(paquete: String, sitio: String?) =
            limitesEnUso(config, objetivosALaVista(config, paquete, Direccion.leer(sitio)))
        assertEquals(listOf(INSTAGRAM, REDES), enUso("com.instagram.android", null))
        assertEquals(listOf(YOUTUBE), enUso("com.android.chrome", "m.youtube.com"))
        assertEquals(listOf(YOUTUBE), enUso("com.android.chrome", "www-youtube-com.translate.goog"))
        assertEquals(listOf(REDES), enUso("com.android.chrome", "instagram.com"))
        assertEquals(emptyList<Limite>(), enUso("com.android.chrome", "notyoutube.com"))
        assertEquals(emptyList<Limite>(), enUso("com.android.chrome", null))
    }

    @Test
    fun loQueTapaUnBloqueoNoSeCuenta() {
        val config = configCon(sitios = listOf("youtube.com"), apps = listOf("com.instagram.android"), limites = listOf(YOUTUBE))
        val youtube = Direccion.leer("youtube.com")
        assertEquals(setOf(IG_APP.clave), objetivosALaVista(config, "com.instagram.android", null))
        assertEquals(emptySet<String>(), objetivosALaVista(config, "com.instagram.android", null, bloqueadas = config.todasLasListas))
        assertEquals(setOf("sitio:youtube.com"), objetivosALaVista(config, "com.android.chrome", youtube))
        assertEquals(emptySet<String>(), objetivosALaVista(config, "com.android.chrome", youtube, bloqueadas = config.todasLasListas))
    }

    // ---------- partes y direcciones con ruta ----------

    @Test
    fun partesYRutasSeVenEnElNavegador() {
        val config = Config(
            limites = listOf(
                Limite.simple(SHORTS, minutos = 0),
                YOUTUBE,
                Limite.simple(POPULAR, minutos = 10),
            ),
        )
        fun aLaVista(texto: String) = objetivosALaVista(config, "com.android.chrome", Direccion.leer(texto))
        // youtube.com/shorts cuenta para la parte y para su dominio.
        assertEquals(setOf("sitio:youtube.com", SHORTS.clave), aLaVista("https://m.youtube.com/shorts/abc?feature=share"))
        assertEquals(setOf("sitio:youtube.com"), aLaVista("youtube.com/watch?v=abc"))
        // Si el navegador solo muestra el sitio, no se puede saber la parte.
        assertEquals(setOf("sitio:youtube.com"), aLaVista("youtube.com"))
        assertEquals(setOf(POPULAR.clave), aLaVista("old.reddit.com/r/popular/top/"))
        assertEquals(emptySet<String>(), aLaVista("reddit.com/r/popularity"))
        assertEquals(emptySet<String>(), aLaVista("reddit.com"))
    }

    @Test
    fun partesSeVenEnSuApp() {
        val config = configCon(apps = listOf("com.google.android.youtube"), partes = listOf("youtube_shorts"))
        val app = "app:com.google.android.youtube"
        assertEquals(setOf(app), objetivosALaVista(config, "com.google.android.youtube", null))
        assertEquals(
            setOf(app, SHORTS.clave),
            objetivosALaVista(config, "com.google.android.youtube", null, setOf("youtube_shorts")),
        )
        // Durante un bloqueo, ni la app ni la parte de la lista suman.
        assertEquals(
            emptySet<String>(),
            objetivosALaVista(config, "com.google.android.youtube", null, setOf("youtube_shorts"), bloqueadas = config.todasLasListas),
        )
    }

    @Test
    fun loQueTapaUnBloqueoEnElNavegadorNoSeCuenta() {
        val config = configCon(
            sitios = listOf("reddit.com/r/popular"),
            partes = listOf("youtube_shorts"),
            limites = listOf(YOUTUBE, Limite.simple(Objetivo.sitio("reddit.com"), minutos = 30)),
        )
        fun aLaVista(texto: String) =
            objetivosALaVista(config, "com.android.chrome", Direccion.leer(texto), bloqueadas = config.todasLasListas)
        assertEquals(emptySet<String>(), aLaVista("youtube.com/shorts/abc"))
        assertEquals(emptySet<String>(), aLaVista("reddit.com/r/popular"))
        // Lo demás de esos sitios no está tapado: se sigue contando.
        assertEquals(setOf("sitio:youtube.com"), aLaVista("youtube.com/watch?v=1"))
        assertEquals(setOf("sitio:reddit.com"), aLaVista("reddit.com/r/kotlin"))
    }

    @Test
    fun totalUnaVezPorRevision() {
        val s = Simulador(listOf(Limite.simple(SHORTS, minutos = 60), YOUTUBE))
        // youtube.com/shorts es la parte y el sitio a la vez: al total le suma una vez.
        s.usar(SHORTS, Objetivo.sitio("youtube.com"), ms = 10 * S)
        assertEquals(10 * S, s.dia.usadosMs(SHORTS.clave))
        assertEquals(10 * S, s.dia.usadosMs("sitio:youtube.com"))
        assertEquals(10 * S, s.dia.total)
        assertEquals(10 * S, s.dia.totalMs)
        // Sin nada medido a la vista, no suma.
        s.usar(ms = 5 * S)
        assertEquals(10 * S, s.dia.totalMs)
    }

    @Test
    fun totalDeLosDiasDeAntes() {
        // Un día guardado sin "total" usa la suma de antes...
        val viejo = DiaUso(ms = mapOf(IG_APP.clave to 4 * S, X_WEB.clave to 6 * S, "grupo:Redes" to 10 * S))
        assertNull(viejo.total)
        assertEquals(10 * S, viejo.totalMs)
        // ...y si es hoy, el total sigue desde ahí.
        val h = Historial(desde = LUNES, dias = mapOf(LUNES to viejo))
        val c = registrarUso(h, emptyMap(), listOf(REDES), setOf(IG_APP.clave), 3 * S, LUNES, 1_000_000L)
        assertEquals(13 * S, c.historial.dia(LUNES).total)
    }

    @Test
    fun queTaparEnElNavegador() {
        val shorts0 = Limite.simple(SHORTS, minutos = 0)
        val config = configCon(
            sitios = listOf("reddit.com/r/popular", "x.com"),
            partes = listOf("instagram_reels"),
            limites = listOf(shorts0, YOUTUBE),
        )
        val hoy = UsoHoy(LUNES)
        fun tapado(texto: String, activo: Boolean) = tapadoALaVista(config, bloqueadas(config, activo), Direccion.leer(texto), emptySet(), hoy)
        // Durante el bloqueo: las direcciones con ruta y las partes de las listas.
        assertEquals(Tapado(POPULAR, null), tapado("reddit.com/r/popular/", activo = true))
        assertEquals(Tapado(Objetivo.parte("instagram_reels"), null), tapado("instagram.com/reels/abc", activo = true))
        assertNull(tapado("reddit.com/r/popular", activo = false))
        // Los sitios enteros los bloquea la VPN, pero también se tapan: así se ve la pantalla de
        // bloqueo, que ofrece la pausa consciente.
        assertEquals(Tapado(X_WEB, null), tapado("x.com/home", activo = true))
        assertNull(tapado("x.com/home", activo = false))
        // Con o sin bloqueo: lo de los límites agotados o de 0 minutos hoy.
        assertEquals(Tapado(SHORTS, shorts0), tapado("m.youtube.com/shorts/abc", activo = false))
        assertNull(tapado("youtube.com/watch?v=1", activo = false))
        val agotado = hoy.copy(dia = DiaUso(ms = mapOf(YOUTUBE.clave to 15 * MIN)))
        assertEquals(
            Tapado(Objetivo.sitio("youtube.com"), YOUTUBE),
            tapadoALaVista(config, Listas.VACIAS, Direccion.leer("youtube.com/watch?v=1"), emptySet(), agotado),
        )
    }

    @Test
    fun queTaparDentroDeLasApps() {
        val reels = Limite(listOf(IG_APP, Objetivo.parte("instagram_reels")), grupo = "Reels", aperturas = 2).normalizado()
        val config = configCon(partes = listOf("youtube_shorts"), limites = listOf(reels))
        val hoy = UsoHoy(LUNES)
        assertEquals(Tapado(SHORTS, null), tapadoALaVista(config, bloqueadas(config, true), null, setOf("youtube_shorts"), hoy))
        assertNull(tapadoALaVista(config, bloqueadas(config, false), null, setOf("youtube_shorts"), hoy))
        assertNull(tapadoALaVista(config, bloqueadas(config, false), null, setOf("instagram_reels"), hoy))
        assertEquals(setOf("youtube_shorts"), partesBloqueadas(config, bloqueadas(config, true), hoy))
        assertEquals(emptySet<String>(), partesBloqueadas(config, bloqueadas(config, false), hoy))
        // Sin aperturas (y más de un minuto fuera), el límite tapa la parte.
        val sinAperturas = hoy.copy(dia = DiaUso(aperturas = mapOf(reels.clave to 2)))
        assertEquals(
            Tapado(Objetivo.parte("instagram_reels"), reels),
            tapadoALaVista(config, bloqueadas(config, false), null, setOf("instagram_reels"), sinAperturas),
        )
        assertEquals(setOf("instagram_reels"), partesBloqueadas(config, bloqueadas(config, false), sinAperturas))
    }

    @Test
    fun cuandoHayQueMirarElNavegador() {
        val hoy = UsoHoy(LUNES)
        fun mirar(c: Config, activo: Boolean) = hayQueMirarNavegador(c, bloqueadas(c, activo), hoy)
        // Con un sitio entero en las listas durante un bloqueo, también: se tapa con la pantalla de bloqueo.
        assertTrue(mirar(configCon(sitios = listOf("x.com")), true))
        assertFalse(mirar(configCon(sitios = listOf("x.com")), false))
        assertTrue(mirar(configCon(sitios = listOf("reddit.com/r/popular")), true))
        assertFalse(mirar(configCon(sitios = listOf("reddit.com/r/popular")), false))
        assertTrue(mirar(configCon(partes = listOf("facebook_reels")), true))
        assertTrue(mirar(Config(limites = listOf(Limite.simple(SHORTS, minutos = 0))), false))
        assertFalse(mirar(Config(limites = listOf(Limite.simple(IG_APP, minutos = 0))), false))
        assertFalse(mirar(Config(limites = listOf(YOUTUBE)), false))
    }

    // ---------- aflojar ----------

    @Test
    fun soloSePuedeAflojarSinBloqueoYSinChoques() {
        val hoy = UsoHoy(LUNES)
        assertTrue(sePuedeAflojar(INSTAGRAM, bloqueoActivo = false, hoy = hoy))
        assertFalse(sePuedeAflojar(INSTAGRAM, bloqueoActivo = true, hoy = hoy))
        val agotado = hoy.copy(dia = DiaUso(ms = mapOf(INSTAGRAM.clave to 30 * MIN)))
        assertFalse(sePuedeAflojar(INSTAGRAM, bloqueoActivo = false, hoy = agotado))
        assertTrue(sePuedeAflojar(YOUTUBE, bloqueoActivo = false, hoy = agotado))
        // Anotado como agotado (aunque hoy le quede: por ejemplo, porque se subió antes)...
        assertFalse(sePuedeAflojar(INSTAGRAM, false, hoy.copy(dia = DiaUso(agotados = setOf(INSTAGRAM.clave)))))
        // ...o porque bloqueó algo.
        assertFalse(sePuedeAflojar(INSTAGRAM, false, hoy.copy(dia = DiaUso(choques = setOf(INSTAGRAM.clave)))))
    }

    @Test
    fun ceroMinutosSeQuitaSiNoBloqueoNada() {
        val prohibido = Limite.simple(IG_APP, minutos = 0)
        val hoy = UsoHoy(LUNES)
        assertTrue(hoy.agotado(prohibido))
        assertTrue(sePuedeAflojar(prohibido, false, hoy))
        val conChoque = Historial(desde = LUNES).conChoque(LUNES, prohibido.clave)
        assertFalse(sePuedeAflojar(prohibido, false, UsoHoy(LUNES, conChoque.dia(LUNES))))
    }

    @Test
    fun endurecerSiempreAflojarSoloSiSePuede() {
        val bloqueo = true
        val hoy = UsoHoy(LUNES)
        assertTrue(sePuedeCambiar(null, INSTAGRAM, bloqueo, hoy))                     // crear
        assertTrue(sePuedeCambiar(INSTAGRAM, INSTAGRAM.copy(minutos = 20), bloqueo, hoy))   // bajar
        assertFalse(sePuedeCambiar(INSTAGRAM, INSTAGRAM.copy(minutos = 40), bloqueo, hoy))  // subir
        assertFalse(sePuedeCambiar(INSTAGRAM, null, bloqueo, hoy))                    // borrar
        assertTrue(sePuedeCambiar(INSTAGRAM, INSTAGRAM.copy(minutos = 40), false, hoy))
        assertTrue(sePuedeCambiar(INSTAGRAM, null, false, hoy))
    }

    @Test
    fun minutosDeUnLimite() {
        assertEquals(30, minutosElegidos("", "30", MAX_MINUTOS_LIMITE))
        assertEquals(23 * 60 + 59, minutosElegidos("23", "59", MAX_MINUTOS_LIMITE))
        assertNull(minutosElegidos("24", "0", MAX_MINUTOS_LIMITE))
        assertEquals(24 * 60, minutosElegidos("24", "0"))   // la sesión sí llega a 24 h
        assertNull(minutosElegidos("0", "0", MAX_MINUTOS_LIMITE))
        assertEquals(0, minutosElegidos("0", "0", MAX_MINUTOS_LIMITE, minimo = 0))   // 0: bloqueado todo el día
        assertEquals(0, minutosElegidos("", "0", MAX_MINUTOS_LIMITE, minimo = 0))
    }

    @Test
    fun aperturasDeUnLimite() {
        assertNull(aperturasElegidas(""))
        assertEquals(10, aperturasElegidas(" 10 "))
        assertEquals(-1, aperturasElegidas("0"))
        assertEquals(-1, aperturasElegidas("1000"))
        assertEquals(-1, aperturasElegidas("x"))
    }
}
