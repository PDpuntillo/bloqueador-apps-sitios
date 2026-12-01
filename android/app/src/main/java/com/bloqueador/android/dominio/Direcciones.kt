package com.bloqueador.android.dominio

/**
 * Una dirección web vista en la barra de direcciones de un navegador: el [host] normalizado
 * (minúsculas, sin "www.") y la [ruta], en minúsculas y sin "?", "#" ni "/" al final ("" en la
 * página principal o si el navegador solo muestra el sitio). Solo sirve para compararla con lo
 * que se mide o se bloquea: no se guarda.
 */
data class Direccion(val host: String, val ruta: String = "") {

    /**
     * True si es del [sitio] de una lista o un límite: un dominio ("youtube.com", también sus
     * subdominios, como m.youtube.com) o una dirección con ruta ("reddit.com/r/popular": esa ruta
     * y lo que cuelga de ella, como "/r/popular/top", pero no "/r/popularity").
     */
    fun esDe(sitio: String): Boolean {
        if (!Dominios.bloqueado(host, setOf(sitio.substringBefore('/')))) return false
        val tramo = sitio.substringAfter('/', "")
        return tramo.isEmpty() || rutaEmpiezaCon(ruta, "/$tramo")
    }

    companion object {
        /** Caracteres invisibles (marcas de sentido del texto) que algunos navegadores ponen alrededor de la dirección. */
        private val INVISIBLES = Regex("[\\u200B-\\u200F\\u202A-\\u202E\\u2060\\uFEFF]")

        /**
         * Lee el texto de una barra de direcciones. Según el navegador viene con o sin "https://"
         * y "www.", y con o sin la ruta: "https://www.youtube.com/shorts/abc",
         * "m.youtube.com/shorts/abc?feature=share" o solo "youtube.com" (entonces no se pueden
         * reconocer las rutas ni las partes). Devuelve null si no es una dirección (por ejemplo,
         * lo que estás buscando).
         */
        fun leer(texto: String?): Direccion? {
            if (texto == null) return null
            val limpio = texto.replace(INVISIBLES, "").trim().lowercase()
            if (limpio.isEmpty()) return null
            val sinEsquema = limpio.substringAfter("://")
            val corte = sinEsquema.indexOfFirst { it == '/' || it == '?' || it == '#' }
            val host = Dominios.normalizar(if (corte < 0) sinEsquema else sinEsquema.substring(0, corte)) ?: return null
            val resto = if (corte < 0) "" else sinEsquema.substring(corte)
            val ruta = if (resto.startsWith('/')) resto.takeWhile { it != '?' && it != '#' }.trimEnd('/') else ""
            return Direccion(host, ruta)
        }
    }
}

/**
 * True si [ruta] empieza con el tramo [prefijo] ("/r/popular") entero: es igual, o sigue con "/".
 * [ruta] ya viene sin "?" ni "#" (ver [Direccion]), así que también vale si seguía con ellos.
 */
internal fun rutaEmpiezaCon(ruta: String, prefijo: String): Boolean =
    ruta.startsWith(prefijo) && (ruta.length == prefijo.length || ruta[prefijo.length] == '/')

/**
 * Normaliza un sitio escrito para las listas o los límites: un dominio ("youtube.com", que
 * incluye sus subdominios) o una dirección con ruta ("reddit.com/r/popular", que se reconoce solo
 * en el navegador). Acepta una dirección copiada del navegador: "https://www.Reddit.com/r/Popular/?x=1"
 * queda "reddit.com/r/popular" (la ruta en minúsculas, sin "?", "#" ni "/" al final). Devuelve null
 * si no es una dirección válida.
 */
fun normalizarSitio(texto: String): String? {
    val d = Direccion.leer(texto) ?: return null
    val tramo = d.ruta.trim('/')
    if (tramo.any { it.isWhitespace() }) return null
    return if (tramo.isEmpty()) d.host else "${d.host}/$tramo"
}
