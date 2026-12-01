package com.bloqueador.android.dominio

import org.json.JSONObject
import java.time.Duration
import java.time.Instant

// Pomodoro: enfoque y descanso alternados. Durante cada enfoque se bloquea su perfil; en los
// descansos no bloquea nada por sí mismo. La fase se calcula a partir del inicio, así que
// sobrevive a que se cierre la app o se reinicie el teléfono.

val RANGO_ENFOQUE = 5..180
val RANGO_DESCANSO = 1..60
val RANGO_DESCANSO_LARGO = 1..60
val RANGO_CICLOS = 1..12

/** Cada tantos enfoques, si quedan más, el descanso es el largo. */
const val ENFOQUES_POR_DESCANSO_LARGO = 4

/**
 * Una fase del Pomodoro: un [enfoque] (si no, un descanso, [largo] o corto), con su [numero] (el
 * del enfoque, de 1 a ciclos; en un descanso, el del enfoque que acaba de terminar), y cuándo
 * empieza y termina.
 */
data class FasePomodoro(
    val enfoque: Boolean,
    val numero: Int,
    val inicio: Instant,
    val fin: Instant,
    val largo: Boolean = false,
) {
    /** Lo que le queda a la fase en [ahora], en ms (nunca menos de 0). */
    fun restanteMs(ahora: Instant): Long = maxOf(0L, Duration.between(ahora, fin).toMillis())
}

/**
 * El Pomodoro: si corre, desde [inicio]; los minutos de [enfoque], [descanso] y [descansoLargo],
 * cuántos enfoques ([ciclos]) y qué [perfil] bloquea. Con [inicio] null no corre; los otros
 * valores quedan guardados como los últimos usados.
 */
data class Pomodoro(
    val inicio: Instant? = null,
    val enfoque: Int = 25,
    val descanso: Int = 5,
    val descansoLargo: Int = 15,
    val ciclos: Int = 4,
    val perfil: String = PERFIL_PRINCIPAL,
) {
    /** True si los valores están en sus rangos. */
    val valido: Boolean
        get() = enfoque in RANGO_ENFOQUE && descanso in RANGO_DESCANSO &&
            descansoLargo in RANGO_DESCANSO_LARGO && ciclos in RANGO_CICLOS

    /** True si el descanso después del enfoque [numero] es el largo: cada 4, si quedan más enfoques. */
    fun descansoLargoTras(numero: Int): Boolean = numero % ENFOQUES_POR_DESCANSO_LARGO == 0 && numero < ciclos

    /** Minutos de todo el Pomodoro: los enfoques y los descansos entre ellos (no hay descanso al final). */
    val minutosTotales: Int
        get() = ciclos * enfoque + (1 until ciclos).sumOf { if (descansoLargoTras(it)) descansoLargo else descanso }

    /** Cuándo termina el último enfoque, o null si no corre. */
    val fin: Instant? get() = inicio?.plusSeconds(minutosTotales * 60L)

    /**
     * La fase en [ahora], o null si no corre o ya terminó. Si el reloj quedó antes de [inicio]
     * (se atrasó la hora), cuenta como el primer enfoque.
     */
    fun fase(ahora: Instant): FasePomodoro? {
        var desde = inicio ?: return null
        if (ahora.isBefore(desde)) return FasePomodoro(true, 1, desde, desde.plusSeconds(enfoque * 60L))
        for (n in 1..ciclos) {
            val finEnfoque = desde.plusSeconds(enfoque * 60L)
            if (ahora.isBefore(finEnfoque)) return FasePomodoro(true, n, desde, finEnfoque)
            if (n == ciclos) return null
            val largo = descansoLargoTras(n)
            val finDescanso = finEnfoque.plusSeconds((if (largo) descansoLargo else descanso) * 60L)
            if (ahora.isBefore(finDescanso)) return FasePomodoro(false, n, finEnfoque, finDescanso, largo)
            desde = finDescanso
        }
        return null
    }

    /** True si se empezó y ya terminó su último enfoque: hay que poner [inicio] en null. */
    fun terminado(ahora: Instant): Boolean = inicio != null && fase(ahora) == null

    /** True si está en un enfoque en [ahora]: bloquea su perfil. */
    fun enEnfoque(ahora: Instant): Boolean = fase(ahora)?.enfoque == true

    /** Se puede parar si no está en un enfoque (como una sesión, el enfoque no se puede cortar). */
    fun sePuedeDetener(ahora: Instant): Boolean = !enEnfoque(ahora)

    /** Sus ajustes (minutos, ciclos, perfil) solo se cambian si no corre. */
    fun sePuedeConfigurar(ahora: Instant): Boolean = fase(ahora) == null

    /**
     * {"inicio_ms": null, "enfoque": 25, "descanso": 5, "descanso_largo": 15, "ciclos": 4,
     * "perfil": "Principal"}. En Windows, "inicio" es la hora local en ISO.
     */
    fun aJson(): JSONObject = JSONObject()
        .put("inicio_ms", inicio?.toEpochMilli() ?: JSONObject.NULL)
        .put("enfoque", enfoque)
        .put("descanso", descanso)
        .put("descanso_largo", descansoLargo)
        .put("ciclos", ciclos)
        .put("perfil", perfil)

    companion object {
        /**
         * Lo que falte o no esté en su rango queda como de fábrica. [perfil] se resuelve después
         * con los perfiles que existen (ver Config.desdeJson).
         */
        fun desdeJson(o: JSONObject?): Pomodoro {
            if (o == null) return Pomodoro()
            val base = Pomodoro()
            fun entero(clave: String, rango: IntRange, defecto: Int): Int =
                (o.opt(clave) as? Number)?.toInt()?.takeIf { it in rango } ?: defecto
            val ms = (o.opt("inicio_ms") as? Number)?.toLong()
            return Pomodoro(
                inicio = ms?.let { Instant.ofEpochMilli(it) },
                enfoque = entero("enfoque", RANGO_ENFOQUE, base.enfoque),
                descanso = entero("descanso", RANGO_DESCANSO, base.descanso),
                descansoLargo = entero("descanso_largo", RANGO_DESCANSO_LARGO, base.descansoLargo),
                ciclos = entero("ciclos", RANGO_CICLOS, base.ciclos),
                perfil = o.optString("perfil", "").trim(),
            )
        }
    }
}

/** "Enfoque", "Descanso" o "Descanso largo": el nombre de la fase para la cuenta y la interfaz. */
fun FasePomodoro.nombre(): String = when {
    enfoque -> "Enfoque"
    largo -> "Descanso largo"
    else -> "Descanso"
}
