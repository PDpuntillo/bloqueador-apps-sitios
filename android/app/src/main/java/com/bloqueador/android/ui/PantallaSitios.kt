package com.bloqueador.android.ui

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.bloqueador.android.datos.Almacen
import com.bloqueador.android.dominio.Config
import com.bloqueador.android.dominio.Estado
import com.bloqueador.android.dominio.PARTES
import com.bloqueador.android.dominio.SITIOS_RAPIDOS
import com.bloqueador.android.dominio.SitioRapido
import com.bloqueador.android.dominio.normalizarSitio

/**
 * Confirmación pendiente en Sitios. Al confirmar se agregan [sitios] y [partes], y se bloquean
 * [apps]. [rapido] es el nombre del botón de "Agregar rápido" que la abrió ("" si no). Después de
 * agregar sus sitios se ofrece bloquear también sus apps. [escrito] indica que los sitios
 * vienen del campo de texto, que se vacía al confirmar.
 */
private class Pendiente(
    val titulo: String,
    val texto: String,
    val sitios: List<String>,
    val apps: List<String>,
    val rapido: String,
    val escrito: Boolean,
    val partes: List<String> = emptyList(),
)

/** Así el diálogo sigue abierto al girar la pantalla. */
private val GUARDAR_PENDIENTE = listSaver<Pendiente?, Any>(
    save = { p ->
        if (p == null) {
            emptyList()
        } else {
            listOf(p.titulo, p.texto, ArrayList(p.sitios), ArrayList(p.apps), p.rapido, p.escrito, ArrayList(p.partes))
        }
    },
    restore = { l ->
        Pendiente(
            titulo = l[0] as String,
            texto = l[1] as String,
            sitios = (l[2] as List<*>).filterIsInstance<String>(),
            apps = (l[3] as List<*>).filterIsInstance<String>(),
            rapido = l[4] as String,
            escrito = l[5] as Boolean,
            partes = (l[6] as List<*>).filterIsInstance<String>(),
        )
    },
)

/** Lo que se aclara al agregar una dirección con ruta. */
private const val SOLO_ESA_PARTE = "Se bloquea solo esa parte del sitio, y solo en el navegador."

/** "Se agregará x.com. Este perfil está en uso: ..." para confirmar sitios de un perfil en uso ([estado]). */
private fun textoSitiosEnBloqueo(dominios: List<String>, estado: Estado): String =
    if (dominios.size == 1) {
        "Se agregará ${dominios[0]}. " + textoAgregarEnBloqueo(estado, "este sitio", "lo")
    } else {
        "Se agregarán: ${dominios.joinToString(", ")}. " + textoAgregarEnBloqueo(estado, "estos sitios", "los", plural = true)
    }

/** Apps de [sitio] que están instaladas (y activadas) pero todavía no están en el perfil [perfil]. */
private fun appsSinBloquear(context: Context, sitio: SitioRapido, perfil: String): List<String> {
    val bloqueadas = Almacen.config.listasDe(perfil).apps
    val pm = context.packageManager
    return sitio.apps.filter { it !in bloqueadas && instalada(pm, it) }
}

@Suppress("DEPRECATION")
private fun instalada(pm: PackageManager, paquete: String): Boolean = try {
    val info = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
        pm.getApplicationInfo(paquete, PackageManager.ApplicationInfoFlags.of(0L))
    } else {
        pm.getApplicationInfo(paquete, 0)
    }
    info.enabled
} catch (e: PackageManager.NameNotFoundException) {
    false
} catch (e: RuntimeException) {
    false
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun PantallaSitios(
    config: Config,
    enUso: Boolean,
    perfil: String,
    alElegirPerfil: (String) -> Unit,
    avisar: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val foco = LocalFocusManager.current
    var texto by rememberSaveable { mutableStateOf("") }
    var error by rememberSaveable { mutableStateOf<String?>(null) }
    var pendiente by rememberSaveable(stateSaver = GUARDAR_PENDIENTE) { mutableStateOf<Pendiente?>(null) }
    val listas = config.listasDe(perfil)
    val actuales = remember(listas.sitios) { listas.sitios.toHashSet() }

    /** Las listas guardadas del perfil elegido (no las que muestra la pantalla). */
    fun guardadas() = Almacen.config.listasDe(perfil)

    /** Guarda los dominios y dice cuáles se agregaron. */
    fun guardar(dominios: List<String>, aclaracion: String = "") {
        Almacen.actualizar { c -> c.conListas(perfil) { it.copy(sitios = it.sitios + dominios) } }
        avisar("Agregado: ${dominios.joinToString(", ")}$aclaracion.")
    }

    /** Si la app del botón rápido [nombre] está instalada y sin bloquear, ofrece bloquearla. */
    fun ofrecerApps(nombre: String) {
        val sitio = SITIOS_RAPIDOS.find { it.nombre == nombre } ?: return
        val apps = appsSinBloquear(context, sitio, perfil)
        if (apps.isEmpty()) return
        val estado = bloqueoDelPerfil(perfil)
        val aviso = if (estado != null) "\n\n" + textoAgregarEnBloqueo(estado, "su app", "la") else ""
        pendiente = Pendiente(
            titulo = "Bloquear la app de $nombre",
            texto = "La app de $nombre puede saltarse el filtro de sitios. ¿Bloquearla también?$aviso",
            sitios = emptyList(),
            apps = apps,
            rapido = nombre,
            escrito = false,
        )
    }

    fun agregarRapido(sitio: SitioRapido) {
        val faltan = sitio.dominios.filter { it !in guardadas().sitios }.distinct()
        if (faltan.isEmpty()) {
            avisar("${sitio.nombre} ya está en la lista.")
            return
        }
        val estado = bloqueoDelPerfil(perfil)
        if (estado != null) {
            pendiente = Pendiente(
                titulo = "¿Bloquear ${sitio.nombre}?",
                texto = textoSitiosEnBloqueo(faltan, estado),
                sitios = faltan,
                apps = emptyList(),
                rapido = sitio.nombre,
                escrito = false,
            )
        } else {
            guardar(faltan)
            ofrecerApps(sitio.nombre)
        }
    }

    fun agregarEscrito() {
        val escrito = texto.trim()
        if (escrito.isEmpty()) return
        // Un sitio entero ("reddit.com") o una dirección con ruta ("reddit.com/r/popular").
        val sitio = normalizarSitio(escrito)
        if (sitio == null) {
            error = "«$escrito» no parece una dirección web. Ejemplo: youtube.com o reddit.com/r/popular"
            return
        }
        // El aviso va en el propio campo: un aviso abajo quedaría tapado por el teclado.
        if (sitio in guardadas().sitios) {
            error = "«$sitio» ya está en la lista."
            return
        }
        val dominio = sitio.substringBefore('/')
        if (sitio != dominio && dominio in guardadas().sitios) {
            error = "«$dominio» ya está en la lista: se bloquea entero."
            return
        }
        error = null
        val conRuta = sitio != dominio
        val estado = bloqueoDelPerfil(perfil)
        if (estado != null) {
            foco.clearFocus()
            pendiente = Pendiente(
                titulo = "¿Bloquear $sitio?",
                texto = textoSitiosEnBloqueo(listOf(sitio), estado) + if (conRuta) " $SOLO_ESA_PARTE" else "",
                sitios = listOf(sitio),
                apps = emptyList(),
                rapido = "",
                escrito = true,
            )
        } else {
            guardar(listOf(sitio), if (conRuta) " (solo esa parte del sitio, en el navegador)" else "")
            texto = ""
            foco.clearFocus()
        }
    }

    fun quitar(sitio: String) {
        if (quitarDePerfil(perfil) { c -> c.conListas(perfil) { it.copy(sitios = it.sitios - sitio) } }) {
            avisar("Quitado: $sitio.")
        } else {
            avisar(NO_QUITAR_EN_USO)
        }
    }

    /** Agrega la parte [clave] a la lista; si el perfil está en uso, antes lo confirma. */
    fun agregarParte(clave: String) {
        val nombre = PARTES[clave] ?: clave
        val estado = bloqueoDelPerfil(perfil)
        if (estado != null) {
            pendiente = Pendiente(
                titulo = "¿Bloquear $nombre?",
                texto = textoAgregarEnBloqueo(estado, nombre, "lo"),
                sitios = emptyList(),
                apps = emptyList(),
                rapido = "",
                escrito = false,
                partes = listOf(clave),
            )
        } else {
            Almacen.actualizar { c -> c.conListas(perfil) { it.copy(partes = it.partes + clave) } }
            avisar("Agregado: $nombre.")
        }
    }

    fun quitarParte(clave: String) {
        val nombre = PARTES[clave] ?: clave
        if (quitarDePerfil(perfil) { c -> c.conListas(perfil) { it.copy(partes = it.partes - clave) } }) {
            avisar("Quitado: $nombre.")
        } else {
            avisar(NO_QUITAR_EN_USO)
        }
    }

    LazyColumn(modifier = modifier, contentPadding = PaddingValues(top = 8.dp, bottom = MARGEN)) {
        item(key = "perfiles") {
            BarraPerfiles(
                config = config,
                elegido = perfil,
                enUso = enUso,
                onElegir = alElegirPerfil,
                avisar = avisar,
                modifier = Modifier.padding(start = MARGEN, end = MARGEN, bottom = 8.dp),
            )
        }
        item(key = "campo") {
            val mensajeError = error
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = MARGEN),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedTextField(
                    value = texto,
                    onValueChange = {
                        texto = it
                        error = null
                    },
                    modifier = Modifier.weight(1f),
                    label = { Text("Dirección web") },
                    placeholder = { Text("youtube.com o reddit.com/r/popular") },
                    singleLine = true,
                    isError = mensajeError != null,
                    supportingText = if (mensajeError == null) null else {
                        { Text(mensajeError) }
                    },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { agregarEscrito() }),
                )
                // El margen superior alinea el botón con el recuadro del campo (el título ocupa 8 dp).
                Button(onClick = { agregarEscrito() }, modifier = Modifier.padding(top = 12.dp)) {
                    Text("Agregar")
                }
            }
        }
        item(key = "ayuda") {
            TextoAyuda(
                "También se bloquean sus subdominios (www., m., etc.). Una dirección con ruta, como " +
                    "reddit.com/r/popular, bloquea solo esa parte del sitio, y solo en el navegador.",
                Modifier.padding(start = MARGEN, end = MARGEN, top = 4.dp),
            )
        }
        item(key = "rapido") {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(start = MARGEN, end = MARGEN, top = 16.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Text("Agregar rápido", style = MaterialTheme.typography.titleSmall)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    SITIOS_RAPIDOS.forEach { sitio ->
                        // Marcado solo si ya están todos sus dominios.
                        val yaEstan = sitio.dominios.all { it in actuales }
                        FilterChip(
                            selected = yaEstan,
                            onClick = { agregarRapido(sitio) },
                            label = { Text(sitio.nombre) },
                            enabled = !yaEstan,
                            leadingIcon = {
                                Icon(
                                    imageVector = if (yaEstan) Icons.Filled.Check else Icons.Filled.Add,
                                    contentDescription = null,
                                    modifier = Modifier.size(FilterChipDefaults.IconSize),
                                )
                            },
                            colors = coloresChip(),
                        )
                    }
                }
                TextoAyuda(
                    "Incluye los dominios de sus videos e imágenes. Su app no pasa por este filtro: " +
                        "si la tienes instalada, te ofrecemos bloquearla también."
                )
            }
        }

        item(key = "titulo_partes") { Encabezado("Partes de sitios y apps") }
        item(key = "ayuda_partes") {
            TextoAyuda(
                "Bloquean solo esa parte, en su app (YouTube, Instagram o Facebook) y en el navegador: " +
                    "el resto sigue disponible. Una dirección con ruta (reddit.com/r/popular) bloquea " +
                    "solo esa parte del sitio, y solo en el navegador. Las dos necesitan el bloqueo de " +
                    "apps (servicio de accesibilidad) activado.",
                Modifier.padding(horizontal = MARGEN),
            )
        }
        items(PARTES.keys.toList(), key = { "p:$it" }) { clave ->
            val marcada = clave in listas.partes
            // Durante un bloqueo se pueden agregar, no quitar.
            val habilitada = !(marcada && enUso)
            ListItem(
                modifier = Modifier.toggleable(
                    value = marcada,
                    enabled = habilitada,
                    role = Role.Switch,
                    onValueChange = { if (it) agregarParte(clave) else quitarParte(clave) },
                ),
                headlineContent = { Text(PARTES.getValue(clave)) },
                trailingContent = { Switch(checked = marcada, onCheckedChange = null, enabled = habilitada) },
            )
        }
        if (enUso && listas.partes.isNotEmpty()) {
            item(key = "aviso_bloqueo_partes") {
                AvisoBloqueo(
                    NO_QUITAR_EN_USO,
                    Modifier.padding(horizontal = MARGEN, vertical = 4.dp),
                )
            }
        }

        item(key = "titulo") { Encabezado("Sitios bloqueados (${listas.sitios.size})") }
        if (enUso && listas.sitios.isNotEmpty()) {
            item(key = "aviso_bloqueo") {
                AvisoBloqueo(
                    NO_QUITAR_EN_USO,
                    Modifier.padding(horizontal = MARGEN, vertical = 4.dp),
                )
            }
        }
        if (listas.sitios.isEmpty()) {
            item(key = "vacio") { TextoVacio("Todavía no hay sitios en este perfil.") }
        }
        items(listas.sitios.distinct(), key = { "s:$it" }) { sitio ->
            ListItem(
                headlineContent = { Text(sitio, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                supportingContent = if ('/' in sitio) {
                    { Text("Solo esa parte, en el navegador") }
                } else {
                    null
                },
                trailingContent = {
                    IconButton(onClick = { quitar(sitio) }, enabled = !enUso) {
                        Icon(Icons.Filled.Delete, contentDescription = "Quitar $sitio")
                    }
                },
            )
        }
    }

    pendiente?.let { p ->
        DialogoConfirmar(
            titulo = p.titulo,
            texto = p.texto,
            textoConfirmar = "Bloquear",
            onConfirmar = {
                pendiente = null
                if (p.sitios.isNotEmpty()) guardar(p.sitios)
                if (p.partes.isNotEmpty()) {
                    Almacen.actualizar { c -> c.conListas(perfil) { it.copy(partes = it.partes + p.partes) } }
                    avisar("Agregado: ${p.partes.joinToString(", ") { PARTES[it] ?: it }}.")
                }
                if (p.apps.isNotEmpty()) {
                    bloquearApps(perfil, p.apps)
                    avisar("App bloqueada: ${p.rapido}.")
                }
                if (p.escrito) {
                    texto = ""
                    foco.clearFocus()
                }
                // Después de los sitios de un botón rápido, se ofrecen sus apps.
                if (p.sitios.isNotEmpty() && p.rapido.isNotEmpty()) ofrecerApps(p.rapido)
            },
            onCancelar = { pendiente = null },
        )
    }
}
