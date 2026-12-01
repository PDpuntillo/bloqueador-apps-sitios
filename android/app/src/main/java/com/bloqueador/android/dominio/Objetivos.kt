package com.bloqueador.android.dominio

// Objetivos: lo que se puede bloquear, limitar y medir. Cada uno tiene una clave de texto que lo
// identifica en la configuración y en el historial de uso (el mismo formato que en Windows).

enum class TipoObjetivo(val prefijo: String) {
    APP("app"),       // nombre = paquete de la app ("com.instagram.android")
    SITIO("sitio"),   // nombre = dominio normalizado ("instagram.com") o dirección con ruta ("reddit.com/r/popular")
    PARTE("parte"),   // nombre = una de [PARTES] (ver Partes.kt)
}

/**
 * Algo que se puede bloquear, limitar y medir: una app, un sitio (incluye sus subdominios) o una
 * parte. Su [clave] es "app:com.instagram.android", "sitio:instagram.com", "sitio:reddit.com/r/popular"
 * (un sitio con ruta) o "parte:youtube_shorts".
 */
data class Objetivo(val tipo: TipoObjetivo, val nombre: String) : Comparable<Objetivo> {
    val clave: String get() = "${tipo.prefijo}:$nombre"

    /** True si es un sitio entero, sin ruta: lo único que se reconoce por el dominio (y que la VPN puede bloquear). */
    val sitioEntero: Boolean get() = tipo == TipoObjetivo.SITIO && '/' !in nombre

    /** Nombre para mostrar de un sitio o una parte. Las apps se muestran con su nombre visible, que da Android. */
    val nombreVisible: String get() = if (tipo == TipoObjetivo.PARTE) PARTES[nombre] ?: nombre else nombre

    /**
     * True si es un sitio o una parte que se ve en el navegador que muestra [direccion]. Un sitio
     * con ruta o una parte también hacen "ver" su dominio: con youtube.com/shorts a la vista se
     * ven sitio:youtube.com y parte:youtube_shorts.
     */
    fun seVeEn(direccion: Direccion): Boolean = when (tipo) {
        TipoObjetivo.APP -> false
        TipoObjetivo.SITIO -> direccion.esDe(nombre)
        TipoObjetivo.PARTE -> parteEnDireccion(nombre, direccion)
    }

    /** Apps primero, luego sitios y partes; dentro de cada tipo, por nombre. */
    override fun compareTo(other: Objetivo): Int = compareValuesBy(this, other, { it.tipo.ordinal }, { it.nombre })

    companion object {
        fun app(paquete: String) = Objetivo(TipoObjetivo.APP, paquete)
        fun sitio(dominio: String) = Objetivo(TipoObjetivo.SITIO, dominio)
        fun parte(clave: String) = Objetivo(TipoObjetivo.PARTE, clave)

        /**
         * Lee una clave ("app:...", "sitio:...", "parte:..."). Normaliza el sitio con
         * [normalizarSitio] (minúsculas, sin "www.", la ruta sin "?", "#" ni "/" al final). Los
         * paquetes pueden tener mayúsculas (com.UCMobile.intl): se dejan como están. Devuelve null
         * si la clave no vale.
         */
        fun desdeClave(clave: String): Objetivo? {
            val prefijo = clave.substringBefore(':', "").trim()
            val tipo = TipoObjetivo.entries.firstOrNull { it.prefijo == prefijo } ?: return null
            val nombre = clave.substringAfter(':').trim()
            return crear(tipo, nombre)
        }

        /** Como [desdeClave], con el tipo y el nombre por separado (el formato viejo de los límites). */
        fun crear(tipo: TipoObjetivo, nombre: String): Objetivo? = when (tipo) {
            TipoObjetivo.APP -> nombre.trim().takeIf { it.isNotEmpty() && it.none(Char::isWhitespace) }?.let(::app)
            TipoObjetivo.SITIO -> normalizarSitio(nombre)?.let(::sitio)
            TipoObjetivo.PARTE -> nombre.trim().lowercase().takeIf { it in PARTES }?.let(::parte)
        }
    }
}
