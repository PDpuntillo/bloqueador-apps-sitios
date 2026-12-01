package com.bloqueador.android.dominio

import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDate

/** Lo más largo que puede ser un límite diario, en minutos: uno de 24 h no limitaría nada. */
const val MAX_MINUTOS_LIMITE = 24 * 60 - 1

/** Lo más que se puede poner como aperturas por día. */
const val MAX_APERTURAS = 999

/** Largo máximo del nombre de un límite compartido. */
const val MAX_LARGO_GRUPO = 40

/** Prefijo de la clave de un límite compartido: "grupo:Redes". */
const val PREFIJO_GRUPO = "grupo:"

/** True los sábados y domingos (índices 5 y 6, con lunes = 0). */
fun esFinde(fecha: LocalDate): Boolean = fecha.dayOfWeek.value >= 6

/**
 * Límite diario de tiempo y/o de aperturas. Con un objetivo es un límite simple; con dos o más, es
 * un límite compartido, con nombre ([grupo]), que suma el tiempo y las aperturas de todos ellos.
 *
 * [minutos] y [aperturas] valen de lunes a viernes; null es "sin tope" y 0 minutos, "bloqueado todo
 * el día". [minutosFinde] y [aperturasFinde] valen sábado y domingo; null es "igual que la semana".
 */
data class Limite(
    val objetivos: List<Objetivo>,   // sin repetir y en orden (ver normalizado)
    val grupo: String? = null,       // solo en los compartidos
    val minutos: Int? = null,        // 0..MAX_MINUTOS_LIMITE
    val minutosFinde: Int? = null,
    val aperturas: Int? = null,      // 1..MAX_APERTURAS
    val aperturasFinde: Int? = null,
) {
    /** True si es un límite compartido (dos o más objetivos). */
    val compartido: Boolean get() = objetivos.size > 1

    /**
     * Identifica el límite en la configuración y en el uso: la del objetivo en los simples
     * ("app:com.instagram.android") y "grupo:<nombre>" en los compartidos.
     */
    val clave: String
        get() = if (compartido) PREFIJO_GRUPO + grupo.orEmpty() else objetivos.firstOrNull()?.clave.orEmpty()

    /** Minutos de sábado y domingo (los de la semana si no son distintos). */
    val minutosSabDom: Int? get() = minutosFinde ?: minutos

    /** Aperturas de sábado y domingo (las de la semana si no son distintas). */
    val aperturasSabDom: Int? get() = aperturasFinde ?: aperturas

    val distintoFinde: Boolean get() = minutosSabDom != minutos || aperturasSabDom != aperturas

    /** Minutos permitidos en [fecha] (null: sin tope de tiempo). */
    fun minutosDe(fecha: LocalDate): Int? = if (esFinde(fecha)) minutosSabDom else minutos

    /** Aperturas permitidas en [fecha] (null: sin tope de aperturas). */
    fun aperturasDe(fecha: LocalDate): Int? = if (esFinde(fecha)) aperturasSabDom else aperturas

    /**
     * True si algún día tiene un tope que se puede usar (más de 0 minutos, o aperturas): solo
     * esos cuentan para la racha. Uno de 0 minutos todos los días es una prohibición, no un cupo.
     */
    val conTope: Boolean
        get() = (minutos ?: 0) > 0 || (minutosSabDom ?: 0) > 0 ||
            (aperturas != null && minutos != 0) || (aperturasSabDom != null && minutosSabDom != 0)

    /** True si el objetivo con esa [clave] es parte de este límite. */
    fun incluye(clave: String): Boolean = objetivos.any { it.clave == clave }

    /** True si se puede guardar: con objetivos, nombre si es compartido, valores en rango y algún tope. */
    val valido: Boolean
        get() {
            if (objetivos.isEmpty()) return false
            if (compartido && (grupo.isNullOrBlank() || grupo.length > MAX_LARGO_GRUPO)) return false
            if (listOf(minutos, minutosFinde).any { it != null && it !in 0..MAX_MINUTOS_LIMITE }) return false
            if (listOf(aperturas, aperturasFinde).any { it != null && it !in 1..MAX_APERTURAS }) return false
            return minutos != null || aperturas != null
        }

    /** Objetivos sin repetir y en orden; sin nombre si es simple; el fin de semana, null si es igual. */
    fun normalizado(): Limite {
        val lista = objetivos.distinct().sorted()
        return copy(
            objetivos = lista,
            grupo = if (lista.size > 1) grupo?.trim() else null,
            minutosFinde = minutosFinde.takeIf { it != minutos },
            aperturasFinde = aperturasFinde.takeIf { it != aperturas },
        )
    }

    fun aJson(): JSONObject = JSONObject()
        .put("objetivos", JSONArray(objetivos.map { it.clave }))
        .put("grupo", grupo ?: JSONObject.NULL)
        .put("minutos", minutos ?: JSONObject.NULL)
        .put("minutos_finde", minutosFinde ?: JSONObject.NULL)
        .put("aperturas", aperturas ?: JSONObject.NULL)
        .put("aperturas_finde", aperturasFinde ?: JSONObject.NULL)

    companion object {
        /** Un límite simple, igual todos los días. */
        fun simple(objetivo: Objetivo, minutos: Int? = null, aperturas: Int? = null) =
            Limite(listOf(objetivo), minutos = minutos, aperturas = aperturas)

        /**
         * Lee un límite guardado. Acepta también el formato viejo, {"tipo": "app", "nombre": "...",
         * "minutos": 30}, que siempre tenía de 1 a [MAX_MINUTOS_LIMITE] minutos. Devuelve null si
         * no vale (los objetivos que no valen se descartan).
         */
        fun desdeJson(o: JSONObject): Limite? {
            val lista = o.optJSONArray("objetivos")
            val limite = if (lista != null) {
                Limite(
                    objetivos = (0 until lista.length()).mapNotNull { i ->
                        lista.optString(i, "").takeIf { it.isNotEmpty() }?.let(Objetivo::desdeClave)
                    },
                    grupo = if (o.isNull("grupo")) null else o.optString("grupo").trim().takeIf { it.isNotEmpty() },
                    minutos = entero(o, "minutos"),
                    minutosFinde = entero(o, "minutos_finde"),
                    aperturas = entero(o, "aperturas"),
                    aperturasFinde = entero(o, "aperturas_finde"),
                )
            } else {
                val tipo = TipoObjetivo.entries.firstOrNull { it.prefijo == o.optString("tipo") } ?: return null
                if (tipo == TipoObjetivo.PARTE) return null
                val objetivo = Objetivo.crear(tipo, o.optString("nombre", "")) ?: return null
                val minutos = o.optInt("minutos", 0)
                if (minutos !in 1..MAX_MINUTOS_LIMITE) return null
                simple(objetivo, minutos)
            }
            return limite.normalizado().takeIf { it.valido }
        }

        /** El entero [clave]: null si falta o es null, y -1 (que no vale) si no es un número. */
        private fun entero(o: JSONObject, clave: String): Int? {
            if (o.isNull(clave)) return null
            return (o.opt(clave) as? Number)?.toInt() ?: -1
        }
    }
}

/** El menor de dos topes; null es "sin tope", así que cualquier número es menor. */
private fun menor(a: Int?, b: Int?): Int? = if (a == null) b else if (b == null) a else minOf(a, b)

/** True si el tope [nuevo] es más permisivo que [anterior] (null, sin tope, es lo más permisivo). */
private fun mayor(nuevo: Int?, anterior: Int?): Boolean = when {
    anterior == null -> false
    nuevo == null -> true
    else -> nuevo > anterior
}

/**
 * Une dos límites con la misma clave (una configuración con repetidos) dejando lo más estricto de
 * cada uno: todos los objetivos y el menor tope de cada día.
 */
internal fun masEstricto(a: Limite, b: Limite): Limite = Limite(
    objetivos = a.objetivos + b.objetivos,
    grupo = a.grupo,
    minutos = menor(a.minutos, b.minutos),
    minutosFinde = menor(a.minutosSabDom, b.minutosSabDom),
    aperturas = menor(a.aperturas, b.aperturas),
    aperturasFinde = menor(a.aperturasSabDom, b.aperturasSabDom),
).normalizado()

/**
 * True si cambiar [anterior] por [nuevo] lo afloja: sube los minutos o las aperturas, de la semana
 * o del fin de semana; le quita objetivos; lo borra ([nuevo] null) o lo cambia por otro distinto.
 * Renombrar un límite compartido no afloja (su uso de hoy pasa al nombre nuevo).
 */
fun afloja(anterior: Limite, nuevo: Limite?): Boolean {
    if (nuevo == null) return true
    if (nuevo.clave != anterior.clave && !(anterior.compartido && nuevo.compartido)) return true
    return !nuevo.objetivos.containsAll(anterior.objetivos) ||
        mayor(nuevo.minutos, anterior.minutos) || mayor(nuevo.minutosSabDom, anterior.minutosSabDom) ||
        mayor(nuevo.aperturas, anterior.aperturas) || mayor(nuevo.aperturasSabDom, anterior.aperturasSabDom)
}

/** "30 min", "10 aperturas", "30 min y 10 aperturas", o "bloqueado todo el día" con 0 minutos. */
fun textoTope(minutos: Int?, aperturas: Int?): String = when {
    minutos == 0 -> "bloqueado todo el día"
    minutos != null && aperturas != null ->
        "${etiquetaMinutos(minutos)} y ${plural(aperturas, "apertura", "aperturas")}"
    minutos != null -> etiquetaMinutos(minutos)
    aperturas != null -> plural(aperturas, "apertura", "aperturas")
    else -> "sin tope"
}

/** "30 min por día", "Bloqueado todo el día" o "Lun a Vie: bloqueado todo el día · Sáb y Dom: 20 min". */
fun Limite.describir(): String = when {
    distintoFinde -> "Lun a Vie: ${textoTope(minutos, aperturas)} · Sáb y Dom: ${textoTope(minutosSabDom, aperturasSabDom)}"
    minutos == 0 -> "Bloqueado todo el día"
    else -> "${textoTope(minutos, aperturas)} por día"
}
