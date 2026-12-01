package com.bloqueador.android.dominio

import org.json.JSONArray
import org.json.JSONObject

// Perfiles: varias listas de bloqueo con nombre ("Principal", "Trabajo", "Noche"...). Cada horario,
// la sesión y el Pomodoro bloquean las de su perfil; durante un bloqueo se bloquea la unión de las
// listas de todo lo que esté activo. Los límites diarios son comunes a todos los perfiles.

/** Nombre del perfil que se crea con las listas de las versiones anteriores (y el de fábrica). */
const val PERFIL_PRINCIPAL = "Principal"

/** Largo máximo del nombre de un perfil. */
const val MAX_LARGO_PERFIL = 30

/**
 * Listas de bloqueo: [sitios] (dominios o direcciones con ruta, normalizados), [apps] (paquetes)
 * y [partes] (claves de [PARTES], sin prefijo). Siempre ordenadas y sin repetir.
 */
data class Listas(
    val sitios: List<String> = emptyList(),
    val apps: List<String> = emptyList(),
    val partes: List<String> = emptyList(),
) {
    /**
     * Los sitios sin ruta: lo único que va al filtro DNS de la VPN, que solo ve dominios. Las
     * direcciones con ruta y las partes se bloquean cuando se ven en pantalla.
     */
    val sitiosEnteros: List<String> by lazy { sitios.filter { '/' !in it } }

    /** True si algo se bloquea por lo que se ve en pantalla: apps, direcciones con ruta o partes. */
    val usaAccesibilidad: Boolean get() = apps.isNotEmpty() || partes.isNotEmpty() || sitios.size > sitiosEnteros.size

    val vacias: Boolean get() = sitios.isEmpty() && apps.isEmpty() && partes.isEmpty()

    /** Los objetivos de las listas ("app:...", "sitio:...", "parte:..."). */
    val objetivos: List<Objetivo>
        get() = apps.mapNotNull { Objetivo.crear(TipoObjetivo.APP, it) } +
            sitios.mapNotNull { Objetivo.crear(TipoObjetivo.SITIO, it) } +
            partes.mapNotNull { Objetivo.crear(TipoObjetivo.PARTE, it) }

    /** True si [objetivo] está tal cual en las listas (un sitio con ruta no está por estar su dominio). */
    fun contiene(objetivo: Objetivo): Boolean = when (objetivo.tipo) {
        TipoObjetivo.APP -> objetivo.nombre in apps
        TipoObjetivo.SITIO -> objetivo.nombre in sitios
        TipoObjetivo.PARTE -> objetivo.nombre in partes
    }

    /** La unión de las dos listas, ordenada y sin repetir. */
    operator fun plus(otra: Listas): Listas =
        if (otra.vacias) this else if (vacias) otra else Listas(unir(sitios, otra.sitios), unir(apps, otra.apps), unir(partes, otra.partes))

    /** Sin los objetivos cuyas claves están en [claves] (los pausados). */
    fun sin(claves: Set<String>): Listas {
        if (claves.isEmpty()) return this
        return Listas(
            sitios.filter { Objetivo.sitio(it).clave !in claves },
            apps.filter { Objetivo.app(it).clave !in claves },
            partes.filter { Objetivo.parte(it).clave !in claves },
        )
    }

    /** True si todo lo de [otra] está también en estas listas. */
    fun incluye(otra: Listas): Boolean =
        sitios.containsAll(otra.sitios) && apps.containsAll(otra.apps) && partes.containsAll(otra.partes)

    /** Pone las listas en el objeto JSON [o] (el de un perfil): "sitios", "apps" y "partes". */
    fun escribirEn(o: JSONObject): JSONObject =
        o.put("sitios", JSONArray(sitios)).put("apps", JSONArray(apps)).put("partes", JSONArray(partes))

    companion object {
        val VACIAS = Listas()

        private fun unir(a: List<String>, b: List<String>): List<String> =
            if (b.isEmpty() || a.containsAll(b)) a else (a + b).toSortedSet().toList()

        /** Listas ordenadas y sin repetir; las partes que no se conocen se descartan. */
        fun normalizadas(sitios: Collection<String>, apps: Collection<String>, partes: Collection<String>): Listas =
            Listas(
                sitios.toSortedSet().toList(),
                apps.toSortedSet().toList(),
                partes.map { it.lowercase() }.filter { it in PARTES }.toSortedSet().toList(),
            )

        /** Lee "sitios", "apps" y "partes" del objeto JSON [o] (sin "partes", ninguna). */
        fun desdeJson(o: JSONObject): Listas =
            normalizadas(cadenas(o.optJSONArray("sitios")), cadenas(o.optJSONArray("apps")), cadenas(o.optJSONArray("partes")))

        /** Los textos no vacíos de [a], sin espacios alrededor. */
        internal fun cadenas(a: JSONArray?): List<String> {
            if (a == null) return emptyList()
            return (0 until a.length()).mapNotNull { i -> a.optString(i, "").trim().takeIf { it.isNotEmpty() } }
        }
    }
}

/** Un perfil: un [nombre] (1 a [MAX_LARGO_PERFIL] caracteres, único sin distinguir mayúsculas) y sus [listas]. */
data class Perfil(val nombre: String, val listas: Listas = Listas.VACIAS) {
    /** {"nombre": "Principal", "sitios": [...], "apps": [...], "partes": [...]} */
    fun aJson(): JSONObject = listas.escribirEn(JSONObject().put("nombre", nombre))
}

/** Lo que dice [nombreDePerfil] de un nombre que no vale, o null si vale. */
enum class ErrorNombrePerfil(val texto: String) {
    VACIO("Escribe un nombre."),
    LARGO("Usa como mucho $MAX_LARGO_PERFIL caracteres."),
    REPETIDO("Ya hay un perfil con ese nombre."),
}

/**
 * Comprueba el nombre [texto] para un perfil nuevo o para renombrar [actual]: sin espacios
 * alrededor, de 1 a [MAX_LARGO_PERFIL] caracteres y distinto (sin distinguir mayúsculas) de los
 * otros perfiles de [perfiles]. Devuelve el nombre limpio o el error.
 */
fun nombreDePerfil(texto: String, perfiles: List<Perfil>, actual: String? = null): Pair<String?, ErrorNombrePerfil?> {
    val nombre = texto.trim().replace(Regex("\\s+"), " ")
    return when {
        nombre.isEmpty() -> null to ErrorNombrePerfil.VACIO
        nombre.length > MAX_LARGO_PERFIL -> null to ErrorNombrePerfil.LARGO
        perfiles.any { it.nombre != actual && it.nombre.equals(nombre, ignoreCase = true) } -> null to ErrorNombrePerfil.REPETIDO
        else -> nombre to null
    }
}

/**
 * Lee la lista "perfiles". Los nombres se limpian (sin espacios alrededor ni repetidos); uno que
 * no vale (vacío, de más de [MAX_LARGO_PERFIL] caracteres o que no es texto) pasa a ser "Perfil N"
 * (N, su posición, o el siguiente número libre). Los repetidos (sin distinguir mayúsculas) se
 * unen en el primero. Devuelve una lista vacía si no hay ninguno.
 */
internal fun leerPerfiles(a: JSONArray?): List<Perfil> {
    if (a == null) return emptyList()
    val perfiles = mutableListOf<Perfil>()
    for (i in 0 until a.length()) {
        val o = a.optJSONObject(i) ?: continue
        val escrito = (o.opt("nombre") as? String).orEmpty().trim().replace(Regex("\\s+"), " ")
        val nombre = escrito.takeIf { it.isNotEmpty() && it.length <= MAX_LARGO_PERFIL }
            ?: generateSequence(i + 1) { it + 1 }.map { "Perfil $it" }
                .first { n -> perfiles.none { it.nombre.equals(n, ignoreCase = true) } }
        val listas = Listas.desdeJson(o)
        val previo = perfiles.indexOfFirst { it.nombre.equals(nombre, ignoreCase = true) }
        if (previo < 0) perfiles += Perfil(nombre, listas) else perfiles[previo] = perfiles[previo].copy(listas = perfiles[previo].listas + listas)
    }
    return perfiles
}
