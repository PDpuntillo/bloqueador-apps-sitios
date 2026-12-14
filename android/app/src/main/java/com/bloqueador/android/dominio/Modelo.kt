package com.bloqueador.android.dominio

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeParseException

/** Nombres cortos de los días. Índice 0 = lunes ... 6 = domingo (igual que en la versión de Windows). */
val DIAS = listOf("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")

private val HORA = Regex("""^([01]?\d|2[0-3]):([0-5]\d)$""")

/** "9:00" -> "09:00". Devuelve null si el texto no es una hora HH:MM válida. */
fun normalizarHora(texto: String): String? {
    val m = HORA.matchEntire(texto.trim()) ?: return null
    return m.groupValues[1].toInt().toString().padStart(2, '0') + ":" + m.groupValues[2]
}

internal fun minutos(hhmm: String): Int {
    val (h, m) = hhmm.split(":")
    return h.toInt() * 60 + m.toInt()
}

/** Día de la semana como índice: 0 = lunes ... 6 = domingo. */
fun indiceDia(momento: LocalDateTime): Int = momento.dayOfWeek.value - 1

/** Hora local del teléfono -> instante (no cambia si después cambia la zona horaria). */
fun aInstante(momento: LocalDateTime, zona: ZoneId = ZoneId.systemDefault()): Instant =
    momento.atZone(zona).toInstant()

/** Instante -> hora local del teléfono, con la zona horaria de este momento. */
fun aLocal(instante: Instant, zona: ZoneId = ZoneId.systemDefault()): LocalDateTime =
    LocalDateTime.ofInstant(instante, zona)

private const val MINUTOS_SEMANA = 7 * 24 * 60

data class Horario(
    val dias: Set<Int>,   // 0 = lunes ... 6 = domingo
    val inicio: String,   // "HH:MM"
    val fin: String,      // "HH:MM". Si fin <= inicio, termina al día siguiente.
    val perfil: String = PERFIL_PRINCIPAL,   // el perfil cuyas listas bloquea
) {
    /** Si el horario está activo en [ahora], devuelve cuándo termina; si no, null. */
    fun finActual(ahora: LocalDateTime): LocalDateTime? {
        val ini = minutos(inicio)
        val f = minutos(fin)
        val m = ahora.hour * 60 + ahora.minute
        val hoy = indiceDia(ahora)
        val medianoche = ahora.toLocalDate().atStartOfDay()
        if (ini < f) {
            return if (hoy in dias && m >= ini && m < f) medianoche.plusMinutes(f.toLong()) else null
        }
        // Cruza la medianoche (ej. 22:00 -> 07:00), o dura 24 h si inicio == fin.
        if (hoy in dias && m >= ini) return medianoche.plusDays(1).plusMinutes(f.toLong())
        if ((hoy + 6) % 7 in dias && m < f) return medianoche.plusMinutes(f.toLong())
        return null
    }

    /** Próximo momento (estrictamente después de [ahora]) en que empieza este horario. */
    fun proximoInicio(ahora: LocalDateTime): LocalDateTime? {
        val ini = minutos(inicio).toLong()
        for (d in 0L..7L) {
            val dia = ahora.toLocalDate().plusDays(d)
            if (dia.dayOfWeek.value - 1 in dias) {
                val momento = dia.atStartOfDay().plusMinutes(ini)
                if (momento.isAfter(ahora)) return momento
            }
        }
        return null
    }

    fun describir(): String {
        val orden = dias.sorted()
        val textoDias = when (orden) {
            (0..6).toList() -> "Todos los días"
            listOf(0, 1, 2, 3, 4) -> "Lun a Vie"
            listOf(5, 6) -> "Sáb y Dom"
            else -> orden.joinToString(", ") { DIAS[it] }
        }
        val horas = when {
            inicio == fin && inicio == "00:00" -> "todo el día"
            inicio == fin -> "24 h desde las $inicio"
            minutos(fin) < minutos(inicio) -> "$inicio → $fin del día siguiente"
            else -> "$inicio → $fin"
        }
        return "$textoDias  ·  $horas"
    }
}

/** Por qué está activo un perfil (y el bloqueo). */
const val MOTIVO_SESION = "sesión"
const val MOTIVO_HORARIO = "horario"
const val MOTIVO_POMODORO = "Pomodoro"

data class Estado(
    val activo: Boolean,
    /**
     * Cuándo termina de verdad el bloqueo actual: si al terminar empieza otro horario sin pausa,
     * cuenta hasta el final de ese también. Es null si no hay bloqueo o si es [permanente].
     */
    val hasta: LocalDateTime?,
    /** "", "sesión", "horario", "Pomodoro", "sesión y horario", "sesión, horario y Pomodoro"... */
    val motivo: String,
    /** Los horarios cubren todos los minutos de la semana: el bloqueo no termina nunca. */
    val permanente: Boolean = false,
    /**
     * Los perfiles activos, cada uno con sus motivos ([MOTIVO_SESION], [MOTIVO_HORARIO],
     * [MOTIVO_POMODORO]), en ese orden. Los horarios encadenados que todavía no empezaron no están.
     */
    val perfiles: Map<String, Set<String>> = emptyMap(),
    /** La unión de las listas de los perfiles activos: lo que bloquea este bloqueo (sin contar pausas). */
    val listas: Listas = Listas.VACIAS,
    /**
     * Las listas de los perfiles del enfoque del Pomodoro: eso no se puede pausar. Lo de la sesión
     * y de los horarios, sí.
     */
    val firmes: Listas = Listas.VACIAS,
) {
    /**
     * Lo que bloquean las listas ahora: [listas] sin los objetivos pausados ([pausados], claves),
     * salvo los que también están en las [firmes] (una pausa no vale contra el enfoque del
     * Pomodoro). Una pausa vale contra los horarios y la sesión, aunque hayan empezado después.
     */
    fun bloqueadas(pausados: Set<String>): Listas = if (pausados.isEmpty()) listas else firmes + listas.sin(pausados)

    companion object {
        val LIBRE = Estado(false, null, "")
    }
}

data class Config(
    /** Al menos uno. El primero es el de fábrica: el de los horarios sin perfil (o con uno que no existe). */
    val perfiles: List<Perfil> = listOf(Perfil(PERFIL_PRINCIPAL)),
    val horarios: List<Horario> = emptyList(),
    val sesionFin: Instant? = null,             // cuándo termina la sesión (instante: no le afecta la zona horaria)
    /** El perfil de la sesión (o el de la última, si no hay). Null hasta la primera sesión: entonces, el primero. */
    val sesionPerfil: String? = null,
    val modoEstricto: Boolean = false,          // durante un bloqueo, bloquear también Ajustes y el desinstalador
    val limites: List<Limite> = emptyList(),    // límites diarios, uno por clave, en orden (ver ordenar)
    val cuenta: AjustesCuenta = AjustesCuenta(), // la cuenta regresiva flotante de los límites
    val pomodoro: Pomodoro = Pomodoro(),
    val pausa: AjustesPausa = AjustesPausa(),
) {
    /** El perfil [nombre] (sin distinguir mayúsculas); si no existe, el primero. */
    fun perfil(nombre: String?): Perfil =
        perfiles.firstOrNull { it.nombre == nombre }
            ?: perfiles.firstOrNull { it.nombre.equals(nombre, ignoreCase = true) }
            ?: perfiles.firstOrNull()
            ?: Perfil(PERFIL_PRINCIPAL)

    /** Las listas del perfil [nombre] (las del primero si no existe). */
    fun listasDe(nombre: String?): Listas = perfil(nombre).listas

    /** La unión de las listas de todos los perfiles. */
    val todasLasListas: Listas by lazy { perfiles.fold(Listas.VACIAS) { a, p -> a + p.listas } }

    /**
     * Lo que se mide (tiempo en primer plano y aperturas): lo de las listas de todos los perfiles y
     * lo que está en algún límite. Nada más: ni otras apps ni las páginas visitadas.
     */
    val medidos: Set<Objetivo> by lazy {
        val todos = sortedSetOf<Objetivo>()
        todos.addAll(todasLasListas.objetivos)
        limites.flatMapTo(todos) { it.objetivos }
        todos
    }

    /** Las claves de las partes que se miden ("youtube_shorts"): las que hay que buscar en pantalla. */
    val partesMedidas: Set<String> by lazy {
        medidos.filter { it.tipo == TipoObjetivo.PARTE }.mapTo(LinkedHashSet()) { it.nombre }
    }

    /** True si la sesión sigue en [ahora]. */
    fun sesionActiva(ahora: Instant): Boolean = sesionFin?.isAfter(ahora) == true

    /** El límite con esa clave ("app:...", "sitio:..." o "grupo:..."), o null. */
    fun limite(clave: String): Limite? = limites.firstOrNull { it.clave == clave }

    /**
     * [limites] con [nuevo], en orden. Reemplaza al que tenga su misma clave y, si se da
     * [reemplaza], también al límite con esa clave (al renombrar un límite compartido).
     */
    fun conLimite(nuevo: Limite, reemplaza: String? = null): Config =
        copy(limites = ordenar(limites.filter { it.clave != nuevo.clave && it.clave != reemplaza } + nuevo))

    /** [limites] sin el límite con esa clave. */
    fun sinLimite(clave: String): Config = copy(limites = limites.filter { it.clave != clave })

    // ------------------------------------------------------------------------------ perfiles

    /** Con las listas del perfil [nombre] cambiadas por [cambio] (ordenadas y sin repetir). */
    fun conListas(nombre: String, cambio: (Listas) -> Listas): Config {
        val objetivo = perfil(nombre).nombre
        return copy(
            perfiles = perfiles.map { p ->
                if (p.nombre != objetivo) {
                    p
                } else {
                    val n = cambio(p.listas)
                    p.copy(listas = Listas.normalizadas(n.sitios, n.apps, n.partes))
                }
            }
        )
    }

    /** Con un perfil nuevo y vacío al final (quien llama comprueba el nombre con [nombreDePerfil]). */
    fun conPerfilNuevo(nombre: String): Config = copy(perfiles = perfiles + Perfil(nombre))

    /** El perfil [de] pasa a llamarse [a], también en los horarios, la sesión y el Pomodoro. */
    fun renombrarPerfil(de: String, a: String): Config {
        val viejo = perfil(de).nombre
        fun ref(n: String) = if (n == viejo) a else n
        return copy(
            perfiles = perfiles.map { if (it.nombre == viejo) it.copy(nombre = a) else it },
            horarios = horarios.map { it.copy(perfil = ref(it.perfil)) },
            sesionPerfil = sesionPerfil?.let(::ref),
            pomodoro = pomodoro.copy(perfil = ref(pomodoro.perfil)),
        )
    }

    /**
     * Sin el perfil [nombre]. Lo que lo usaba (horarios, sesión, Pomodoro) pasa al primero que
     * queda. Si es el único, no cambia nada: siempre hay al menos uno.
     */
    fun sinPerfil(nombre: String): Config {
        if (perfiles.size <= 1) return this
        val viejo = perfil(nombre).nombre
        val quedan = perfiles.filter { it.nombre != viejo }
        val primero = quedan.first().nombre
        fun ref(n: String) = if (n == viejo) primero else n
        return copy(
            perfiles = quedan,
            horarios = horarios.map { it.copy(perfil = ref(it.perfil)) }.distinct(),
            sesionPerfil = sesionPerfil?.let(::ref),
            pomodoro = pomodoro.copy(perfil = ref(pomodoro.perfil)),
        )
    }

    /**
     * True si el perfil [nombre] está en uso en [ahora]: lo bloquea algo activo (la sesión, un
     * horario en curso o un enfoque del Pomodoro). Mientras lo esté, no se le puede quitar nada
     * ni borrarlo; a un perfil que no está en uso, sí, aunque haya un bloqueo con otro.
     */
    fun perfilEnUso(nombre: String, ahora: LocalDateTime = LocalDateTime.now(), zona: ZoneId = ZoneId.systemDefault()): Boolean =
        perfil(nombre).nombre in estado(ahora, zona).perfiles

    /**
     * Solo lo que bloquea el perfil [nombre]: sus horarios, la sesión si es suya y el Pomodoro si
     * es suyo. Su estado dice hasta cuándo está bloqueado ese perfil (un horario con otro perfil
     * no cuenta).
     */
    fun soloPerfil(nombre: String): Config {
        val p = perfil(nombre).nombre
        return copy(
            horarios = horarios.filter { perfil(it.perfil).nombre == p },
            sesionFin = sesionFin.takeIf { perfil(sesionPerfil).nombre == p },
            pomodoro = if (perfil(pomodoro.perfil).nombre == p) pomodoro else pomodoro.copy(inicio = null),
        )
    }

    /**
     * Guarda la sesión hasta [fin] con el perfil [perfil], empezando en [ahora]. Con una sesión en
     * curso, solo la alarga (nunca la acorta) y sigue con su perfil: cambiarlo podría aflojarla.
     */
    fun conSesion(fin: Instant, perfil: String, ahora: Instant): Config {
        val actual = sesionFin
        if (actual != null && actual.isAfter(ahora)) {
            // Una sesión de antes de los perfiles (sin perfil guardado) queda con el que ya usaba.
            val suyo = perfil(sesionPerfil).nombre
            return if (actual.isAfter(fin)) this else copy(sesionFin = fin, sesionPerfil = suyo)
        }
        return copy(sesionFin = fin, sesionPerfil = perfil(perfil).nombre)
    }

    /**
     * Empieza el Pomodoro en [ahora] con los ajustes de [nuevo] (minutos, ciclos y perfil). Null si
     * ya corre o si los ajustes no valen.
     */
    fun conPomodoroIniciado(nuevo: Pomodoro, ahora: Instant): Config? {
        if (!pomodoro.sePuedeConfigurar(ahora) || !nuevo.valido) return null
        return copy(pomodoro = nuevo.copy(inicio = ahora, perfil = perfil(nuevo.perfil).nombre))
    }

    /** Con los ajustes del Pomodoro cambiados (sin empezarlo). Null si corre o si no valen. */
    fun conAjustesPomodoro(nuevo: Pomodoro, ahora: Instant): Config? {
        if (!pomodoro.sePuedeConfigurar(ahora) || !nuevo.valido) return null
        return copy(pomodoro = nuevo.copy(inicio = null, perfil = perfil(nuevo.perfil).nombre))
    }

    /** Para el Pomodoro. Null si está en un enfoque: como una sesión, no se puede cortar. */
    fun conPomodoroDetenido(ahora: Instant): Config? =
        if (pomodoro.sePuedeDetener(ahora)) copy(pomodoro = pomodoro.copy(inicio = null)) else null

    /** Con el Pomodoro terminado puesto en null (lo hace el servicio al revisar, como con la sesión vencida). */
    fun sinVencidos(ahora: Instant): Config =
        if (pomodoro.terminado(ahora)) copy(pomodoro = pomodoro.copy(inicio = null)) else this

    // -------------------------------------------------------------------------------- estado

    fun estado(ahora: LocalDateTime = LocalDateTime.now(), zona: ZoneId = ZoneId.systemDefault()): Estado {
        val finales = mutableListOf<LocalDateTime>()
        val motivos = LinkedHashSet<String>()
        val porPerfil = LinkedHashMap<String, MutableSet<String>>()
        fun activar(perfil: String?, motivo: String) {
            porPerfil.getOrPut(perfil(perfil).nombre) { LinkedHashSet() } += motivo
        }
        // La sesión se pasa a hora local en cada evaluación, con la zona horaria de ese momento.
        val sesion = sesionFin?.let { aLocal(it, zona) }
        if (sesion != null && sesion.isAfter(ahora)) {
            finales += sesion
            motivos += MOTIVO_SESION
            activar(sesionPerfil, MOTIVO_SESION)
        }
        for (h in horarios) {
            val f = h.finActual(ahora) ?: continue
            finales += f
            motivos += MOTIVO_HORARIO
            activar(h.perfil, MOTIVO_HORARIO)
        }
        val enfoque = pomodoro.fase(aInstante(ahora, zona))?.takeIf { it.enfoque }
        if (enfoque != null) {
            finales += aLocal(enfoque.fin, zona)
            motivos += MOTIVO_POMODORO
            activar(pomodoro.perfil, MOTIVO_POMODORO)
        }
        if (finales.isEmpty()) return Estado.LIBRE
        // Los perfiles en el orden de la configuración.
        val perfilesActivos = LinkedHashMap<String, Set<String>>()
        perfiles.forEach { p -> porPerfil[p.nombre]?.let { perfilesActivos[p.nombre] = it.sortedBy(::ordenMotivo).toSet() } }
        val listas = perfilesActivos.keys.fold(Listas.VACIAS) { a, n -> a + listasDe(n) }
        val firmes = perfilesActivos.filterValues { MOTIVO_POMODORO in it }.keys
            .fold(Listas.VACIAS) { a, n -> a + listasDe(n) }
        fun crear(hasta: LocalDateTime?, permanente: Boolean = false) = Estado(
            true, hasta, enumerar(motivos.sortedBy(::ordenMotivo)), permanente, perfilesActivos, listas, firmes,
        )
        if (horariosSinPausa()) return crear(null, permanente = true)

        // Si al terminar empieza (o sigue) otro horario, o un enfoque del Pomodoro, el bloqueo
        // continúa sin pausa, y eso pasa a ser también un motivo. Termina siempre: los horarios
        // dejan al menos un minuto libre y el Pomodoro se acaba.
        var hasta = finales.reduce { a, b -> if (b.isAfter(a)) b else a }
        for (vuelta in 1..MAX_ENCADENADOS) {
            val desde = hasta
            val porHorario = horarios.mapNotNull { it.finActual(desde) }
                .reduceOrNull { a, b -> if (b.isAfter(a)) b else a }?.takeIf { it.isAfter(desde) }
            val porPomodoro = pomodoro.fase(aInstante(desde, zona))?.takeIf { it.enfoque }
                ?.let { aLocal(it.fin, zona) }?.takeIf { it.isAfter(desde) }
            if (porHorario == null && porPomodoro == null) break
            if (porHorario != null) motivos += MOTIVO_HORARIO
            if (porPomodoro != null) motivos += MOTIVO_POMODORO
            hasta = listOfNotNull(porHorario, porPomodoro).reduce { a, b -> if (b.isAfter(a)) b else a }
        }
        return crear(hasta)
    }

    /**
     * True si los horarios cubren todos los minutos de la semana. Con eso el bloqueo no
     * terminaría nunca (y no se podría quitar ningún horario), así que la interfaz no lo permite.
     */
    fun horariosSinPausa(): Boolean {
        if (horarios.isEmpty()) return false
        val cubierto = BooleanArray(MINUTOS_SEMANA)
        for (h in horarios) {
            val ini = minutos(h.inicio)
            val f = minutos(h.fin)
            val duracion = if (f > ini) f - ini else f - ini + 24 * 60   // inicio == fin: 24 h
            for (d in h.dias) {
                val desde = d * 24 * 60 + ini
                for (k in 0 until duracion) cubierto[(desde + k) % MINUTOS_SEMANA] = true
            }
        }
        return cubierto.all { it }
    }

    fun proximoInicio(ahora: LocalDateTime): LocalDateTime? =
        horarios.mapNotNull { it.proximoInicio(ahora) }.reduceOrNull { a, b -> if (b.isBefore(a)) b else a }

    fun aJson(): String {
        val horariosJson = JSONArray()
        for (h in horarios) {
            horariosJson.put(
                JSONObject()
                    .put("dias", JSONArray(h.dias.sorted()))
                    .put("inicio", h.inicio)
                    .put("fin", h.fin)
                    .put("perfil", h.perfil)
            )
        }
        return JSONObject()
            .put("perfiles", JSONArray(perfiles.map { it.aJson() }))
            .put("horarios", horariosJson)
            .put("sesion_fin_ms", sesionFin?.toEpochMilli() ?: JSONObject.NULL)
            .put("sesion_perfil", sesionPerfil ?: JSONObject.NULL)
            .put("modo_estricto", modoEstricto)
            .put("limites", JSONArray(limites.map { it.aJson() }))
            .put("cuenta", cuenta.aJson())
            .put("pomodoro", pomodoro.aJson())
            .put("pausa", pausa.aJson())
            .toString()
    }

    companion object {
        /** Tope de horarios encadenados que se siguen al calcular el fin de un bloqueo. */
        private const val MAX_ENCADENADOS = 1000

        private fun ordenMotivo(m: String): Int = when (m) {
            MOTIVO_SESION -> 0
            MOTIVO_HORARIO -> 1
            else -> 2
        }

        /**
         * Lee la configuración guardada. Si el texto falta o está dañado, devuelve una vacía.
         * Una configuración de antes de los perfiles (con "sitios", "apps" y "partes" arriba) pasa
         * esas listas al perfil "Principal". Los horarios, la sesión y el Pomodoro sin perfil, o
         * con uno que no existe, quedan con el primero.
         */
        fun desdeJson(texto: String?): Config {
            if (texto.isNullOrBlank()) return Config()
            return try {
                val o = JSONObject(texto)
                val perfiles = leerPerfiles(o.optJSONArray("perfiles"))
                    .ifEmpty { listOf(Perfil(PERFIL_PRINCIPAL, Listas.desdeJson(o))) }
                val base = Config(perfiles = perfiles)
                fun ref(nombre: String?): String = base.perfil(nombre?.trim()).nombre
                val pomodoro = Pomodoro.desdeJson(o.optJSONObject("pomodoro"))
                base.copy(
                    horarios = leerHorarios(o.optJSONArray("horarios")).map { it.copy(perfil = ref(it.perfil)) }.distinct(),
                    sesionFin = leerSesion(o),
                    // Null hasta la primera sesión; si no, se resuelve como los demás.
                    sesionPerfil = o.optString("sesion_perfil", "").trim()
                        .takeUnless { o.isNull("sesion_perfil") || it.isEmpty() }?.let(::ref),
                    modoEstricto = o.optBoolean("modo_estricto", false),
                    limites = leerLimites(o.optJSONArray("limites")),
                    cuenta = AjustesCuenta.desdeJson(o.optJSONObject("cuenta")),
                    pomodoro = pomodoro.copy(perfil = ref(pomodoro.perfil)),
                    pausa = AjustesPausa.desdeJson(o.optJSONObject("pausa")),
                )
            } catch (e: JSONException) {
                Config()
            }
        }

        /** Primero los compartidos (por nombre); después los simples, por objetivo (apps, sitios, partes). */
        internal fun ordenar(limites: List<Limite>): List<Limite> =
            limites.sortedWith(
                compareBy<Limite>({ !it.compartido }, { it.grupo.orEmpty().lowercase() }, { it.grupo.orEmpty() })
                    .thenComparator { a, b -> compareValues(a.objetivos.firstOrNull(), b.objetivos.firstOrNull()) }
            )

        /**
         * Descarta los límites dañados. Lee el formato nuevo y el viejo (ver Limite.desdeJson). Si
         * dos límites tienen la misma clave, quedan unidos en el más estricto.
         */
        private fun leerLimites(a: JSONArray?): List<Limite> {
            if (a == null) return emptyList()
            val porClave = LinkedHashMap<String, Limite>()
            for (i in 0 until a.length()) {
                val nuevo = a.optJSONObject(i)?.let(Limite::desdeJson) ?: continue
                val anterior = porClave[nuevo.clave]
                porClave[nuevo.clave] = if (anterior == null) nuevo else masEstricto(anterior, nuevo)
            }
            return ordenar(porClave.values.toList())
        }

        /**
         * La sesión se guarda como milisegundos desde 1970 ("sesion_fin_ms"). Las versiones
         * anteriores la guardaban como hora local ("sesion_fin"); esa se lee con la zona actual.
         */
        private fun leerSesion(o: JSONObject): Instant? {
            val ms = o.optLong("sesion_fin_ms", Long.MIN_VALUE)
            if (ms != Long.MIN_VALUE && !o.isNull("sesion_fin_ms")) return Instant.ofEpochMilli(ms)
            return leerFecha(o.optString("sesion_fin", ""))?.let { aInstante(it) }
        }

        private fun leerFecha(texto: String): LocalDateTime? {
            if (texto.isBlank() || texto == "null") return null
            return try {
                LocalDateTime.parse(texto)
            } catch (e: DateTimeParseException) {
                null
            }
        }

        /** El perfil de cada horario queda tal cual: desdeJson lo resuelve con los perfiles que hay. */
        private fun leerHorarios(a: JSONArray?): List<Horario> {
            if (a == null) return emptyList()
            val lista = mutableListOf<Horario>()
            for (i in 0 until a.length()) {
                val h = a.optJSONObject(i) ?: continue
                val inicio = normalizarHora(h.optString("inicio", "")) ?: continue
                val fin = normalizarHora(h.optString("fin", "")) ?: continue
                val diasJson = h.optJSONArray("dias") ?: continue
                val dias = (0 until diasJson.length()).map { diasJson.optInt(it, -1) }.filter { it in 0..6 }.toSet()
                if (dias.isNotEmpty()) lista += Horario(dias, inicio, fin, h.optString("perfil", ""))
            }
            return lista
        }
    }
}

/**
 * True si cambiar el perfil de algo que bloquea (un horario) de [antes] a [despues] afloja: el
 * nuevo no tiene todo lo del anterior. Pasar a un perfil con lo mismo o más es endurecer.
 */
fun cambioDePerfilAfloja(config: Config, antes: String, despues: String): Boolean =
    !config.listasDe(despues).incluye(config.listasDe(antes))

/**
 * True si se puede pasar el horario [h] al perfil [nuevo] en [ahora]: si no está en curso, siempre;
 * en curso, solo si el perfil nuevo tiene todo lo del actual (eso endurece).
 */
fun sePuedeCambiarPerfilDeHorario(config: Config, h: Horario, nuevo: String, ahora: LocalDateTime = LocalDateTime.now()): Boolean =
    h.finActual(ahora) == null || !cambioDePerfilAfloja(config, h.perfil, nuevo)

/**
 * True si se puede pasar de [antes] a [despues], un cambio que QUITA algo (un horario, el modo
 * estricto...): solo sin un bloqueo activo en [ahora]. Quitar de las listas de un perfil, o
 * borrarlo, depende solo de que ese perfil no esté en uso (ver [Config.perfilEnUso]).
 *
 * Única excepción: si los horarios cubren toda la semana (el bloqueo no terminaría nunca), deja
 * quitar horarios, y solo horarios. La interfaz ya no deja crear algo así, pero puede venir de una
 * configuración guardada por una versión anterior.
 */
fun sePuedeQuitar(antes: Config, despues: Config, ahora: LocalDateTime = LocalDateTime.now()): Boolean {
    val estado = antes.estado(ahora)
    if (!estado.activo) return true
    return estado.permanente && soloQuitaHorarios(antes, despues)
}

/** True si [despues] es [antes] con algunos horarios menos y nada más cambiado. */
private fun soloQuitaHorarios(antes: Config, despues: Config): Boolean =
    despues == antes.copy(horarios = despues.horarios) && antes.horarios.containsAll(despues.horarios)
