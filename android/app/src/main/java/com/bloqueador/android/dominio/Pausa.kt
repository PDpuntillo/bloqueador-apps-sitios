package com.bloqueador.android.dominio

import org.json.JSONObject
import java.text.Normalizer

// Pausa consciente: desbloquear un rato algo que bloquea un horario, una sesión o un límite,
// después de esperar 30 segundos y escribir una frase. Nunca lo que bloquea un enfoque del
// Pomodoro.

val RANGO_PAUSAS_POR_DIA = 1..10
val RANGO_MINUTOS_PAUSA = 1..15

/** Segundos que hay que esperar, con la cuenta a la vista, antes de poder escribir la frase. */
const val ESPERA_PAUSA_S = 30

/** Lo que hay que escribir para pausar (sin distinguir mayúsculas ni tildes). */
const val FRASE_PAUSA = "Elijo usar esto ahora a propósito"

/** Un minuto antes de que termine una pausa se avisa. */
const val AVISO_PAUSA_MS = 60_000L

/** Ajustes de la pausa consciente: si se puede usar, cuántas por día y cuántos minutos dura cada una. */
data class AjustesPausa(
    val activa: Boolean = true,
    val porDia: Int = 3,
    val minutos: Int = 5,
) {
    /** {"activa": true, "por_dia": 3, "minutos": 5} */
    fun aJson(): JSONObject = JSONObject().put("activa", activa).put("por_dia", porDia).put("minutos", minutos)

    companion object {
        /** Lo que falte o no esté en su rango queda como de fábrica. */
        fun desdeJson(o: JSONObject?): AjustesPausa {
            if (o == null) return AjustesPausa()
            val base = AjustesPausa()
            return AjustesPausa(
                activa = o.optBoolean("activa", base.activa),
                porDia = (o.opt("por_dia") as? Number)?.toInt()?.takeIf { it in RANGO_PAUSAS_POR_DIA } ?: base.porDia,
                minutos = (o.opt("minutos") as? Number)?.toInt()?.takeIf { it in RANGO_MINUTOS_PAUSA } ?: base.minutos,
            )
        }
    }
}

/** True si pasar de [antes] a [despues] afloja: la activa, o sube las pausas por día o los minutos. */
fun aflojaPausa(antes: AjustesPausa, despues: AjustesPausa): Boolean =
    (despues.activa && !antes.activa) || despues.porDia > antes.porDia || despues.minutos > antes.minutos

/**
 * True si hoy "chocaste" con algo, así que hoy no se puede aflojar la pausa: se acabó un límite
 * con tope, un límite bloqueó algo (un límite de 0 minutos que no bloqueó nada no cuenta), usaste
 * una pausa o hay una en curso.
 */
fun chocasteHoy(hoy: UsoHoy): Boolean =
    hoy.dia.agotados.isNotEmpty() || hoy.dia.choques.isNotEmpty() || hoy.dia.pausas > 0 || hoy.pausados.isNotEmpty()

/**
 * True si se puede cambiar [antes] por [despues]. Endurecer se puede siempre; aflojar, solo sin un
 * bloqueo activo y si hoy no chocaste con nada ([chocasteHoy]).
 */
fun sePuedeCambiarPausa(antes: AjustesPausa, despues: AjustesPausa, bloqueoActivo: Boolean, hoy: UsoHoy): Boolean =
    !aflojaPausa(antes, despues) || (!bloqueoActivo && !chocasteHoy(hoy))

private val MARCAS = Regex("\\p{Mn}+")
private val ESPACIOS = Regex("\\s+")

/** La frase para comparar: sin tildes, en minúsculas y con los espacios colapsados. */
fun normalizarFrase(texto: String): String =
    MARCAS.replace(Normalizer.normalize(texto, Normalizer.Form.NFD), "").lowercase().replace(ESPACIOS, " ").trim()

/** True si [texto] es la frase de la pausa ([FRASE_PAUSA]), sin distinguir mayúsculas, tildes ni espacios de más. */
fun esLaFrase(texto: String): Boolean = normalizarFrase(texto) == normalizarFrase(FRASE_PAUSA)

/** Pausas que quedan hoy (nunca menos de 0). */
fun pausasQuedan(ajustes: AjustesPausa, hoy: UsoHoy): Int = maxOf(0, ajustes.porDia - hoy.dia.pausas)

/**
 * True si [objetivo] está bloqueado ahora por algo que se puede pausar: un horario o la sesión (está
 * en las listas de los perfiles activos, [Estado.listas]) o un límite agotado o de 0 minutos hoy.
 * Si además lo bloquea el enfoque del Pomodoro, igual no se puede (ver [sePuedePausar]).
 */
fun bloqueadoPausable(objetivo: Objetivo, config: Config, estado: Estado, hoy: UsoHoy): Boolean =
    estado.listas.contiene(objetivo) || limitesQueBloquean(objetivo, config, hoy).isNotEmpty()

/** Los límites agotados (o de 0 minutos hoy) que bloquean [objetivo]: al pausarlo, quedan como "chocados". */
fun limitesQueBloquean(objetivo: Objetivo, config: Config, hoy: UsoHoy): List<Limite> =
    config.limites.filter { it.incluye(objetivo.clave) && hoy.agotado(it) }

/**
 * True si se puede pausar [objetivo] ahora: la pausa está activa, quedan pausas hoy, no está ya
 * pausado, está bloqueado por un horario, la sesión o un límite (agotado o de 0 minutos), y NO lo
 * bloquea el enfoque del Pomodoro (si lo bloquea la sesión y además el enfoque, no se puede).
 */
fun sePuedePausar(objetivo: Objetivo, config: Config, estado: Estado, hoy: UsoHoy): Boolean =
    config.pausa.activa && pausasQuedan(config.pausa, hoy) > 0 && objetivo.clave !in hoy.pausados &&
        !estado.firmes.contiene(objetivo) && bloqueadoPausable(objetivo, config, estado, hoy)

/**
 * Lo que desbloquea una pausa de [objetivo]: él primero y, si es de un servicio de "Agregar
 * rápido" ([servicioDe]), lo demás de ese servicio que está en tus listas o límites y ahora está
 * bloqueado y se puede pausar (con las mismas reglas: no lo bloquea el enfoque del Pomodoro). Así
 * pausar la app de Instagram también deja pasar instagram.com y cdninstagram.com, sin los que no
 * carga nada. Las partes no se agregan. Vacía si [objetivo] no se puede pausar ([sePuedePausar]).
 */
fun objetivosAPausar(objetivo: Objetivo, config: Config, estado: Estado, hoy: UsoHoy): List<Objetivo> {
    if (!sePuedePausar(objetivo, config, estado, hoy)) return emptyList()
    val otros = objetivosDelMismoServicio(objetivo, config.medidos).filter {
        it.clave !in hoy.pausados && !estado.firmes.contiene(it) && bloqueadoPausable(it, config, estado, hoy)
    }
    return listOf(objetivo) + otros
}

/** El nombre del servicio si la pausa de [objetivos] ([objetivosAPausar]) cubre varios; si no, null. */
fun servicioDePausa(objetivos: List<Objetivo>): String? =
    if (objetivos.size > 1) servicioDe(objetivos.first())?.nombre else null

/**
 * Una pausa en curso, para mostrarla: sus [claves] y cuándo termina ([finMs], ms desde 1970). Con
 * [servicio], son varias claves de ese servicio pausadas juntas (una sola pausa).
 */
data class PausaEnCurso(val claves: List<String>, val servicio: String?, val finMs: Long)

/**
 * Las pausas en curso ([pausas]: clave -> fin) para mostrar, la que termina antes primero. Las
 * claves de un mismo servicio que terminan a la vez son una sola pausa ([objetivosAPausar]): van
 * juntas, con el nombre del servicio, en vez de una línea por clave.
 */
fun pausasEnCurso(pausas: Map<String, Long>): List<PausaEnCurso> {
    val grupos = LinkedHashMap<Pair<String, Long>, Pair<String?, MutableList<String>>>()
    for ((clave, fin) in pausas.entries.sortedWith(compareBy({ it.value }, { it.key }))) {
        val servicio = Objetivo.desdeClave(clave)?.let { servicioDe(it) }?.nombre
        val id = (if (servicio != null) "servicio:$servicio" else clave) to fin
        grupos.getOrPut(id) { servicio to mutableListOf() }.second += clave
    }
    return grupos.map { (id, g) -> PausaEnCurso(g.second, g.first.takeIf { g.second.size > 1 }, id.second) }
}
