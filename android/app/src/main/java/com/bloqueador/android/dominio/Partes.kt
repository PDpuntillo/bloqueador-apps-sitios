package com.bloqueador.android.dominio

// Partes de algunas apps y sitios (YouTube Shorts, Instagram Reels, Facebook Reels): qué son, cómo
// se reconocen en el navegador (por la dirección) y dentro de sus apps (por los ids de las vistas
// que muestran), y el detector que lo comprueba.

/** Las partes fijas, con su nombre para mostrar. Su clave va sin prefijo en `partes` y con "parte:" en los límites. */
val PARTES: Map<String, String> = linkedMapOf(
    "youtube_shorts" to "YouTube Shorts",
    "instagram_reels" to "Instagram Reels",
    "facebook_reels" to "Facebook Reels",
)

/**
 * Dónde está cada parte en el navegador: direcciones con ruta (ver [Direccion.esDe]), que incluyen
 * los subdominios (m.youtube.com, web.facebook.com) y lo que cuelga de la ruta ("/shorts/abc"),
 * pero no otra ruta que empiece igual ("/reelsalgo").
 */
val DIRECCIONES_DE_PARTES: Map<String, List<String>> = mapOf(
    "youtube_shorts" to listOf("youtube.com/shorts"),
    "instagram_reels" to listOf("instagram.com/reels", "instagram.com/reel"),
    "facebook_reels" to listOf("facebook.com/reel", "facebook.com/reels"),
)

/** True si la parte [clave] es la página que muestra [direccion]. */
fun parteEnDireccion(clave: String, direccion: Direccion): Boolean =
    DIRECCIONES_DE_PARTES[clave].orEmpty().any { direccion.esDe(it) }

/**
 * Cómo se reconoce una parte dentro de su app. [paquete]: la app. [ids]: nombres de vistas
 * (resource-id) que solo están en pantalla mientras se ve la parte; se escriben sin
 * "paquete:id/" (se completa con [paquete]) o enteros, si la app usa los recursos de otro paquete.
 * [pestanas]: textos de la descripción (content-description) de una pestaña que, si está
 * seleccionada, indica que se ve la parte (sin distinguir mayúsculas).
 */
class ParteEnApp(val paquete: String, val ids: List<String>, val pestanas: List<String> = emptyList())

// ================================================================================================
// TABLA DE IDS DE LAS APPS — A CONFIRMAR EN EL TELÉFONO
//
// Candidatos de conocimiento público, sin verificar: las apps los cambian al actualizarse. Para
// verlos, con la parte abierta en la app: `adb shell uiautomator dump` y buscar resource-id en el
// XML, o una app de inspección de accesibilidad. Basta con UN id que esté en pantalla solo
// mientras se ve la parte (no, por ejemplo, en una fila de Shorts del Inicio). Agregar o quitar
// ids aquí no requiere tocar nada más.
// ================================================================================================
val PARTES_EN_APPS: Map<String, ParteEnApp> = linkedMapOf(
    "youtube_shorts" to ParteEnApp(
        paquete = "com.google.android.youtube",
        ids = listOf("reel_recycler", "reel_player_page_container", "reel_watch_player"),
    ),
    "instagram_reels" to ParteEnApp(
        paquete = "com.instagram.android",
        ids = listOf("clips_viewer_view_pager", "clips_viewer_container"),
    ),
    "facebook_reels" to ParteEnApp(
        paquete = "com.facebook.katana",
        ids = listOf("reels_viewer_container"),
        // Facebook casi no pone ids: también vale la pestaña «Reels» seleccionada.
        pestanas = listOf("Reels"),
    ),
)
// ================================================================================================

/** Las apps donde se reconoce alguna parte. */
val PAQUETES_CON_PARTES: Set<String> = PARTES_EN_APPS.values.mapTo(HashSet()) { it.paquete }

/** Las partes de [partes] que se reconocen dentro de la app [paquete]. */
fun partesDeApp(paquete: String, partes: Collection<String>): List<String> =
    partes.filter { PARTES_EN_APPS[it]?.paquete == paquete }

/** El id completo de una vista: "paquete:id/nombre" (o [nombre] tal cual, si ya lo es). */
fun idCompleto(paquete: String, nombre: String): String = if (":id/" in nombre) nombre else "$paquete:id/$nombre"

/** Lo que mira el detector de cada nodo del árbol de accesibilidad (copiado, para no depender de Android). */
data class NodoVista(val visible: Boolean, val seleccionado: Boolean = false, val descripcion: String? = null)

/**
 * Las búsquedas que hace el detector en el árbol de la ventana activa. En el teléfono son
 * findAccessibilityNodeInfosByViewId y findAccessibilityNodeInfosByText del nodo raíz: buscan
 * dentro de la app, sin recorrer todo el árbol desde el Bloqueador.
 */
interface ArbolVistas {
    /** Los nodos con el id completo [id] ("com.google.android.youtube:id/reel_recycler"). */
    fun porId(id: String): List<NodoVista>

    /** Los nodos cuyo texto o descripción contiene [texto], sin distinguir mayúsculas. */
    fun porTexto(texto: String): List<NodoVista>
}

/**
 * Las partes de [buscadas] que se ven en la app [paquete], la que está en primer plano. Una parte
 * se ve si alguna vista con uno de sus ids está a la vista, o si una de sus pestañas está
 * seleccionada y a la vista. Pregunta lo mínimo: nada si ninguna parte buscada es de esta app, y
 * deja de buscar una parte en cuanto la encuentra.
 */
fun partesEnPantalla(paquete: String, buscadas: Collection<String>, arbol: ArbolVistas): Set<String> {
    val vistas = LinkedHashSet<String>()
    for (clave in buscadas) {
        val parte = PARTES_EN_APPS[clave]?.takeIf { it.paquete == paquete } ?: continue
        val porId = parte.ids.any { nombre -> arbol.porId(idCompleto(paquete, nombre)).any { it.visible } }
        if (porId || parte.pestanas.any { pestanaSeleccionada(arbol, it) }) vistas += clave
    }
    return vistas
}

/** True si hay una pestaña seleccionada y a la vista cuya descripción contiene [texto]. */
private fun pestanaSeleccionada(arbol: ArbolVistas, texto: String): Boolean =
    arbol.porTexto(texto).any { n ->
        n.visible && n.seleccionado && n.descripcion?.contains(texto, ignoreCase = true) == true
    }
