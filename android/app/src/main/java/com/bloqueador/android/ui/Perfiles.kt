package com.bloqueador.android.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import com.bloqueador.android.datos.Almacen
import com.bloqueador.android.dominio.Config
import com.bloqueador.android.dominio.MAX_LARGO_PERFIL
import com.bloqueador.android.dominio.Perfil
import com.bloqueador.android.dominio.enumerar
import com.bloqueador.android.dominio.nombreDePerfil
import com.bloqueador.android.dominio.plural

/** Un chip por perfil, para elegir uno con un toque. El [elegido] va marcado. */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun ChipsPerfil(
    perfiles: List<Perfil>,
    elegido: String,
    onElegir: (String) -> Unit,
    habilitado: Boolean = true,
) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        perfiles.forEach { p ->
            FilterChip(
                selected = p.nombre == elegido,
                onClick = { onElegir(p.nombre) },
                label = { Text(p.nombre) },
                enabled = habilitado || p.nombre == elegido,
                colors = coloresChip(),
            )
        }
    }
}

/** "Perfil: Trabajo ▾": abre un menú con los perfiles para elegir otro (por ejemplo, el de un horario). */
@Composable
fun MenuPerfil(config: Config, actual: String, onElegir: (String) -> Unit) {
    var abierto by remember { mutableStateOf(false) }
    Box {
        TextButton(onClick = { abierto = true }, contentPadding = PaddingValues(horizontal = 0.dp)) {
            Text("Perfil: $actual")
            Icon(Icons.Filled.ArrowDropDown, contentDescription = "Cambiar el perfil")
        }
        DropdownMenu(expanded = abierto, onDismissRequest = { abierto = false }) {
            config.perfiles.forEach { p ->
                DropdownMenuItem(
                    text = { Text(p.nombre) },
                    onClick = {
                        abierto = false
                        onElegir(p.nombre)
                    },
                    trailingIcon = if (p.nombre == actual) {
                        { Icon(Icons.Filled.Check, contentDescription = null) }
                    } else {
                        null
                    },
                )
            }
        }
    }
}

/** Qué diálogo de perfiles está abierto. */
private enum class DialogoPerfil { NUEVO, RENOMBRAR, BORRAR }

/**
 * El selector de perfil de las listas de apps y sitios: un chip por perfil y los botones para
 * crear, renombrar y borrar el [elegido]. Crear y renombrar se pueden siempre (renombrar
 * actualiza los horarios, la sesión y el Pomodoro); borrar, solo si el perfil no está en uso
 * ([enUso]) y si queda otro perfil.
 */
@Composable
fun BarraPerfiles(
    config: Config,
    elegido: String,
    enUso: Boolean,
    onElegir: (String) -> Unit,
    avisar: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    var dialogo by rememberSaveable { mutableStateOf<DialogoPerfil?>(null) }
    Column(modifier = modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Perfil", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            BotonPerfil("Nuevo", Icons.Filled.Add) { dialogo = DialogoPerfil.NUEVO }
            BotonPerfil("Renombrar", Icons.Filled.Edit) { dialogo = DialogoPerfil.RENOMBRAR }
            if (config.perfiles.size > 1) {
                BotonPerfil("Borrar", Icons.Filled.Delete, habilitado = !enUso) { dialogo = DialogoPerfil.BORRAR }
            }
        }
        if (config.perfiles.size > 1) {
            ChipsPerfil(config.perfiles, elegido, onElegir)
        } else {
            TextoAyuda(
                "Con varios perfiles («Trabajo», «Noche»...) cada horario, la sesión y el Pomodoro " +
                    "bloquean sus propias listas."
            )
        }
    }

    when (dialogo) {
        DialogoPerfil.NUEVO -> DialogoNombrePerfil(
            titulo = "Nuevo perfil",
            inicial = "",
            confirmar = "Crear",
            config = config,
            actual = null,
            onGuardar = { nombre ->
                dialogo = null
                Almacen.actualizar { c -> if (nombreDePerfil(nombre, c.perfiles).second == null) c.conPerfilNuevo(nombre) else c }
                onElegir(nombre)
                avisar("Perfil creado: $nombre.")
            },
            onCancelar = { dialogo = null },
        )
        DialogoPerfil.RENOMBRAR -> DialogoNombrePerfil(
            titulo = "Renombrar perfil",
            inicial = elegido,
            confirmar = "Renombrar",
            config = config,
            actual = elegido,
            onGuardar = { nombre ->
                dialogo = null
                // Renombrar no afloja nada: se puede también durante un bloqueo.
                Almacen.actualizar { c ->
                    if (nombreDePerfil(nombre, c.perfiles, elegido).second == null) c.renombrarPerfil(elegido, nombre) else c
                }
                onElegir(nombre)
            },
            onCancelar = { dialogo = null },
        )
        DialogoPerfil.BORRAR -> DialogoConfirmar(
            titulo = "¿Borrar el perfil $elegido?",
            texto = textoBorrarPerfil(config, elegido),
            textoConfirmar = "Borrar",
            onConfirmar = {
                dialogo = null
                if (quitarDePerfil(elegido) { c -> c.sinPerfil(elegido) }) {
                    onElegir(Almacen.config.perfiles.first().nombre)
                    avisar("Perfil borrado: $elegido.")
                } else {
                    avisar("No puedes borrar un perfil en uso.")
                }
            },
            onCancelar = { dialogo = null },
        )
        null -> Unit
    }
}

/** Lo que pasa al borrar el perfil [nombre]: sus listas se pierden y lo que lo usa pasa a otro. */
private fun textoBorrarPerfil(config: Config, nombre: String): String {
    val otro = config.perfiles.first { it.nombre != nombre }.nombre
    val usos = listOfNotNull(
        config.horarios.count { it.perfil == nombre }.takeIf { it > 0 }?.let { plural(it, "horario", "horarios") },
        "la sesión".takeIf { config.sesionPerfil == nombre },
        "el Pomodoro".takeIf { config.pomodoro.perfil == nombre },
    )
    val pasan = if (usos.isEmpty()) "" else " Lo que lo usa (${enumerar(usos)}) pasa a usar «$otro»."
    return "Se borran sus listas de apps, sitios y partes.$pasan"
}

@Composable
private fun BotonPerfil(texto: String, icono: ImageVector, habilitado: Boolean = true, onClick: () -> Unit) {
    TextButton(onClick = onClick, enabled = habilitado) {
        Icon(icono, contentDescription = null, modifier = Modifier.size(ButtonDefaults.IconSize))
        Spacer(Modifier.width(ButtonDefaults.IconSpacing))
        Text(texto)
    }
}

/**
 * Pide el nombre de un perfil (nuevo, o para renombrar [actual]) y lo comprueba al escribir:
 * de 1 a [MAX_LARGO_PERFIL] caracteres y distinto de los demás (sin distinguir mayúsculas).
 */
@Composable
private fun DialogoNombrePerfil(
    titulo: String,
    inicial: String,
    confirmar: String,
    config: Config,
    actual: String?,
    onGuardar: (String) -> Unit,
    onCancelar: () -> Unit,
) {
    var texto by rememberSaveable { mutableStateOf(inicial) }
    val (nombre, error) = nombreDePerfil(texto, config.perfiles, actual)
    val sinCambios = actual != null && nombre == actual
    fun guardar() {
        if (nombre != null && !sinCambios) onGuardar(nombre)
    }
    AlertDialog(
        onDismissRequest = onCancelar,
        title = { Text(titulo) },
        text = {
            OutlinedTextField(
                value = texto,
                onValueChange = { texto = it.take(MAX_LARGO_PERFIL + 10) },
                label = { Text("Nombre") },
                placeholder = { Text("Trabajo") },
                singleLine = true,
                isError = error != null && texto.isNotEmpty(),
                supportingText = { Text(if (texto.isNotEmpty()) error?.texto.orEmpty() else "") },
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences, imeAction = ImeAction.Done),
                keyboardActions = KeyboardActions(onDone = { guardar() }),
            )
        },
        confirmButton = {
            TextButton(onClick = { guardar() }, enabled = nombre != null && !sinCambios) { Text(confirmar) }
        },
        dismissButton = { TextButton(onClick = onCancelar) { Text("Cancelar") } },
    )
}
