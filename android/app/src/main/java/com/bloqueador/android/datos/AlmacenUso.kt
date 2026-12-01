package com.bloqueador.android.datos

import android.content.Context
import android.content.SharedPreferences
import android.os.SystemClock
import com.bloqueador.android.dominio.CambioUso
import com.bloqueador.android.dominio.Config
import com.bloqueador.android.dominio.Direccion
import com.bloqueador.android.dominio.Estado
import com.bloqueador.android.dominio.Historial
import com.bloqueador.android.dominio.Limite
import com.bloqueador.android.dominio.Listas
import com.bloqueador.android.dominio.Objetivo
import com.bloqueador.android.dominio.Tapado
import com.bloqueador.android.dominio.UsoHoy
import com.bloqueador.android.dominio.hayQueMirarNavegador as mirarNavegador
import com.bloqueador.android.dominio.limitesQueBloquean
import com.bloqueador.android.dominio.objetivosAPausar as pausables
import com.bloqueador.android.dominio.partesBloqueadas as calcularPartesBloqueadas
import com.bloqueador.android.dominio.registrarUso
import com.bloqueador.android.dominio.sePuedePausar as puedePausar
import com.bloqueador.android.dominio.tapadoALaVista
import java.time.LocalDate
import java.util.concurrent.CopyOnWriteArrayList

/**
 * Historial de uso (tiempo y aperturas por día, de las últimas 8 semanas) de lo que está en las
 * listas de bloqueo de algún perfil o en algún límite: ni otras apps ni las páginas visitadas. Lo
 * registra el servicio de accesibilidad; lo leen la VPN (sitios sin tiempo) y la interfaz. También
 * guarda las pausas conscientes en curso (son estado, no ajustes).
 *
 * Se guarda en SharedPreferences cada tanto (si se midió algo) y en seguida si se acaba un
 * límite, si un límite bloquea algo, al empezar el día o al empezar o terminar una pausa, así que
 * si el proceso se cierra se pierden unos segundos. Cuándo estuvo a la vista por última vez cada
 * cosa (para contar las aperturas) solo se guarda en memoria.
 */
object AlmacenUso {
    private const val ARCHIVO = "bloqueador_uso"
    private const val CLAVE = "uso"
    private const val GUARDAR_CADA_MS = 30_000L

    /** El historial y las últimas vistas (SystemClock.elapsedRealtime), juntos para leerlos a la vez. */
    private class Memoria(val historial: Historial, val vistos: Map<String, Long>)

    @Volatile
    private var estado = Memoria(Historial(), emptyMap())

    private var prefs: SharedPreferences? = null
    private var guardadoEn = 0L
    private var sinGuardar = false
    private val oyentes = CopyOnWriteArrayList<() -> Unit>()

    /** Se llama desde BloqueadorApp.onCreate. Llamarlo varias veces no hace nada. */
    @Synchronized
    fun iniciar(context: Context) {
        if (prefs != null) return
        val p = context.applicationContext.getSharedPreferences(ARCHIVO, Context.MODE_PRIVATE)
        prefs = p
        val leido = Historial.desdeJson(p.getString(CLAVE, null))
        // La primera vez (sin historial) queda fijado desde cuándo hay historial. Las pausas
        // que terminaron mientras la app no corría se borran.
        val historial = leido.alDia(LocalDate.now()).sinPausasVencidas(System.currentTimeMillis())
        estado = Memoria(historial, emptyMap())
        if (historial != leido) guardar(historial)
    }

    /** El uso de hoy en este momento, con las pausas en curso. */
    fun hoy(): UsoHoy {
        val e = estado
        val fecha = LocalDate.now()
        return UsoHoy(
            fecha,
            e.historial.dia(fecha),
            e.vistos,
            SystemClock.elapsedRealtime(),
            e.historial.pausados(System.currentTimeMillis()),
        )
    }

    /** El historial, sin los días de hace más de 8 semanas. */
    fun historial(): Historial = estado.historial.alDia(LocalDate.now())

    /**
     * Registra que [aLaVista] (claves de objetivos) estuvo en pantalla los últimos [extraMs] ms
     * (0 si ese rato no cuenta) y anota los límites de [config] que se acabaron. Guarda cada
     * tanto, y en seguida si alguno se acabó (también avisa a los oyentes, por ejemplo a la VPN
     * para que bloquee el sitio).
     */
    fun registrar(config: Config, aLaVista: Set<String>, extraMs: Long): CambioUso {
        val cambio = synchronized(this) {
            val hoy = LocalDate.now()
            val ahora = SystemClock.elapsedRealtime()
            val previo = estado
            val pausados = previo.historial.pausados(System.currentTimeMillis())
            val c = registrarUso(previo.historial, previo.vistos, config.limites, aLaVista, extraMs, hoy, ahora, pausados)
            estado = Memoria(c.historial, c.vistos)
            if (aLaVista.isNotEmpty()) sinGuardar = true
            val diaNuevo = hoy !in previo.historial.dias
            if (c.agotados.isNotEmpty() || diaNuevo || (sinGuardar && ahora - guardadoEn >= GUARDAR_CADA_MS)) {
                guardar(c.historial)
            }
            c
        }
        if (cambio.agotados.isNotEmpty()) oyentes.forEach { it() }
        return cambio
    }

    /** Anota que [limite] bloqueó algo hoy: desde ahora no se puede aflojar hasta mañana. */
    fun anotarChoque(limite: Limite) {
        synchronized(this) {
            val hoy = LocalDate.now()
            val e = estado
            if (limite.clave in e.historial.dia(hoy).choques) return
            val historial = e.historial.conChoque(hoy, limite.clave)
            estado = Memoria(historial, e.vistos)
            guardar(historial)
        }
    }

    /** El uso de hoy de [de] pasa a [a] (al renombrar un límite compartido). */
    fun renombrar(de: String, a: String) {
        synchronized(this) {
            val e = estado
            val visto = e.vistos[de]
            val vistos = if (visto == null) e.vistos else e.vistos - de + (a to visto)
            val historial = e.historial.renombrado(LocalDate.now(), de, a)
            estado = Memoria(historial, vistos)
            guardar(historial)
        }
    }

    // ------------------------------------------------------------------- pausa consciente

    /** Las claves de los objetivos con una pausa consciente en curso. */
    fun pausados(): Set<String> = estado.historial.pausados(System.currentTimeMillis())

    /** Las pausas en curso: clave del objetivo -> cuándo terminan (ms desde 1970). */
    fun pausasActivas(): Map<String, Long> {
        val ahora = System.currentTimeMillis()
        return estado.historial.pausasActivas.filterValues { it > ahora }
    }

    /**
     * Lo que bloquean las listas ahora: las de los perfiles activos de [estado], sin lo pausado
     * (salvo lo que bloquean la sesión o el enfoque del Pomodoro). Vacías sin un bloqueo.
     */
    fun bloqueadas(estado: Estado): Listas = estado.bloqueadas(pausados())

    /** Lo mismo con el estado de [config] en este momento. */
    fun bloqueadas(config: Config): Listas = bloqueadas(config.estado())

    /** True si ahora se puede pausar [objetivo] (ver [puedePausar]). */
    fun sePuedePausar(config: Config, objetivo: Objetivo): Boolean = puedePausar(objetivo, config, config.estado(), hoy())

    /**
     * Pausa [objetivo] los minutos de la configuración, si todavía se puede (se vuelve a
     * comprobar aquí, con lo guardado), junto con lo bloqueado de su mismo servicio (ver
     * [pausables]): todo termina a la vez y cuenta como una sola pausa de hoy. Guarda en seguida y
     * avisa a los oyentes (la VPN deja de bloquear esos sitios). Devuelve lo pausado ([objetivo]
     * primero), o null si ya no se podía.
     */
    fun pausar(config: Config, objetivo: Objetivo): List<Objetivo>? {
        val pausados = synchronized(this) {
            val hoy = hoy()
            val objetivos = pausables(objetivo, config, config.estado(), hoy)
            if (objetivos.isEmpty()) return null
            val ahora = System.currentTimeMillis()
            val fin = ahora + config.pausa.minutos * 60_000L
            val e = estado
            // Los límites que bloqueaban algo de eso quedan "chocados": hoy ya no se pueden aflojar ni borrar.
            val choques = objetivos.flatMap { o -> limitesQueBloquean(o, config, hoy).map { it.clave } }.distinct()
            val historial = e.historial.sinPausasVencidas(ahora)
                .conPausa(LocalDate.now(), objetivos.map { it.clave }, fin, choques)
            estado = Memoria(historial, e.vistos)
            guardar(historial)
            objetivos
        }
        oyentes.forEach { it() }
        return pausados
    }

    /**
     * Borra las pausas que ya terminaron y, si había alguna, guarda y avisa a los oyentes (la VPN
     * vuelve a bloquear ese sitio). Lo llama el servicio de accesibilidad en cada revisión.
     */
    fun revisarPausas() {
        val borradas = synchronized(this) {
            val e = estado
            val historial = e.historial.sinPausasVencidas(System.currentTimeMillis())
            if (historial === e.historial) return
            estado = Memoria(historial, e.vistos)
            guardar(historial)
            true
        }
        if (borradas) oyentes.forEach { it() }
    }

    /** Llamar con el cerrojo (synchronized) o desde iniciar. */
    private fun guardar(h: Historial) {
        guardadoEn = SystemClock.elapsedRealtime()
        sinGuardar = false
        prefs?.edit()?.putString(CLAVE, h.aJson())?.apply()
    }

    // ------------------------------------------------------------------------ límites

    /** Límites de [config] que hoy bloquean lo suyo: agotados o de 0 minutos. */
    fun agotados(config: Config): List<Limite> {
        if (config.limites.isEmpty()) return emptyList()
        val hoy = hoy()
        return config.limites.filter { hoy.agotado(it) }
    }

    /** El límite agotado que bloquea la app [paquete], o null si no tiene, le queda o está pausada. */
    fun appAgotada(paquete: String, config: Config): Limite? {
        if (config.limites.isEmpty()) return null
        val app = Objetivo.app(paquete)
        val hoy = hoy()
        return config.limites.firstOrNull { it.incluye(app.clave) && hoy.bloquea(it, app) }
    }

    /**
     * Dominios de los sitios sin tiempo hoy (de límites agotados o de 0 minutos), salvo los
     * pausados. Solo sitios enteros: la VPN no puede bloquear una dirección con ruta.
     */
    fun sitiosAgotados(config: Config): Set<String> {
        if (config.limites.isEmpty()) return emptySet()
        val hoy = hoy()
        return config.limites.filter { hoy.agotado(it) }
            .flatMapTo(HashSet()) { l -> l.objetivos.filter { it.sitioEntero && it.clave !in hoy.pausados }.map { it.nombre } }
    }

    /**
     * Qué tapar de lo que se ve: la [direccion] del navegador o las [partes] reconocidas dentro de
     * una app, con las listas [bloqueadas] ahora (ver [tapadoALaVista]). Null si no hay nada que tapar.
     */
    fun tapado(config: Config, bloqueadas: Listas, direccion: Direccion?, partes: Set<String>): Tapado? =
        tapadoALaVista(config, bloqueadas, direccion, partes, hoy())

    /** Las partes que se bloquean en este momento (ver [calcularPartesBloqueadas]). */
    fun partesBloqueadas(config: Config, bloqueadas: Listas): Set<String> =
        if (config.partesMedidas.isEmpty()) emptySet() else calcularPartesBloqueadas(config, bloqueadas, hoy())

    /** True si en el navegador hay algo que tapar en este momento (ver [mirarNavegador]). */
    fun hayQueMirarNavegador(config: Config, bloqueadas: Listas): Boolean = mirarNavegador(config, bloqueadas, hoy())

    /**
     * Registra un oyente que se llama cuando se acaba un límite o empieza o termina una pausa.
     * Devuelve una función para darlo de baja.
     */
    fun escuchar(oyente: () -> Unit): () -> Unit {
        oyentes += oyente
        return { oyentes -= oyente }
    }
}
