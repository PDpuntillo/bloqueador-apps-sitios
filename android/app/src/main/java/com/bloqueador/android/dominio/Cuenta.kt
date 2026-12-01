package com.bloqueador.android.dominio

import org.json.JSONObject
import java.time.Instant

// La cuenta regresiva flotante: cuánto le queda hoy a cada límite (simple o compartido) de lo que
// está a la vista, a la fase del Pomodoro y a la pausa consciente de lo que está a la vista.

enum class TamanoCuenta(val clave: String, val nombre: String) {
    CHICO("chico", "Chico"),
    MEDIANO("mediano", "Mediano"),
    GRANDE("grande", "Grande"),
}

/** Siempre una esquina de la pantalla (izquierda y derecha son las de verdad, no según el idioma). */
enum class PosicionCuenta(
    val clave: String,
    val nombre: String,
    val corto: String,
    val arriba: Boolean,
    val izquierda: Boolean,
) {
    ARRIBA_IZQ("arriba_izq", "Arriba a la izquierda", "Arriba izq.", arriba = true, izquierda = true),
    ARRIBA_DER("arriba_der", "Arriba a la derecha", "Arriba der.", arriba = true, izquierda = false),
    ABAJO_IZQ("abajo_izq", "Abajo a la izquierda", "Abajo izq.", arriba = false, izquierda = true),
    ABAJO_DER("abajo_der", "Abajo a la derecha", "Abajo der.", arriba = false, izquierda = false),
}

data class AjustesCuenta(
    val visible: Boolean = true,
    val tamano: TamanoCuenta = TamanoCuenta.MEDIANO,
    val posicion: PosicionCuenta = PosicionCuenta.ARRIBA_DER,
) {
    fun aJson(): JSONObject =
        JSONObject().put("visible", visible).put("tamano", tamano.clave).put("posicion", posicion.clave)

    companion object {
        /** Lo que falte o no valga queda como de fábrica. */
        fun desdeJson(o: JSONObject?): AjustesCuenta {
            if (o == null) return AjustesCuenta()
            val base = AjustesCuenta()
            return AjustesCuenta(
                visible = o.optBoolean("visible", base.visible),
                tamano = TamanoCuenta.entries.firstOrNull { it.clave == o.optString("tamano") } ?: base.tamano,
                posicion = PosicionCuenta.entries.firstOrNull { it.clave == o.optString("posicion") } ?: base.posicion,
            )
        }
    }
}

/**
 * Una línea de la cuenta: qué es y cuánto le queda hoy. Si hoy tiene tope de tiempo, [ms] es lo
 * que le queda; si solo tiene aperturas, [ms] es null y muestra [abiertas] de [tope]. Con [ms],
 * la cuenta se pone roja cuando queda [avisoMs] o menos (null: nunca, como en el Pomodoro).
 * [prefijo] va antes del tiempo ("Pausa ").
 */
data class LineaCuenta(
    val nombre: String,
    val ms: Long? = null,
    val abiertas: Int = 0,
    val tope: Int = 0,
    val avisoMs: Long? = AVISO_ANTES_MS,
    val prefijo: String = "",
)

/** "12:34", "1:02:03" o "0:05". Redondea hacia arriba: muestra 0:01 hasta el último segundo. */
fun textoRestante(ms: Long): String {
    val s = (maxOf(0L, ms) + 999L) / 1000L
    val h = s / 3600
    val m = s % 3600 / 60
    val seg = (s % 60).toString().padStart(2, '0')
    return if (h > 0) "$h:${m.toString().padStart(2, '0')}:$seg" else "$m:$seg"
}

/** "instagram.com   12:34", "Redes   3/10 aperturas" o "x.com   Pausa 4:12", una línea por cosa. */
fun textoCuenta(lineas: List<LineaCuenta>): String =
    lineas.joinToString("\n") { l ->
        "${l.nombre}   ${l.prefijo}${l.ms?.let { textoRestante(it) } ?: "${l.abiertas}/${l.tope} aperturas"}"
    }

/**
 * True si a algún límite le quedan 5 minutos o menos (a una pausa, 1 minuto), o está en su última
 * apertura: la cuenta se pone roja. El Pomodoro nunca la pone roja.
 */
fun enAviso(lineas: List<LineaCuenta>): Boolean =
    lineas.any { l ->
        val ms = l.ms
        if (ms == null) l.abiertas >= l.tope else l.avisoMs != null && ms <= l.avisoMs
    }

/** "Enfoque 12:34" o "Descanso 3:21" mientras corre el Pomodoro; null si no corre. */
fun lineaPomodoro(pomodoro: Pomodoro, ahora: Instant): LineaCuenta? {
    val fase = pomodoro.fase(ahora) ?: return null
    return LineaCuenta(if (fase.enfoque) "Enfoque" else "Descanso", fase.restanteMs(ahora), avisoMs = null)
}

/**
 * "instagram.com   Pausa 4:12" por cada pausa consciente de [pausas] (nombre de lo pausado ->
 * cuándo termina, en ms desde 1970) en [ahoraMs], la que termina antes primero. Se pone roja en
 * el último minuto.
 */
fun lineasPausa(pausas: List<Pair<String, Long>>, ahoraMs: Long): List<LineaCuenta> =
    pausas.sortedBy { it.second }.map { (nombre, fin) ->
        LineaCuenta(nombre, maxOf(0L, fin - ahoraMs), avisoMs = AVISO_PAUSA_MS, prefijo = "Pausa ")
    }

/**
 * Lo que le queda hoy a cada límite de [enPantalla]: primero los de tiempo, del más urgente al
 * menos, y después los que solo tienen aperturas. [pendienteMs] es el rato desde la última vez
 * que se sumó el uso, que todavía no está en [hoy]: así la cuenta baja cada segundo aunque el uso
 * se sume cada pocos segundos. [nombre] da el nombre de cada límite.
 */
fun lineasCuenta(
    enPantalla: List<Limite>,
    hoy: UsoHoy,
    pendienteMs: Long,
    nombre: (Limite) -> String,
): List<LineaCuenta> {
    val conTiempo = mutableListOf<LineaCuenta>()
    val conAperturas = mutableListOf<LineaCuenta>()
    for (l in enPantalla) {
        val quedan = hoy.restantesMs(l)
        val tope = hoy.topeAperturas(l)
        if (quedan != null) {
            conTiempo += LineaCuenta(nombre(l), maxOf(0L, quedan - maxOf(0L, pendienteMs)))
        } else if (tope != null) {
            conAperturas += LineaCuenta(nombre(l), abiertas = hoy.abiertas(l), tope = tope)
        }
    }
    return conTiempo.sortedBy { it.ms } + conAperturas.sortedBy { it.tope - it.abiertas }
}
