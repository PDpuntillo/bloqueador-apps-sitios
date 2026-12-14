package com.bloqueador.android.dominio

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.time.LocalDate
import java.time.format.DateTimeParseException
import java.time.temporal.ChronoUnit

/** Se avisa cuando a un límite le quedan 5 minutos (si dura más de 10). */
const val AVISO_ANTES_MS = 5 * 60_000L

/**
 * Volver a algo después de estar fuera al menos este rato cuenta como una apertura nueva. Cambiar
 * de app y volver antes es la misma apertura. Con el tope de aperturas alcanzado, un límite queda
 * agotado cuando lo que limita lleva este rato fuera de la pantalla.
 */
const val PAUSA_APERTURA_MS = 60_000L

/** Días de historial que se guardan (8 semanas, hoy incluido). */
const val DIAS_HISTORIAL = 56

/**
 * El uso de un día. Las claves son las de los objetivos ("app:...", "sitio:...") y las de los
 * límites compartidos ("grupo:Redes"). Solo se mide lo que está en las listas de bloqueo o en
 * algún límite: ni otras apps ni las páginas visitadas.
 */
data class DiaUso(
    val ms: Map<String, Long> = emptyMap(),       // tiempo en primer plano
    val aperturas: Map<String, Int> = emptyMap(),
    /** Límites con tope (más de 0 minutos, o de aperturas) que se acabaron: rompen la racha. */
    val agotados: Set<String> = emptySet(),
    /** Límites que bloquearon algo (también los de 0 minutos). */
    val choques: Set<String> = emptySet(),
    /** Pausas conscientes usadas este día. */
    val pausas: Int = 0,
    /**
     * Tiempo en que algo medido estuvo a la vista, contado una vez por revisión aunque coincidan
     * varios objetivos (youtube.com/shorts es sitio y parte a la vez). Null en los días de antes.
     */
    val total: Long? = null,
) {
    fun usadosMs(clave: String): Long = ms[clave] ?: 0L

    fun abiertas(clave: String): Int = aperturas[clave] ?: 0

    /**
     * Tiempo total de lo medido, para el gráfico: [total] o, en los días de antes, la suma de los
     * objetivos sin los grupos (que repetirían el tiempo de sus objetivos).
     */
    val totalMs: Long get() = total ?: sumaMs

    /** La suma del tiempo de cada objetivo, sin los grupos. Cuenta dos veces lo que se vio a la vez. */
    private val sumaMs: Long get() = ms.entries.sumOf { (clave, valor) -> if (clave.startsWith(PREFIJO_GRUPO)) 0L else valor }

    /** True si este día rompió la racha: se acabó algún límite con tope. */
    val rompeRacha: Boolean get() = agotados.isNotEmpty()

    /** El uso de [de] pasa a [a] (al renombrar un límite compartido). Si [a] ya tenía uso, se suma. */
    fun renombrado(de: String, a: String): DiaUso {
        if (de == a) return this
        fun <V> moverValor(m: Map<String, V>, suma: (V, V) -> V): Map<String, V> {
            val v = m[de] ?: return m
            val previo = m[a]
            return m - de + (a to if (previo == null) v else suma(previo, v))
        }
        fun moverClave(s: Set<String>) = if (de in s) s - de + a else s
        return copy(
            ms = moverValor(ms) { x, y -> x + y },
            aperturas = moverValor(aperturas) { x, y -> x + y },
            agotados = moverClave(agotados),
            choques = moverClave(choques),
        )
    }

    fun aJson(): JSONObject {
        val tiempos = JSONObject()
        ms.forEach { (clave, valor) -> tiempos.put(clave, valor) }
        val veces = JSONObject()
        aperturas.forEach { (clave, valor) -> veces.put(clave, valor) }
        val o = JSONObject()
            .put("ms", tiempos)
            .put("aperturas", veces)
            .put("agotados", JSONArray(agotados.sorted()))
            .put("choques", JSONArray(choques.sorted()))
            .put("pausas", pausas)
        total?.let { o.put("total", it) }
        return o
    }

    companion object {
        fun desdeJson(o: JSONObject): DiaUso = DiaUso(
            ms = leerNumeros(o.optJSONObject("ms")) { v, c -> v.optLong(c, 0L) },
            aperturas = leerNumeros(o.optJSONObject("aperturas")) { v, c -> v.optInt(c, 0) },
            agotados = leerClaves(o.optJSONArray("agotados")),
            choques = leerClaves(o.optJSONArray("choques")),
            pausas = o.optInt("pausas", 0).coerceAtLeast(0),
            total = if (o.isNull("total")) null else o.optLong("total", 0L).coerceAtLeast(0L),
        )

        /** Los valores mayores que cero de [valores]. */
        internal fun <N : Number> leerNumeros(valores: JSONObject?, leer: (JSONObject, String) -> N): Map<String, N> {
            if (valores == null) return emptyMap()
            val m = HashMap<String, N>()
            for (clave in valores.keys()) {
                val v = leer(valores, clave)
                if (v.toLong() > 0L) m[clave] = v
            }
            return m
        }

        private fun leerClaves(a: JSONArray?): Set<String> {
            if (a == null) return emptySet()
            return (0 until a.length()).mapNotNull { i -> a.optString(i, "").takeIf { it.isNotEmpty() } }.toSet()
        }
    }
}

/**
 * Historial de uso: un [DiaUso] por día, de los últimos [DIAS_HISTORIAL] días. Cada día empieza de
 * cero a las 00:00 porque es otra entrada. [desde] es el primer día con historial (para no
 * inventar rachas) y [mejorRacha], la racha más larga hasta ahora. [pausasActivas] son las pausas
 * conscientes en curso: clave del objetivo -> cuándo terminan (ms desde 1970). Son estado, no
 * ajustes: por eso van aquí y no en la configuración.
 */
data class Historial(
    val desde: LocalDate? = null,
    val mejorRacha: Int = 0,
    val dias: Map<LocalDate, DiaUso> = emptyMap(),
    val pausasActivas: Map<String, Long> = emptyMap(),
) {
    fun dia(fecha: LocalDate): DiaUso = dias[fecha] ?: DiaUso()

    fun conDia(fecha: LocalDate, dia: DiaUso): Historial = copy(dias = dias + (fecha to dia))

    /**
     * Con [desde] fijado (si falta, el primer día guardado o [hoy]) y sin los días de antes de
     * los últimos [DIAS_HISTORIAL]. Si un día borrado rompió la racha, [desde] pasa al día
     * siguiente: la racha no puede empezar antes.
     */
    fun alDia(hoy: LocalDate): Historial {
        val primero = hoy.minusDays(DIAS_HISTORIAL - 1L)
        val viejos = dias.keys.filter { it.isBefore(primero) }
        if (desde != null && viejos.isEmpty()) return this
        var inicio = desde ?: dias.keys.filter { !it.isAfter(hoy) }.minOrNull() ?: hoy
        val ultimoMalo = viejos.filter { dias.getValue(it).rompeRacha }.maxOrNull()
        if (ultimoMalo != null && ultimoMalo.plusDays(1).isAfter(inicio)) inicio = ultimoMalo.plusDays(1)
        return copy(desde = inicio, dias = dias - viejos.toSet())
    }

    /**
     * Días seguidos sin que se acabe ningún límite con tope, hasta [hoy] inclusive (hoy cuenta
     * mientras no se acabe nada). Los límites de 0 minutos no la rompen: son prohibiciones.
     */
    fun racha(hoy: LocalDate): Int {
        var inicio = desde ?: return 0
        val ultimoMalo = dias.filter { (fecha, dia) -> !fecha.isAfter(hoy) && dia.rompeRacha }.keys.maxOrNull()
        if (ultimoMalo != null && ultimoMalo.plusDays(1).isAfter(inicio)) inicio = ultimoMalo.plusDays(1)
        if (inicio.isAfter(hoy)) return 0
        return ChronoUnit.DAYS.between(inicio, hoy).toInt() + 1
    }

    /** Con [mejorRacha] actualizada si la racha actual la supera. */
    fun conMejorRacha(hoy: LocalDate): Historial {
        val actual = racha(hoy)
        return if (actual > mejorRacha) copy(mejorRacha = actual) else this
    }

    /** Los [n] días hasta [hoy] inclusive, del más viejo al más nuevo (vacíos si no hay datos). */
    fun ultimos(hoy: LocalDate, n: Int = 7): List<Pair<LocalDate, DiaUso>> =
        (n - 1 downTo 0).map { hoy.minusDays(it.toLong()) }.map { it to dia(it) }

    /**
     * Promedio por día del tiempo de [clave] en los [n] días hasta [hoy] inclusive. No cuenta los
     * días de antes de [desde], cuando todavía no se medía.
     */
    fun promedioMs(clave: String, hoy: LocalDate, n: Int = 7): Long {
        val inicio = desde ?: hoy
        val dias = ultimos(hoy, n).filter { !it.first.isBefore(inicio) }
        if (dias.isEmpty()) return 0L
        return dias.sumOf { it.second.usadosMs(clave) } / dias.size
    }

    /** Con [clave] entre los límites que hoy bloquearon algo. */
    fun conChoque(hoy: LocalDate, clave: String): Historial {
        val h = alDia(hoy)
        val d = h.dia(hoy)
        return if (clave in d.choques) h else h.conDia(hoy, d.copy(choques = d.choques + clave))
    }

    /** Con el uso de hoy de [de] pasado a [a] (al renombrar un límite compartido). */
    fun renombrado(hoy: LocalDate, de: String, a: String): Historial {
        val h = alDia(hoy)
        return h.conDia(hoy, h.dia(hoy).renombrado(de, a))
    }

    /** Las claves pausadas en [ahoraMs] (ms desde 1970): las pausas que todavía no terminaron. */
    fun pausados(ahoraMs: Long): Set<String> = pausasActivas.filterValues { it > ahoraMs }.keys

    /** Sin las pausas que ya terminaron en [ahoraMs]. */
    fun sinPausasVencidas(ahoraMs: Long): Historial {
        val vigentes = pausasActivas.filterValues { it > ahoraMs }
        return if (vigentes.size == pausasActivas.size) this else copy(pausasActivas = vigentes)
    }

    /**
     * Con [clave] pausada hasta [finMs] (ms desde 1970) y una pausa más usada [hoy]. [choques] son
     * los límites que la bloqueaban: quedan como "chocados" hoy, así no se puede pausar algo y
     * después borrar su límite.
     */
    fun conPausa(hoy: LocalDate, clave: String, finMs: Long, choques: Collection<String> = emptyList()): Historial =
        conPausa(hoy, listOf(clave), finMs, choques)

    /**
     * Como el anterior, con varias [claves] (las de un servicio, ver objetivosAPausar) pausadas
     * hasta [finMs]: cuenta como una sola pausa.
     */
    fun conPausa(hoy: LocalDate, claves: Collection<String>, finMs: Long, choques: Collection<String> = emptyList()): Historial {
        val h = alDia(hoy)
        val d = h.dia(hoy)
        return h.conDia(hoy, d.copy(pausas = d.pausas + 1, choques = d.choques + choques))
            .copy(pausasActivas = h.pausasActivas + claves.associateWith { finMs })
    }

    fun aJson(): String {
        val porDia = JSONObject()
        dias.toSortedMap().forEach { (fecha, dia) -> porDia.put(fecha.toString(), dia.aJson()) }
        val pausas = JSONObject()
        pausasActivas.toSortedMap().forEach { (clave, fin) -> pausas.put(clave, fin) }
        return JSONObject()
            .put("desde", desde?.toString() ?: JSONObject.NULL)
            .put("mejor_racha", mejorRacha)
            .put("dias", porDia)
            .put("pausas_activas", pausas)
            .toString()
    }

    companion object {
        /**
         * Lee el historial guardado. Acepta también el formato viejo, que solo guardaba un día:
         * {"fecha": "2026-11-30", "ms": {...}}. Si el texto falta o está dañado, devuelve uno vacío.
         */
        fun desdeJson(texto: String?): Historial {
            if (texto.isNullOrBlank()) return Historial()
            return try {
                val o = JSONObject(texto)
                val porDia = o.optJSONObject("dias")
                if (porDia == null) {
                    val fecha = leerFecha(o.optString("fecha", "")) ?: return Historial()
                    val dia = DiaUso(ms = DiaUso.leerNumeros(o.optJSONObject("ms")) { v, c -> v.optLong(c, 0L) })
                    return Historial(desde = fecha, dias = mapOf(fecha to dia))
                }
                val dias = HashMap<LocalDate, DiaUso>()
                for (clave in porDia.keys()) {
                    val fecha = leerFecha(clave) ?: continue
                    dias[fecha] = DiaUso.desdeJson(porDia.optJSONObject(clave) ?: continue)
                }
                Historial(
                    desde = if (o.isNull("desde")) null else leerFecha(o.optString("desde", "")),
                    mejorRacha = o.optInt("mejor_racha", 0).coerceAtLeast(0),
                    dias = dias,
                    pausasActivas = DiaUso.leerNumeros(o.optJSONObject("pausas_activas")) { v, c -> v.optLong(c, 0L) },
                )
            } catch (e: JSONException) {
                Historial()
            }
        }

        private fun leerFecha(texto: String): LocalDate? = try {
            LocalDate.parse(texto)
        } catch (e: DateTimeParseException) {
            null
        }
    }
}

/**
 * El uso de hoy visto en un momento: la [fecha], su [dia] y cuándo estuvo a la vista por última
 * vez cada clave ([vistos], en ms de un reloj que no salta, igual que [ahoraMs]). Con eso se sabe
 * qué le queda a cada límite y si está agotado. [pausados] son las claves de los objetivos con una
 * pausa consciente en curso: ningún límite, horario ni sesión los bloquea mientras dure (solo el
 * enfoque del Pomodoro). Es inmutable: lo leen a la vez el servicio de accesibilidad, la VPN y la
 * interfaz.
 */
data class UsoHoy(
    val fecha: LocalDate,
    val dia: DiaUso = DiaUso(),
    val vistos: Map<String, Long> = emptyMap(),
    val ahoraMs: Long = 0L,
    val pausados: Set<String> = emptySet(),
) {
    fun usadosMs(l: Limite): Long = dia.usadosMs(l.clave)

    fun abiertas(l: Limite): Int = dia.abiertas(l.clave)

    /** Tiempo permitido hoy, o null si hoy no tiene tope de tiempo. */
    fun topeMs(l: Limite): Long? = l.minutosDe(fecha)?.let { it * 60_000L }

    /** Aperturas permitidas hoy, o null si hoy no tiene tope de aperturas. */
    fun topeAperturas(l: Limite): Int? = l.aperturasDe(fecha)

    /** Tiempo que le queda hoy, o null si hoy no tiene tope de tiempo. */
    fun restantesMs(l: Limite): Long? = topeMs(l)?.let { maxOf(0L, it - usadosMs(l)) }

    /** True si [clave] lleva al menos [PAUSA_APERTURA_MS] fuera de la pantalla (o no se vio). */
    fun fuera(clave: String): Boolean {
        val visto = vistos[clave] ?: return true
        return ahoraMs - visto >= PAUSA_APERTURA_MS
    }

    /** True si hoy tiene 0 minutos: bloqueado todo el día. */
    fun bloqueadoTodoElDia(l: Limite): Boolean = topeMs(l) == 0L

    fun agotadoPorTiempo(l: Limite): Boolean = restantesMs(l) == 0L

    /**
     * True si se usaron todas las aperturas de hoy y lo limitado lleva el rato de
     * [PAUSA_APERTURA_MS] fuera de la pantalla: la última apertura no se corta.
     */
    fun agotadoPorAperturas(l: Limite): Boolean {
        val tope = topeAperturas(l) ?: return false
        return abiertas(l) >= tope && fuera(l.clave)
    }

    /** True si el límite bloquea sus objetivos hasta las 00:00 (también si hoy tiene 0 minutos). */
    fun agotado(l: Limite): Boolean = agotadoPorTiempo(l) || agotadoPorAperturas(l)

    /** True si [l] bloquea ahora [objetivo]: está agotado y el objetivo no está pausado. */
    fun bloquea(l: Limite, objetivo: Objetivo): Boolean = objetivo.clave !in pausados && agotado(l)

    /** True si se acabó un tope que se podía usar (no uno de 0 minutos): eso rompe la racha. */
    fun agotadoConTope(l: Limite): Boolean {
        val tope = topeMs(l)
        return (tope != null && tope > 0L && usadosMs(l) >= tope) || agotadoPorAperturas(l)
    }

    /** True mientras se usa la última apertura de hoy. */
    fun enUltimaApertura(l: Limite): Boolean {
        val tope = topeAperturas(l) ?: return false
        return abiertas(l) >= tope && !fuera(l.clave)
    }
}

/**
 * Resultado de registrar el uso: el historial y las últimas vistas nuevos, y los avisos. [agotados]
 * son los límites que se acabaron en este paso (por tiempo, o por aperturas al pasar la pausa),
 * [porAgotarse] los que llegaron a 5 minutos y [ultimaApertura] los que acaban de empezar la última
 * apertura de hoy.
 */
data class CambioUso(
    val historial: Historial,
    val vistos: Map<String, Long>,
    val agotados: List<Limite> = emptyList(),
    val porAgotarse: List<Limite> = emptyList(),
    val ultimaApertura: List<Limite> = emptyList(),
)

/**
 * Registra que [aLaVista] (claves de objetivos) estuvo en pantalla los últimos [extraMs] ms (0 si
 * ese rato no cuenta), con [ahoraMs] en el reloj de [vistos].
 *
 * - Suma el tiempo a cada objetivo y, una sola vez, a cada límite compartido que tenga alguno a la
 *   vista (aunque haya varios a la vez), y también una sola vez al total del día.
 * - Cuenta una apertura si la clave vuelve después de [PAUSA_APERTURA_MS] fuera, o si es la primera
 *   vez en el día.
 * - Lo que tapa un límite agotado no suma nada: una apertura nueva con el tope alcanzado se bloquea.
 *   Lo [pausados] (con una pausa consciente en curso) no está tapado: su tiempo suma igual a sus
 *   límites, pero un límite agotado sigue agotado (no cuenta aperturas ni renueva la gracia de 60 s).
 * - Anota en el día los límites con tope que se acabaron (los revisa todos, no solo los que están
 *   a la vista, porque el de aperturas se acaba al pasar la pausa) y actualiza la mejor racha.
 */
fun registrarUso(
    historial: Historial,
    vistos: Map<String, Long>,
    limites: List<Limite>,
    aLaVista: Set<String>,
    extraMs: Long,
    hoy: LocalDate,
    ahoraMs: Long,
    pausados: Set<String> = emptySet(),
): CambioUso {
    var h = historial.alDia(hoy)
    val diaAntes = h.dia(hoy)
    val antes = UsoHoy(hoy, diaAntes, vistos, ahoraMs, pausados)

    val agotadosAntes = limites.filter { antes.agotado(it) }
    val tapados = HashSet<String>()
    agotadosAntes.forEach { l -> l.objetivos.filter { it.clave !in pausados }.mapTo(tapados) { it.clave } }
    val objetivos = aLaVista - tapados
    val claves = LinkedHashSet<String>(objetivos)
    limites.filter { l -> l.compartido && l.objetivos.any { it.clave in objetivos } }.mapTo(claves) { it.clave }
    // Un límite agotado solo puede estar a la vista por algo pausado: suma el tiempo, pero no
    // cuenta aperturas ni renueva su vista (la gracia de 60 s), así sigue agotado y tapando lo
    // demás (en un compartido, los otros objetivos).
    val soloTiempo = agotadosAntes.mapTo(HashSet()) { it.clave }

    val ms = HashMap(diaAntes.ms)
    val aperturas = HashMap(diaAntes.aperturas)
    // Las vistas de hace más de la pausa no cambian nada (cuentan como "fuera"): no se guardan.
    val nuevosVistos = HashMap<String, Long>()
    vistos.forEach { (clave, visto) -> if (ahoraMs - visto < PAUSA_APERTURA_MS) nuevosVistos[clave] = visto }
    val abiertas = HashSet<String>()
    for (clave in claves) {
        if (clave !in soloTiempo) {
            if (antes.dia.abiertas(clave) == 0 || antes.fuera(clave)) {
                aperturas[clave] = (aperturas[clave] ?: 0) + 1
                abiertas += clave
            }
            nuevosVistos[clave] = ahoraMs
        }
        if (extraMs > 0L) ms[clave] = (ms[clave] ?: 0L) + extraMs
    }
    // El día en que se empieza a guardar el total, arranca con lo que sumaban sus objetivos.
    val total = if (extraMs > 0L && objetivos.isNotEmpty()) diaAntes.totalMs + extraMs else diaAntes.total
    var dia = diaAntes.copy(ms = ms, aperturas = aperturas, total = total)
    val despues = UsoHoy(hoy, dia, nuevosVistos, ahoraMs, pausados)

    val porAgotarse = mutableListOf<Limite>()
    val ultimaApertura = mutableListOf<Limite>()
    for (l in limites) {
        if (l.clave !in claves) continue
        val tope = despues.topeMs(l)
        val quedaban = antes.restantesMs(l)
        val quedan = despues.restantesMs(l)
        if (tope != null && tope > 2 * AVISO_ANTES_MS && quedaban != null && quedan != null &&
            quedaban > AVISO_ANTES_MS && quedan in 1L..AVISO_ANTES_MS
        ) {
            porAgotarse += l
        }
        val topeAperturas = despues.topeAperturas(l)
        if (l.clave in abiertas && topeAperturas != null && despues.abiertas(l) == topeAperturas) ultimaApertura += l
    }

    val agotados = limites.filter { despues.agotadoConTope(it) && it.clave !in dia.agotados }
    if (agotados.isNotEmpty()) dia = dia.copy(agotados = dia.agotados + agotados.map { it.clave })
    h = h.conDia(hoy, dia).conMejorRacha(hoy)
    return CambioUso(h, nuevosVistos, agotados, porAgotarse, ultimaApertura)
}

/**
 * Las claves de lo medido que está a la vista con [paquete] en primer plano: la app, lo que muestra
 * su barra de direcciones ([direccion], si es un navegador: sitios, direcciones con ruta y partes)
 * y las partes que se reconocieron dentro de la app ([partesEnApp]). No cuenta lo que tapan las
 * listas [bloqueadas] en este momento (las de los perfiles activos sin lo pausado; vacías sin un
 * bloqueo): no se está usando, y no debe gastar el tiempo ni las aperturas de un límite.
 */
fun objetivosALaVista(
    config: Config,
    paquete: String,
    direccion: Direccion?,
    partesEnApp: Set<String> = emptySet(),
    bloqueadas: Listas = Listas.VACIAS,
): Set<String> {
    if (paquete in bloqueadas.apps) return emptySet()
    val visible = direccion?.takeUnless { tapaLaDireccion(bloqueadas, it) }
    val partes = partesEnApp - bloqueadas.partes.toSet()
    val claves = LinkedHashSet<String>()
    for (o in config.medidos) {
        val esta = when (o.tipo) {
            TipoObjetivo.APP -> o.nombre == paquete
            TipoObjetivo.SITIO -> visible != null && o.seVeEn(visible)
            TipoObjetivo.PARTE -> o.nombre in partes || (visible != null && o.seVeEn(visible))
        }
        if (esta) claves += o.clave
    }
    return claves
}

/** True si las listas [bloqueadas] tapan [direccion]: es de uno de sus sitios (con o sin ruta) o de una de sus partes. */
private fun tapaLaDireccion(bloqueadas: Listas, direccion: Direccion): Boolean =
    bloqueadas.sitios.any { direccion.esDe(it) } || bloqueadas.partes.any { parteEnDireccion(it, direccion) }

/**
 * Lo que hay que tapar de lo que se ve: [objetivo], lo bloqueado (su nombre va en la pantalla de
 * bloqueo, y es lo que se pausaría), y [limite], el límite que lo bloquea (null si son las listas
 * del bloqueo activo).
 */
data class Tapado(val objetivo: Objetivo, val limite: Limite?)

/**
 * Qué tapar de lo que muestra la app en primer plano (las apps enteras las bloquea aparte el
 * servicio): con [direccion], la del navegador; con [partesEnApp], las partes reconocidas dentro
 * de la app. Primero lo de las listas [bloqueadas] (las de los perfiles activos sin lo pausado:
 * sitios, con o sin ruta, y partes; los sitios enteros también los bloquea la VPN, pero así se ve
 * la pantalla de bloqueo, que ofrece la pausa consciente) y después lo de los límites agotados o
 * de 0 minutos hoy (sitios, con o sin ruta, y partes), salvo lo pausado. Null si no hay nada que tapar.
 */
fun tapadoALaVista(config: Config, bloqueadas: Listas, direccion: Direccion?, partesEnApp: Set<String>, hoy: UsoHoy): Tapado? {
    if (direccion == null && partesEnApp.isEmpty()) return null
    fun seVe(o: Objetivo): Boolean = when (o.tipo) {
        TipoObjetivo.APP -> false
        TipoObjetivo.SITIO -> direccion != null && o.seVeEn(direccion)
        TipoObjetivo.PARTE -> o.nombre in partesEnApp || (direccion != null && o.seVeEn(direccion))
    }
    bloqueadas.sitios.firstOrNull { seVe(Objetivo.sitio(it)) }?.let { return Tapado(Objetivo.sitio(it), null) }
    bloqueadas.partes.firstOrNull { seVe(Objetivo.parte(it)) }?.let { return Tapado(Objetivo.parte(it), null) }
    for (l in config.limites) {
        if (!hoy.agotado(l)) continue
        l.objetivos.firstOrNull { it.clave !in hoy.pausados && seVe(it) }?.let { return Tapado(it, l) }
    }
    return null
}

/**
 * Las partes que se bloquean en este momento: las de las listas [bloqueadas] y las de los límites
 * agotados o de 0 minutos hoy (salvo las pausadas). Con esto el servicio sabe si vale la pena
 * vigilar la app que está a la vista.
 */
fun partesBloqueadas(config: Config, bloqueadas: Listas, hoy: UsoHoy): Set<String> {
    val partes = LinkedHashSet<String>(bloqueadas.partes)
    for (l in config.limites) {
        val suyas = l.objetivos.filter { it.tipo == TipoObjetivo.PARTE && it.clave !in hoy.pausados }
        if (suyas.isNotEmpty() && hoy.agotado(l)) suyas.mapTo(partes) { it.nombre }
    }
    return partes
}

/**
 * True si en el navegador hay algo que tapar en este momento: sitios o partes de las listas
 * [bloqueadas], o sitios y partes de un límite agotado o de 0 minutos hoy (salvo lo pausado).
 */
fun hayQueMirarNavegador(config: Config, bloqueadas: Listas, hoy: UsoHoy): Boolean =
    bloqueadas.partes.isNotEmpty() || bloqueadas.sitios.isNotEmpty() ||
        config.limites.any { l -> l.objetivos.any { it.tipo != TipoObjetivo.APP && it.clave !in hoy.pausados } && hoy.agotado(l) }

/** Los límites de [config] con algún objetivo en [aLaVista]. */
fun limitesEnUso(config: Config, aLaVista: Set<String>): List<Limite> =
    if (aLaVista.isEmpty()) emptyList() else config.limites.filter { l -> l.objetivos.any { it.clave in aLaVista } }

/** Una fila de la tabla del historial: un objetivo o un grupo, con su tiempo de hoy, su promedio y sus aperturas de hoy. */
data class FilaHistorial(val clave: String, val hoyMs: Long, val promedioMs: Long, val aperturasHoy: Int)

/**
 * Lo que mide [config] (objetivos y límites compartidos) que se usó en los últimos 7 días, lo
 * más usado hoy primero. Lo que ya no está en las listas ni en los límites no aparece.
 */
fun filasHistorial(config: Config, historial: Historial, hoy: LocalDate): List<FilaHistorial> {
    val claves = config.medidos.map { it.clave } + config.limites.filter { it.compartido }.map { it.clave }
    val semana = historial.ultimos(hoy).map { it.second }
    val dia = historial.dia(hoy)
    return claves
        .filter { clave -> semana.any { it.usadosMs(clave) > 0L || it.abiertas(clave) > 0 } }
        .map { FilaHistorial(it, dia.usadosMs(it), historial.promedioMs(it, hoy), dia.abiertas(it)) }
        .sortedWith(compareByDescending<FilaHistorial> { it.hoyMs }.thenByDescending { it.promedioMs }.thenBy { it.clave })
}

/**
 * Aflojar [limite] (subirlo, quitarle objetivos o borrarlo) solo se puede sin un bloqueo activo y
 * si hoy no se acabó ni bloqueó nada: así no se puede aflojar justo cuando molesta. Uno de 0
 * minutos que hoy no bloqueó nada sí se puede quitar, para que no quede una trampa sin salida.
 */
fun sePuedeAflojar(limite: Limite, bloqueoActivo: Boolean, hoy: UsoHoy): Boolean =
    !bloqueoActivo && limite.clave !in hoy.dia.agotados && limite.clave !in hoy.dia.choques &&
        !hoy.agotadoConTope(limite)

/**
 * True si se puede guardar [nuevo] en lugar de [anterior] (null: es un límite nuevo) o borrar
 * [anterior] ([nuevo] null). Endurecer se puede siempre; aflojar, solo si [sePuedeAflojar].
 */
fun sePuedeCambiar(anterior: Limite?, nuevo: Limite?, bloqueoActivo: Boolean, hoy: UsoHoy): Boolean =
    anterior == null || !afloja(anterior, nuevo) || sePuedeAflojar(anterior, bloqueoActivo, hoy)
