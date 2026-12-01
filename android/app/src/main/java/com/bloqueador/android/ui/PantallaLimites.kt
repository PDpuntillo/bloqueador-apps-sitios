package com.bloqueador.android.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.InputChip
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ListItem
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.bloqueador.android.bloqueo.Servicios
import com.bloqueador.android.datos.Almacen
import com.bloqueador.android.datos.AlmacenUso
import com.bloqueador.android.dominio.AjustesCuenta
import com.bloqueador.android.dominio.Config
import com.bloqueador.android.dominio.Limite
import com.bloqueador.android.dominio.MAX_LARGO_GRUPO
import com.bloqueador.android.dominio.MAX_MINUTOS_LIMITE
import com.bloqueador.android.dominio.Objetivo
import com.bloqueador.android.dominio.PARTES
import com.bloqueador.android.dominio.PosicionCuenta
import com.bloqueador.android.dominio.TamanoCuenta
import com.bloqueador.android.dominio.TipoObjetivo
import com.bloqueador.android.dominio.UsoHoy
import com.bloqueador.android.dominio.aperturasElegidas
import com.bloqueador.android.dominio.describir
import com.bloqueador.android.dominio.etiquetaMinutos
import com.bloqueador.android.dominio.minutosElegidos
import com.bloqueador.android.dominio.normalizarSitio
import com.bloqueador.android.dominio.plural
import com.bloqueador.android.dominio.sePuedeAflojar
import com.bloqueador.android.dominio.sePuedeCambiar
import kotlinx.coroutines.launch
import java.time.LocalDateTime

/** En los chips de tiempo: sin tope de tiempo (el límite solo cuenta aperturas). */
private const val SIN_TOPE = -1

/** Tiempos rápidos de lunes a viernes, y de sábado y domingo. 0 minutos: bloqueado todo el día. */
private val TIEMPOS_SEMANA = listOf(SIN_TOPE, 0, 15, 30, 60, 120)
private val TIEMPOS_FINDE = listOf(0, 15, 30, 60, 120)

/** "Sin tope", "0 min", "15 min", "1 h"... */
private fun etiquetaTiempo(minutos: Int): String = if (minutos == SIN_TOPE) "Sin tope" else etiquetaMinutos(minutos)

/** Reloj de arena («hourglass_empty» de Material Icons), para la pestaña Límites. */
internal val IconoLimite: ImageVector by lazy {
    ImageVector.Builder(
        name = "Limite",
        defaultWidth = 24.dp,
        defaultHeight = 24.dp,
        viewportWidth = 24f,
        viewportHeight = 24f,
    ).addPath(
        pathData = PathParser().parsePathString(
            "M6,2v6h0.01L6,8.01 10,12l-4,4 0.01,0.01H6V22h12v-5.99h-0.01L18,16l-4,-4 4,-3.99 " +
                "-0.01,-0.01H18V2H6zM16,16.5V20H8v-3.5l4,-4 4,4zM12,11.5l-4,-4V4h8v3.5l-4,4z"
        ).toNodes(),
        fill = SolidColor(Color.Black),
    ).build()
}

/** Lo elegido en un selector de tiempo: los minutos (null: sin tope) y si lo escrito no vale. */
private class Tiempo(val minutos: Int?, val invalido: Boolean)

/** Los chips mandan salvo que las casillas de horas y minutos tengan algo escrito. */
private fun leerTiempo(elegido: Int, horas: String, minutos: String): Tiempo {
    if (horas.isBlank() && minutos.isBlank()) return Tiempo(elegido.takeIf { it != SIN_TOPE }, false)
    val m = minutosElegidos(horas, minutos, MAX_MINUTOS_LIMITE, minimo = 0)
    return Tiempo(m, m == null)
}

/** Límite que se bloquearía en cuanto se guarde: se confirma antes. [anterior] es la clave del que reemplaza. */
private class LimitePendiente(val anterior: String?, val limite: Limite)

/** Así la selección de objetivos sigue al girar la pantalla. */
private val GUARDAR_SELECCION = listSaver<List<String>, String>(save = { it }, restore = { it })

/**
 * Guarda [nuevo] en lugar del límite con la clave [anterior] (o del que tenga su misma clave, si
 * [anterior] es null). Vuelve a comprobar la regla dentro de la actualización: aflojar solo se
 * puede si [sePuedeAflojar]. Al renombrar un límite compartido, su uso de hoy pasa al nombre
 * nuevo. Devuelve false si no se pudo.
 */
internal fun guardarLimite(anterior: String?, nuevo: Limite): Boolean {
    var renombrado: String? = null
    var hecho = false
    Almacen.actualizar { c ->
        val actual = c.limite(anterior ?: nuevo.clave)
        val ocupado = anterior != null && anterior != nuevo.clave && c.limite(nuevo.clave) != null
        if (ocupado || !sePuedeCambiar(actual, nuevo, c.estado().activo, AlmacenUso.hoy())) {
            c
        } else {
            hecho = true
            renombrado = actual?.clave?.takeIf { it != nuevo.clave && actual.compartido && nuevo.compartido }
            c.conLimite(nuevo, reemplaza = actual?.clave)
        }
    }
    renombrado?.let { AlmacenUso.renombrar(it, nuevo.clave) }
    return hecho
}

/** Quita [limite] si [sePuedeAflojar]. Devuelve false si no se pudo. */
internal fun quitarLimite(limite: Limite): Boolean {
    var hecho = false
    Almacen.actualizar { c ->
        val actual = c.limite(limite.clave)
        if (actual == null || !sePuedeAflojar(actual, c.estado().activo, AlmacenUso.hoy())) {
            c
        } else {
            hecho = true
            c.sinLimite(actual.clave)
        }
    }
    return hecho
}

/** Por qué no se puede aflojar el límite [limite] ([nombre]). [accion]: "quitar" o "aflojar". */
private fun motivoNoAflojar(limite: Limite, nombre: String, accion: String): String {
    val hoy = AlmacenUso.hoy()
    return when {
        Almacen.config.estado().activo -> "Durante un bloqueo no puedes $accion límites."
        limite.clave in hoy.dia.agotados || hoy.agotadoConTope(limite) ->
            "Hoy ya se acabó $nombre: podrás $accion su límite mañana."
        else -> "Hoy $nombre ya te bloqueó algo: podrás $accion su límite mañana."
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun PantallaLimites(
    config: Config,
    bloqueado: Boolean,
    ahora: LocalDateTime,
    servicios: EstadoServicios,
    catalogo: CatalogoApps,
    reanudaciones: Int,
    avisar: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val foco = LocalFocusManager.current
    val scope = rememberCoroutineScope()
    val listaEstado = rememberLazyListState()
    val tamIcono = with(LocalDensity.current) { TAM_ICONO.roundToPx() }

    // El formulario: qué se limita (claves de objetivos), el límite que se está cambiando y los topes.
    var seleccion by rememberSaveable(stateSaver = GUARDAR_SELECCION) { mutableStateOf(emptyList()) }
    var editando by rememberSaveable { mutableStateOf<String?>(null) }
    var textoSitio by rememberSaveable { mutableStateOf("") }
    var textoGrupo by rememberSaveable { mutableStateOf("") }
    var elegido by rememberSaveable { mutableStateOf(30) }
    var textoHoras by rememberSaveable { mutableStateOf("") }
    var textoMinutos by rememberSaveable { mutableStateOf("") }
    var textoAperturas by rememberSaveable { mutableStateOf("") }
    var distintoFinde by rememberSaveable { mutableStateOf(false) }
    var elegidoFinde by rememberSaveable { mutableStateOf(60) }
    var textoHorasFinde by rememberSaveable { mutableStateOf("") }
    var textoMinutosFinde by rememberSaveable { mutableStateOf("") }
    var textoAperturasFinde by rememberSaveable { mutableStateOf("") }
    var eligiendoApp by rememberSaveable { mutableStateOf(false) }
    var pendiente by remember { mutableStateOf<LimitePendiente?>(null) }
    var aQuitar by remember { mutableStateOf<Limite?>(null) }

    DisposableEffect(Unit) {
        catalogo.enUso()
        onDispose { catalogo.sinUso() }
    }
    // Para mostrar el nombre y el ícono de las apps (y elegir una).
    LaunchedEffect(reanudaciones, tamIcono) { catalogo.cargar(context, tamIcono) }

    // Se vuelve a leer cada segundo (con [ahora]): el uso de hoy avanza mientras usas algo.
    val hoy = remember(ahora, config) { AlmacenUso.hoy() }
    val lista = catalogo.lista
    fun nombreObjetivo(o: Objetivo): String =
        if (o.tipo == TipoObjetivo.APP) lista?.todas?.get(o.nombre)?.nombre ?: o.nombre else o.nombreVisible
    fun nombreLimite(l: Limite): String =
        if (l.compartido) l.grupo.orEmpty() else l.objetivos.firstOrNull()?.let(::nombreObjetivo).orEmpty()

    // Un sitio escrito y válido cuenta aunque no se haya agregado con «Agregar»: así basta con
    // escribirlo y tocar «Agregar límite», como con un límite simple. Puede llevar ruta.
    val sitioEscrito = normalizarSitio(textoSitio)?.let { Objetivo.sitio(it).clave }
    val sitioInvalido = textoSitio.isNotBlank() && sitioEscrito == null
    val claves = if (sitioEscrito != null && sitioEscrito !in seleccion) seleccion + sitioEscrito else seleccion
    val objetivos = claves.mapNotNull(Objetivo::desdeClave).distinct().sorted()
    val compartido = objetivos.size > 1

    val semana = leerTiempo(elegido, textoHoras, textoMinutos)
    val finde = leerTiempo(elegidoFinde, textoHorasFinde, textoMinutosFinde)
    val aperturas = aperturasElegidas(textoAperturas)
    val aperturasFinde = aperturasElegidas(textoAperturasFinde)
    val nombreGrupo = textoGrupo.trim()
    val nuevo = Limite(
        objetivos = objetivos,
        grupo = nombreGrupo.takeIf { compartido },
        minutos = semana.minutos,
        minutosFinde = if (distintoFinde) finde.minutos else null,
        aperturas = aperturas,
        aperturasFinde = if (distintoFinde) aperturasFinde else null,
    ).normalizado()

    // Qué límite reemplaza: el que se está cambiando si es un compartido que se renombra, o el
    // que tenga su misma clave. Un compartido nuevo no puede llevar el nombre de otro.
    val editado = editando?.let { config.limite(it) }
    val renombra = editado != null && editado.compartido && compartido && editado.clave != nuevo.clave
    val existente = if (objetivos.isEmpty()) null else config.limite(nuevo.clave)
    val nombreOcupado = compartido && nombreGrupo.isNotEmpty() && existente != null &&
        (renombra || editado?.clave != nuevo.clave)
    val anterior = when {
        nombreOcupado -> null
        renombra -> editado
        else -> existente
    }
    val sinTope = semana.minutos == null && aperturas == null
    val listo = objetivos.isNotEmpty() && !sitioInvalido && !semana.invalido && aperturas != -1 &&
        !(distintoFinde && (finde.invalido || aperturasFinde == -1)) && !sinTope &&
        (!compartido || nombreGrupo.isNotEmpty()) && !nombreOcupado && nuevo.valido

    fun limpiar() {
        seleccion = emptyList()
        editando = null
        textoSitio = ""
        textoGrupo = ""
        elegido = 30
        textoHoras = ""
        textoMinutos = ""
        textoAperturas = ""
        distintoFinde = false
        elegidoFinde = 60
        textoHorasFinde = ""
        textoMinutosFinde = ""
        textoAperturasFinde = ""
    }

    fun agregarObjetivo(clave: String) {
        if (clave !in seleccion) seleccion = seleccion + clave
    }

    fun aplicar(anteriorClave: String?, l: Limite) {
        if (guardarLimite(anteriorClave, l)) {
            avisar("Límite guardado: ${nombreLimite(l)} (${l.describir()}).")
            limpiar()
        } else {
            val previo = anteriorClave?.let { Almacen.config.limite(it) }
            avisar(
                if (previo != null) motivoNoAflojar(previo, nombreLimite(previo), "aflojar")
                else "No se pudo guardar el límite."
            )
        }
    }

    fun guardar() {
        if (!listo) return
        foco.clearFocus()
        val usoHoy = AlmacenUso.hoy()
        val previo = anterior?.let { Almacen.config.limite(it.clave) }
        // Con un compartido renombrado, su uso de hoy pasa al nombre nuevo.
        val comoQueda = if (previo != null && renombra) nuevo.copy(grupo = previo.grupo) else nuevo
        when {
            previo == nuevo -> avisar("Ese límite ya existe.")
            !sePuedeCambiar(previo, nuevo, Almacen.config.estado().activo, usoHoy) && previo != null ->
                avisar(motivoNoAflojar(previo, nombreLimite(previo), "aflojar"))
            // Se bloquearía en seguida (0 minutos hoy, o ya se usó lo que permite): se confirma.
            usoHoy.agotado(comoQueda) && !(previo != null && usoHoy.agotado(previo)) ->
                pendiente = LimitePendiente(previo?.clave, nuevo)
            else -> aplicar(previo?.clave, nuevo)
        }
    }

    /** Al tocar un límite de la lista: lo carga en el formulario para cambiarlo. */
    fun editar(l: Limite) {
        limpiar()
        editando = l.clave
        seleccion = l.objetivos.map { it.clave }
        textoGrupo = l.grupo.orEmpty()
        fun cargar(m: Int?, opciones: List<Int>, elegir: (Int) -> Unit, horas: (String) -> Unit, minutos: (String) -> Unit) {
            val valor = m ?: SIN_TOPE
            if (valor in opciones) {
                elegir(valor)
            } else {
                horas((valor / 60).takeIf { it > 0 }?.toString().orEmpty())
                minutos((valor % 60).toString())
            }
        }
        cargar(l.minutos, TIEMPOS_SEMANA, { elegido = it }, { textoHoras = it }, { textoMinutos = it })
        textoAperturas = l.aperturas?.toString().orEmpty()
        distintoFinde = l.distintoFinde
        if (l.distintoFinde) {
            val opciones = if (l.minutos == null) listOf(SIN_TOPE) + TIEMPOS_FINDE else TIEMPOS_FINDE
            cargar(l.minutosSabDom, opciones, { elegidoFinde = it }, { textoHorasFinde = it }, { textoMinutosFinde = it })
            textoAperturasFinde = l.aperturasFinde?.toString().orEmpty()
        }
        scope.launch { listaEstado.animateScrollToItem(0) }
    }

    LazyColumn(
        modifier = modifier,
        state = listaEstado,
        contentPadding = PaddingValues(MARGEN),
        verticalArrangement = Arrangement.spacedBy(MARGEN),
    ) {
        if (!servicios.accesibilidad) {
            item(key = "sin_accesibilidad") {
                AvisoBloqueo(
                    "Para contar el tiempo y bloquear al acabarse, activa el servicio de " +
                        "accesibilidad del Bloqueador (en la pestaña Inicio)."
                )
            }
        }
        item(key = "formulario") {
            Tarjeta(titulo = if (anterior != null || editado != null) "Cambiar límite" else "Nuevo límite diario") {
                Text("Qué limitar", style = MaterialTheme.typography.bodyMedium)
                if (seleccion.isNotEmpty()) {
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        seleccion.mapNotNull(Objetivo::desdeClave).forEach { o ->
                            val nombre = nombreObjetivo(o)
                            InputChip(
                                selected = false,
                                onClick = { seleccion = seleccion - o.clave },
                                label = { Text(nombre, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                                trailingIcon = {
                                    Icon(Icons.Filled.Close, contentDescription = "Quitar $nombre", Modifier.size(18.dp))
                                },
                            )
                        }
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(
                        value = textoSitio,
                        onValueChange = { textoSitio = it },
                        modifier = Modifier.weight(1f),
                        label = { Text("Sitio web") },
                        placeholder = { Text("instagram.com") },
                        singleLine = true,
                        isError = sitioInvalido,
                        supportingText = {
                            Text(
                                if (sitioInvalido) "No parece una dirección web. Ejemplo: instagram.com"
                                else "Con ruta (reddit.com/r/popular), solo esa parte, en el navegador."
                            )
                        },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Done),
                        keyboardActions = KeyboardActions(onDone = {
                            sitioEscrito?.let {
                                agregarObjetivo(it)
                                textoSitio = ""
                            }
                        }),
                    )
                    TextButton(
                        onClick = {
                            sitioEscrito?.let {
                                agregarObjetivo(it)
                                textoSitio = ""
                            }
                        },
                        enabled = sitioEscrito != null,
                    ) { Text("Agregar") }
                }
                OutlinedButton(onClick = { eligiendoApp = true }, modifier = Modifier.fillMaxWidth()) {
                    Text("Agregar una app")
                }
                Text("O una parte", style = MaterialTheme.typography.bodyMedium)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    PARTES.forEach { (clave, nombre) ->
                        val parte = Objetivo.parte(clave).clave
                        val elegida = parte in seleccion
                        FilterChip(
                            selected = elegida,
                            onClick = { seleccion = if (elegida) seleccion - parte else seleccion + parte },
                            label = { Text(nombre) },
                            colors = coloresChip(),
                        )
                    }
                }
                if (compartido) {
                    OutlinedTextField(
                        value = textoGrupo,
                        onValueChange = { textoGrupo = it.replace("\n", " ").take(MAX_LARGO_GRUPO) },
                        modifier = Modifier.fillMaxWidth(),
                        label = { Text("Nombre del grupo") },
                        placeholder = { Text("Redes") },
                        singleLine = true,
                        isError = nombreOcupado,
                        supportingText = {
                            Text(
                                if (nombreOcupado) "Ya tienes un límite compartido con ese nombre."
                                else "Comparten el mismo tiempo y las mismas aperturas."
                            )
                        },
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Next),
                    )
                } else if (editado?.compartido == true && objetivos.size == 1) {
                    TextoAyuda("Con un solo objetivo se guarda como un límite aparte: «${editado.grupo}» no cambia.")
                }

                Text(
                    if (distintoFinde) "De lunes a viernes" else "Máximo por día",
                    style = MaterialTheme.typography.bodyMedium,
                )
                SelectorTiempo(
                    opciones = TIEMPOS_SEMANA,
                    elegido = elegido,
                    alElegir = {
                        elegido = it
                        textoHoras = ""
                        textoMinutos = ""
                    },
                    horas = textoHoras,
                    alCambiarHoras = { textoHoras = it },
                    minutos = textoMinutos,
                    alCambiarMinutos = { textoMinutos = it },
                    invalido = semana.invalido,
                )
                CampoAperturas(
                    valor = textoAperturas,
                    alCambiar = { textoAperturas = it },
                    etiqueta = "Aperturas por día (opcional)",
                    ayuda = "Vacío: sin tope de aperturas.",
                    invalido = aperturas == -1,
                )
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .toggleable(
                            value = distintoFinde,
                            role = Role.Checkbox,
                            onValueChange = { activar ->
                                distintoFinde = activar
                                if (activar) {
                                    // Empieza igual que de lunes a viernes.
                                    elegidoFinde = semana.minutos ?: SIN_TOPE
                                    textoHorasFinde = ""
                                    textoMinutosFinde = ""
                                    textoAperturasFinde = ""
                                }
                            },
                        ),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Checkbox(checked = distintoFinde, onCheckedChange = null)
                    Text("Distinto el fin de semana", Modifier.padding(start = 12.dp), style = MaterialTheme.typography.bodyMedium)
                }
                if (distintoFinde) {
                    Text("Sábado y domingo", style = MaterialTheme.typography.bodyMedium)
                    SelectorTiempo(
                        // «Sin tope» el fin de semana es lo mismo que de lunes a viernes: solo si allí tampoco hay.
                        opciones = if (semana.minutos == null) TIEMPOS_SEMANA else TIEMPOS_FINDE,
                        elegido = elegidoFinde,
                        alElegir = {
                            elegidoFinde = it
                            textoHorasFinde = ""
                            textoMinutosFinde = ""
                        },
                        horas = textoHorasFinde,
                        alCambiarHoras = { textoHorasFinde = it },
                        minutos = textoMinutosFinde,
                        alCambiarMinutos = { textoMinutosFinde = it },
                        invalido = finde.invalido,
                    )
                    CampoAperturas(
                        valor = textoAperturasFinde,
                        alCambiar = { textoAperturasFinde = it },
                        etiqueta = "Aperturas sábado y domingo",
                        ayuda = "Vacío: igual que de lunes a viernes.",
                        invalido = aperturasFinde == -1,
                    )
                }
                if (semana.invalido || (distintoFinde && finde.invalido)) {
                    TextoError("Elige entre 0 minutos y 23 h 59 min (los minutos van de 0 a 59).")
                } else if (sinTope && objetivos.isNotEmpty()) {
                    TextoError("Elige un tiempo, un número de aperturas o los dos.")
                }
                if (semana.minutos == 0 || (distintoFinde && finde.minutos == 0)) {
                    TextoAyuda("0 minutos: bloqueado todo el día.")
                }
                Button(onClick = { guardar() }, enabled = listo, modifier = Modifier.fillMaxWidth()) {
                    Text(if (anterior != null) "Cambiar límite" else "Agregar límite")
                }
                if (editado != null) {
                    TextButton(onClick = { limpiar() }, modifier = Modifier.fillMaxWidth()) {
                        Text("Cancelar el cambio")
                    }
                }
                TextoAyuda(
                    "Cuenta el tiempo que la app está en pantalla, o que el sitio está a la vista en " +
                        "Chrome, Samsung Internet, Firefox, Edge, Brave, Opera u otro navegador conocido. " +
                        "Una parte (Shorts, Reels) se cuenta en su app y en el navegador; una dirección " +
                        "con ruta, solo en el navegador. Una apertura es cada vez que vuelves después de " +
                        "más de 1 minuto fuera. Al acabarse, se tapa hasta las 00:00 y, con el filtro de " +
                        "sitios activado, los sitios dejan de cargar."
                )
            }
        }
        item(key = "titulo_lista") {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Tus límites (${config.limites.size})", style = MaterialTheme.typography.titleSmall)
                TextoAyuda(
                    "Se reinician cada día a las 00:00. Agregar un límite o endurecerlo se puede " +
                        "siempre; aflojarlo (subirlo, quitarle algo o borrarlo) no, durante un bloqueo " +
                        "ni si hoy ya se acabó o te bloqueó algo."
                )
            }
        }
        if (bloqueado && config.limites.isNotEmpty()) {
            item(key = "aviso_bloqueo") { AvisoBloqueo("No puedes quitar ni aflojar límites durante un bloqueo.") }
        }
        if (config.limites.isEmpty()) {
            item(key = "vacio") {
                TextoAyuda(
                    "Todavía no hay límites. Por ejemplo: Instagram, 30 minutos por día; o «Redes» " +
                        "con Instagram y x.com, 10 aperturas por día."
                )
            }
        }
        items(config.limites, key = { it.clave }) { l ->
            FilaLimite(
                limite = l,
                nombre = nombreLimite(l),
                objetivos = if (l.compartido) l.objetivos.joinToString(", ", transform = ::nombreObjetivo) else null,
                app = l.objetivos.singleOrNull()?.takeIf { it.tipo == TipoObjetivo.APP }?.let { lista?.todas?.get(it.nombre) },
                hoy = hoy,
                sePuedeQuitar = sePuedeAflojar(l, bloqueado, hoy),
                alTocar = { editar(l) },
                alQuitar = { aQuitar = l },
            )
        }
        item(key = "cuenta") { TarjetaCuenta(config.cuenta, avisar) }
    }

    if (eligiendoApp) {
        DialogoElegirApp(
            lista = lista,
            alElegir = { app ->
                agregarObjetivo(Objetivo.app(app.paquete).clave)
                eligiendoApp = false
            },
            alCerrar = { eligiendoApp = false },
        )
    }

    pendiente?.let { p ->
        val l = p.limite
        val nombre = nombreLimite(l)
        val usoHoy = AlmacenUso.hoy()
        val texto = when {
            usoHoy.bloqueadoTodoElDia(l) ->
                "Con 0 minutos hoy, $nombre queda bloqueado hasta las 00:00. Mientras no te bloquee " +
                    "nada, todavía podrás quitar este límite."
            usoHoy.agotadoPorTiempo(l) ->
                "Hoy ya usaste $nombre ${usoHoy.usadosMs(l) / 60_000L} min: con este límite se bloquea " +
                    "de inmediato hasta mañana, y no podrás quitarlo ni aflojarlo hasta entonces."
            else ->
                "Hoy ya abriste $nombre ${plural(usoHoy.abiertas(l), "vez", "veces")}: con este límite " +
                    "se bloquea de inmediato hasta mañana, y no podrás quitarlo ni aflojarlo hasta entonces."
        }
        DialogoConfirmar(
            titulo = "¿Bloquear $nombre ahora?",
            texto = texto,
            textoConfirmar = if (p.anterior != null) "Cambiar" else "Agregar",
            onConfirmar = {
                pendiente = null
                aplicar(p.anterior, l)
            },
            onCancelar = { pendiente = null },
        )
    }

    aQuitar?.let { l ->
        val nombre = nombreLimite(l)
        DialogoConfirmar(
            titulo = "¿Quitar el límite de $nombre?",
            texto = "Dejará de bloquearse por uso. Su tiempo se sigue midiendo si está en tus listas.",
            textoConfirmar = "Quitar",
            onConfirmar = {
                aQuitar = null
                if (quitarLimite(l)) {
                    if (editando == l.clave) limpiar()
                } else {
                    avisar(motivoNoAflojar(l, nombre, "quitar"))
                }
            },
            onCancelar = { aQuitar = null },
        )
    }
}

/** Texto de error pequeño, en rojo. */
@Composable
private fun TextoError(texto: String) {
    Text(texto, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
}

/** Chips de tiempo y, para otro valor, casillas de horas y minutos (que mandan si tienen algo). */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
private fun SelectorTiempo(
    opciones: List<Int>,
    elegido: Int,
    alElegir: (Int) -> Unit,
    horas: String,
    alCambiarHoras: (String) -> Unit,
    minutos: String,
    alCambiarMinutos: (String) -> Unit,
    invalido: Boolean,
) {
    val foco = LocalFocusManager.current
    val escrito = horas.isNotBlank() || minutos.isNotBlank()
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        opciones.forEach { m ->
            FilterChip(
                selected = !escrito && elegido == m,
                onClick = { alElegir(m) },
                label = { Text(etiquetaTiempo(m)) },
                colors = coloresChip(),
            )
        }
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedTextField(
            value = horas,
            onValueChange = { nuevo -> alCambiarHoras(nuevo.filter { it.isDigit() }.take(2)) },
            modifier = Modifier.weight(1f),
            label = { Text("Horas") },
            singleLine = true,
            isError = invalido,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number, imeAction = ImeAction.Next),
        )
        OutlinedTextField(
            value = minutos,
            onValueChange = { nuevo -> alCambiarMinutos(nuevo.filter { it.isDigit() }.take(2)) },
            modifier = Modifier.weight(1f),
            label = { Text("Minutos") },
            singleLine = true,
            isError = invalido,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number, imeAction = ImeAction.Done),
            keyboardActions = KeyboardActions(onDone = { foco.clearFocus() }),
        )
    }
}

/** Casilla de aperturas por día: vacía o de 1 a 999. */
@Composable
private fun CampoAperturas(valor: String, alCambiar: (String) -> Unit, etiqueta: String, ayuda: String, invalido: Boolean) {
    val foco = LocalFocusManager.current
    OutlinedTextField(
        value = valor,
        onValueChange = { nuevo -> alCambiar(nuevo.filter { it.isDigit() }.take(3)) },
        modifier = Modifier.fillMaxWidth(),
        label = { Text(etiqueta) },
        singleLine = true,
        isError = invalido,
        supportingText = { Text(if (invalido) "Entre 1 y 999 aperturas." else ayuda) },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number, imeAction = ImeAction.Done),
        keyboardActions = KeyboardActions(onDone = { foco.clearFocus() }),
    )
}

/** Opciones de la cuenta regresiva flotante. Al cambiar algo, se muestra unos segundos para ver cómo queda. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TarjetaCuenta(ajustes: AjustesCuenta, avisar: (String) -> Unit) {
    fun ver() {
        if (!Servicios.verCuentaRegresiva()) {
            avisar(
                "Para ver la cuenta regresiva, activa el servicio de accesibilidad del Bloqueador " +
                    "(en la pestaña Inicio)."
            )
        }
    }

    fun cambiar(nuevos: AjustesCuenta) {
        Almacen.actualizar { it.copy(cuenta = nuevos) }
        if (nuevos.visible) ver()
    }

    Tarjeta(titulo = "Cuenta regresiva en pantalla") {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .toggleable(
                    value = ajustes.visible,
                    role = Role.Switch,
                    onValueChange = { cambiar(ajustes.copy(visible = it)) },
                ),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                "Mostrar cuánto le queda a lo que estás usando con límite",
                style = MaterialTheme.typography.bodyMedium,
                modifier = Modifier.weight(1f).padding(end = 12.dp),
            )
            Switch(checked = ajustes.visible, onCheckedChange = null)
        }
        Text("Tamaño", style = MaterialTheme.typography.bodyMedium)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            TamanoCuenta.entries.forEach { t ->
                FilterChip(
                    selected = ajustes.tamano == t,
                    onClick = { cambiar(ajustes.copy(tamano = t)) },
                    label = { Text(t.nombre) },
                    colors = coloresChip(),
                )
            }
        }
        Text("Posición", style = MaterialTheme.typography.bodyMedium)
        // Una cuadrícula de 2 × 2, como las esquinas de la pantalla.
        Column {
            listOf(
                listOf(PosicionCuenta.ARRIBA_IZQ, PosicionCuenta.ARRIBA_DER),
                listOf(PosicionCuenta.ABAJO_IZQ, PosicionCuenta.ABAJO_DER),
            ).forEach { fila ->
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    fila.forEach { p ->
                        FilterChip(
                            selected = ajustes.posicion == p,
                            onClick = { cambiar(ajustes.copy(posicion = p)) },
                            label = { Text(p.corto, maxLines = 1) },
                            modifier = Modifier
                                .weight(1f)
                                .semantics { contentDescription = p.nombre },
                            colors = coloresChip(),
                        )
                    }
                }
            }
        }
        OutlinedButton(onClick = { ver() }, modifier = Modifier.fillMaxWidth()) { Text("Ver cómo queda") }
        TextoAyuda(
            "Aparece encima de todo mientras usas algo con límite, y se pone roja en los últimos " +
                "5 minutos (o en la última apertura). No se puede tocar: los toques pasan a la app de abajo."
        )
    }
}

/** Cómo va hoy [limite]: lo que le queda, las aperturas, o si se acabó. */
private fun estadoHoy(limite: Limite, hoy: UsoHoy): String {
    if (hoy.bloqueadoTodoElDia(limite)) return "Hoy: bloqueado todo el día"
    if (hoy.agotadoPorTiempo(limite)) return "Se acabó el tiempo por hoy · vuelve a las 00:00"
    if (hoy.agotadoPorAperturas(limite)) return "Sin aperturas por hoy · vuelven a las 00:00"
    val partes = mutableListOf<String>()
    val tope = hoy.topeMs(limite)
    val quedan = hoy.restantesMs(limite)
    if (tope != null && quedan != null) {
        // Redondeado hacia arriba: "quedan 1 min" hasta el último segundo.
        val minutos = ((quedan + 59_999L) / 60_000L).toInt()
        partes += "quedan ${etiquetaMinutos(minutos)} de ${etiquetaMinutos((tope / 60_000L).toInt())}"
    }
    hoy.topeAperturas(limite)?.let { maximo ->
        partes += "${hoy.abiertas(limite)} de ${plural(maximo, "apertura", "aperturas")}" +
            if (hoy.enUltimaApertura(limite)) " (la última)" else ""
    }
    return "Hoy: " + partes.joinToString(" · ")
}

@Composable
private fun FilaLimite(
    limite: Limite,
    nombre: String,
    objetivos: String?,
    app: AppInstalada?,
    hoy: UsoHoy,
    sePuedeQuitar: Boolean,
    alTocar: () -> Unit,
    alQuitar: () -> Unit,
) {
    val bloqueando = hoy.agotado(limite)
    val tope = hoy.topeMs(limite)
    val color = if (bloqueando) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary
    OutlinedCard(onClick = alTocar, modifier = Modifier.fillMaxWidth()) {
        ListItem(
            colors = ListItemDefaults.colors(containerColor = Color.Transparent),
            headlineContent = { Text(nombre, maxLines = 1, overflow = TextOverflow.Ellipsis) },
            supportingContent = {
                Column {
                    if (objetivos != null) Text(objetivos, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(limite.describir())
                    Text(
                        estadoHoy(limite, hoy),
                        color = if (bloqueando) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    if (tope != null && tope > 0L) {
                        Spacer(Modifier.height(8.dp))
                        LinearProgressIndicator(
                            progress = { (hoy.usadosMs(limite).toFloat() / tope).coerceIn(0f, 1f) },
                            modifier = Modifier.fillMaxWidth(),
                            color = color,
                        )
                    }
                }
            },
            leadingContent = {
                if (app != null) {
                    IconoApp(app)
                } else {
                    Box(Modifier.size(TAM_ICONO), contentAlignment = Alignment.Center) {
                        Icon(
                            if (!limite.compartido && limite.objetivos.first().tipo == TipoObjetivo.SITIO) {
                                Icons.AutoMirrored.Filled.List
                            } else {
                                IconoLimite
                            },
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            },
            trailingContent = {
                IconButton(onClick = alQuitar, enabled = sePuedeQuitar) {
                    Icon(Icons.Filled.Delete, contentDescription = "Quitar el límite de $nombre")
                }
            },
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DialogoElegirApp(lista: ListaApps?, alElegir: (AppInstalada) -> Unit, alCerrar: () -> Unit) {
    var busqueda by rememberSaveable { mutableStateOf("") }
    val filtro = remember(busqueda) { claveBusqueda(busqueda.trim()) }
    val apps = remember(lista, filtro) {
        lista?.elegibles.orEmpty().filter { filtro.isEmpty() || filtro in it.clave }
    }
    AlertDialog(
        onDismissRequest = alCerrar,
        title = { Text("Elegir app") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = busqueda,
                    onValueChange = { busqueda = it },
                    modifier = Modifier.fillMaxWidth(),
                    placeholder = { Text("Buscar por nombre") },
                    leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
                    singleLine = true,
                )
                when {
                    lista == null -> Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        CircularProgressIndicator(modifier = Modifier.size(24.dp), strokeWidth = 3.dp)
                        Text("Cargando apps…")
                    }
                    apps.isEmpty() -> Text("Ninguna app coincide con «${busqueda.trim()}».")
                    else -> LazyColumn(Modifier.heightIn(max = 360.dp)) {
                        items(apps, key = { it.paquete }) { app ->
                            ListItem(
                                modifier = Modifier.clickable { alElegir(app) },
                                colors = ListItemDefaults.colors(containerColor = Color.Transparent),
                                headlineContent = { Text(app.nombre, maxLines = 1, overflow = TextOverflow.Ellipsis) },
                                leadingContent = { IconoApp(app) },
                            )
                        }
                    }
                }
            }
        },
        confirmButton = {},
        dismissButton = { TextButton(onClick = alCerrar) { Text("Cancelar") } },
    )
}
