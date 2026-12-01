package com.bloqueador.android.bloqueo

import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.graphics.drawable.ColorDrawable
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.net.Uri
import android.os.Bundle
import android.os.SystemClock
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import com.bloqueador.android.datos.Almacen
import com.bloqueador.android.datos.AlmacenUso
import com.bloqueador.android.dominio.Config
import com.bloqueador.android.dominio.Estado
import com.bloqueador.android.dominio.Limite
import com.bloqueador.android.dominio.Objetivo
import com.bloqueador.android.dominio.Paquetes
import com.bloqueador.android.dominio.TipoObjetivo
import com.bloqueador.android.dominio.UsoHoy
import com.bloqueador.android.dominio.cuando
import com.bloqueador.android.dominio.duracion
import com.bloqueador.android.dominio.etiquetaMinutos
import com.bloqueador.android.dominio.objetivosAPausar
import com.bloqueador.android.dominio.pausasQuedan
import com.bloqueador.android.dominio.servicioDePausa
import com.bloqueador.android.ui.ColoresEstado
import com.bloqueador.android.ui.PasosPausa
import com.bloqueador.android.ui.TemaBloqueador
import com.bloqueador.android.ui.textoBotonPausa
import kotlinx.coroutines.delay
import java.time.LocalDateTime

/**
 * Pantalla que tapa una app bloqueada, una dirección con ruta o una parte (YouTube Shorts...)
 * bloqueada, o algo cuyo límite de hoy se acabó (tiempo, aperturas, o 0 minutos hoy). La abre
 * [ServicioAccesibilidad] directamente encima de la app, sin pulsar inicio antes.
 *
 * Si lo tapado se puede pausar (lo bloquea un horario o un límite, no la sesión ni el enfoque del
 * Pomodoro, y quedan pausas hoy), ofrece la pausa consciente: 30 segundos de espera, la frase y
 * unos minutos sin bloquear solo eso. Al pausar se cierra y vuelves a lo que estabas usando.
 *
 * En el manifiesto es singleTask + noHistory y va en su propia tarea: si ya está abierta y
 * se bloquea otra app, llega por [onNewIntent] y solo se actualizan los datos.
 */
class PantallaBloqueoActivity : ComponentActivity() {

    // Estado de Compose: al cambiar (onNewIntent) la pantalla se redibuja sola.
    private var nombre by mutableStateOf("")
    private var paquete by mutableStateOf("")

    // Si tapa algo cuyo límite de hoy se acabó: la clave del límite. Con un sitio ([esSitio]),
    // [nombre] es el sitio (o la parte) y [paquete] el navegador. Con una parte de una app
    // ([esParte]), [nombre] es la parte ("YouTube Shorts") y [paquete] la app.
    private var claveLimite by mutableStateOf<String?>(null)
    private var esSitio by mutableStateOf(false)
    private var esParte by mutableStateOf(false)

    // La clave de lo tapado ("app:...", "sitio:...", "parte:..."): lo que se pausaría. Null si lo
    // tapa el modo estricto (Ajustes, las tiendas), que nunca se pausa.
    private var objetivo by mutableStateOf<String?>(null)

    // App por la que ya se pausó el audio mientras esta pantalla está abierta.
    private var audioPausadoPara: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Al recrearse (por ejemplo, al girar el teléfono) no se vuelve a pausar el audio.
        audioPausadoPara = savedInstanceState?.getString(CLAVE_AUDIO_PAUSADO)
        enableEdgeToEdge()
        ponerFondoVentana()
        leer(intent)

        // Atrás hace lo mismo que el botón.
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                salir(vigente())
            }
        })

        setContent {
            TemaBloqueador {
                PantallaBloqueo(
                    nombre = nombre,
                    paquete = paquete,
                    claveLimite = claveLimite,
                    esSitio = esSitio,
                    esParte = esParte,
                    objetivo = objetivo,
                    alPulsar = { activo -> salir(activo) },
                    alAbrirOtraPagina = { abrirOtraPagina() },
                    alPausar = { pausar(it) },
                )
            }
        }
    }

    override fun onResume() {
        super.onResume()
        Servicios.pantallaBloqueoEnFrente = true
        alMostrarse()
    }

    override fun onPause() {
        Servicios.pantallaBloqueoEnFrente = false
        super.onPause()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(CLAVE_AUDIO_PAUSADO, audioPausadoPara)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        leer(intent)
        // Si ya estaba en primer plano, Android puede entregar el aviso sin volver a pasar por onResume.
        if (lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) alMostrarse()
    }

    private fun leer(intent: Intent?) {
        paquete = intent?.getStringExtra(EXTRA_PAQUETE).orEmpty()
        nombre = intent?.getStringExtra(EXTRA_NOMBRE)?.trim()?.takeIf { it.isNotEmpty() } ?: paquete
        claveLimite = intent?.getStringExtra(EXTRA_LIMITE)?.takeIf { it.isNotEmpty() }
        esSitio = intent?.getBooleanExtra(EXTRA_ES_SITIO, false) ?: false
        esParte = intent?.getBooleanExtra(EXTRA_ES_PARTE, false) ?: false
        objetivo = intent?.getStringExtra(EXTRA_OBJETIVO)?.takeIf { it.isNotEmpty() }
    }

    /** True si lo que tapa sigue bloqueado (ver [sigueBloqueado]). */
    private fun vigente(): Boolean {
        val config = Almacen.config
        return sigueBloqueado(config, config.estado(), claveLimite, objetivo?.let(Objetivo::desdeClave), AlmacenUso.hoy())
    }

    /**
     * Pausa [clave] (si todavía se puede: se vuelve a comprobar) y cierra la pantalla, para
     * volver a lo que estabas usando.
     */
    private fun pausar(clave: String) {
        val o = Objetivo.desdeClave(clave) ?: return
        val config = Almacen.config
        val pausados = AlmacenUso.pausar(config, o)
        if (pausados == null) {
            avisar("Ya no se puede pausar $nombre.")
            return
        }
        // Si se pausó todo un servicio (la app y sus sitios), se nombra el servicio.
        avisar("${servicioDePausa(pausados) ?: nombre} queda desbloqueado ${config.pausa.minutos} min.")
        finish()
    }

    private fun avisar(texto: String) {
        try {
            Toast.makeText(this, texto, Toast.LENGTH_SHORT).show()
        } catch (e: Exception) {
            // Solo es un aviso.
        }
    }

    /**
     * Con un sitio (o una parte de un sitio) tapado: abre una pestaña nueva en el mismo navegador,
     * para que puedas seguir usándolo con otras páginas. La tapada queda atrás y se vuelve a tapar
     * si vuelves.
     */
    private fun abrirOtraPagina() {
        try {
            startActivity(
                Intent(Intent.ACTION_VIEW, Uri.parse(PAGINA_NUEVA))
                    .setPackage(paquete)
                    .addCategory(Intent.CATEGORY_BROWSABLE)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
            finish()
        } catch (e: Exception) {
            salir(true)
        }
    }

    /** Avisa al servicio de que la pantalla se ve y pausa lo que suene de la app bloqueada. */
    private fun alMostrarse() {
        Servicios.pantallaBloqueoVista = SystemClock.elapsedRealtime()
        if (Servicios.pantallaNoAparece(this)) Servicios.marcarPantallaNoAparece(this, false)
        // Una sola vez por app mientras la pantalla está abierta: si se pausa y se reanuda (por
        // ejemplo, al llegar un onNewIntent), no vuelve a cortar lo que pongas en una app permitida.
        // Solo con las apps, los sitios y las partes de tus listas o límites (no con Ajustes ni las
        // tiendas del modo estricto).
        val propio = objetivo != null || claveLimite != null || esSitio || esParte
        if (paquete != audioPausadoPara && propio) {
            audioPausadoPara = paquete
            pausarAudio()
        }
    }

    /**
     * Pausa la música o el video que esté sonando: al tomar el foco de audio, el reproductor
     * recibe AUDIOFOCUS_LOSS y se pausa. El foco se suelta enseguida. Android no dice qué app
     * suena, así que también pausa la de una app permitida.
     */
    private fun pausarAudio() {
        try {
            val audio = getSystemService(AudioManager::class.java) ?: return
            if (!audio.isMusicActive) return
            val pedido = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                        .build()
                )
                .setOnAudioFocusChangeListener { }
                .build()
            audio.requestAudioFocus(pedido)
            audio.abandonAudioFocusRequest(pedido)
        } catch (e: Exception) {
            // Solo es una ayuda: si falla, el audio sigue.
        }
    }

    /** Con bloqueo activo abre la pantalla de inicio; si ya terminó, solo cierra. */
    private fun salir(activo: Boolean) {
        if (activo) {
            try {
                startActivity(
                    Intent(Intent.ACTION_MAIN)
                        .addCategory(Intent.CATEGORY_HOME)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                )
            } catch (e: Exception) {
                // Sin launcher disponible: igual se cierra la pantalla.
            }
        }
        finish()
    }

    /** Fondo de la ventana del mismo color que la pantalla, para que no haya un destello blanco. */
    private fun ponerFondoVentana() {
        val oscuro = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) ==
            Configuration.UI_MODE_NIGHT_YES
        val color = if (oscuro) ColoresEstado.RojoFondoOscuro else ColoresEstado.RojoFondo
        try {
            window.setBackgroundDrawable(ColorDrawable(color.toArgb()))
        } catch (e: Exception) {
            // Solo es estético.
        }
    }

    companion object {
        const val EXTRA_NOMBRE = "com.bloqueador.android.extra.NOMBRE"
        const val EXTRA_PAQUETE = "com.bloqueador.android.extra.PAQUETE"
        private const val EXTRA_LIMITE = "com.bloqueador.android.extra.LIMITE"
        private const val EXTRA_ES_SITIO = "com.bloqueador.android.extra.ES_SITIO"
        private const val EXTRA_ES_PARTE = "com.bloqueador.android.extra.ES_PARTE"
        private const val EXTRA_OBJETIVO = "com.bloqueador.android.extra.OBJETIVO"
        private const val CLAVE_AUDIO_PAUSADO = "audio_pausado_para"

        /** Lo que abre «Abrir otra página» en el navegador de un sitio sin tiempo. */
        private const val PAGINA_NUEVA = "https://www.google.com/"

        /**
         * Intent para abrir esta pantalla desde un servicio. FLAG_ACTIVITY_NO_USER_ACTION evita
         * que la app tapada lo tome como "el usuario se va" y pase sola a PiP. Con [limite], tapa
         * algo cuyo límite de hoy se acabó; con [esSitio], [nombre] es un sitio (o una parte de un
         * sitio) abierto en el navegador [paquete]; con [esParte], [nombre] es una parte de la app
         * [paquete] ("YouTube Shorts"). [objetivo] es la clave de lo tapado, para ofrecer la pausa
         * consciente (null si lo tapa el modo estricto).
         */
        fun crearIntent(
            context: Context,
            nombre: String,
            paquete: String,
            limite: Limite? = null,
            esSitio: Boolean = false,
            esParte: Boolean = false,
            objetivo: String? = null,
        ): Intent =
            Intent(context, PantallaBloqueoActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_USER_ACTION)
                .putExtra(EXTRA_NOMBRE, nombre)
                .putExtra(EXTRA_PAQUETE, paquete)
                .putExtra(EXTRA_LIMITE, limite?.clave)
                .putExtra(EXTRA_ES_SITIO, esSitio)
                .putExtra(EXTRA_ES_PARTE, esParte)
                .putExtra(EXTRA_OBJETIVO, objetivo)
    }
}

/**
 * True si lo que tapa la pantalla sigue bloqueado: con [claveLimite], si ese límite sigue agotado
 * (y [objetivo] no está pausado); con [objetivo] (de las listas), si sigue en las listas de los
 * perfiles activos (sin lo pausado); sin ninguno (el modo estricto), si sigue el bloqueo.
 */
private fun sigueBloqueado(config: Config, estado: Estado, claveLimite: String?, objetivo: Objetivo?, hoy: UsoHoy): Boolean {
    if (claveLimite != null) {
        val l = config.limite(claveLimite) ?: return false
        return hoy.agotado(l) && (objetivo == null || objetivo.clave !in hoy.pausados)
    }
    if (objetivo != null) return estado.bloqueadas(hoy.pausados).contiene(objetivo)
    return estado.activo
}

/** Por qué se acabó lo de hoy de [limite], para la pantalla de bloqueo. */
private fun motivoLimite(limite: Limite, hoy: UsoHoy): String {
    val grupo = if (limite.compartido) " de «${limite.grupo}»" else ""
    val aperturas = hoy.topeAperturas(limite)
    return when {
        hoy.bloqueadoTodoElDia(limite) ->
            if (limite.compartido) "«${limite.grupo}» tiene 0 minutos hoy." else "Tu límite de hoy es de 0 minutos."
        !hoy.agotadoPorTiempo(limite) && aperturas != null ->
            if (aperturas == 1) "Ya usaste la única apertura por día$grupo."
            else "Ya usaste las $aperturas aperturas por día$grupo."
        else -> "Usaste los ${etiquetaMinutos(limite.minutosDe(hoy.fecha) ?: 0)} por día$grupo."
    }
}

@Composable
private fun PantallaBloqueo(
    nombre: String,
    paquete: String,
    claveLimite: String?,
    esSitio: Boolean,
    esParte: Boolean,
    objetivo: String?,
    alPulsar: (activo: Boolean) -> Unit,
    alAbrirOtraPagina: () -> Unit,
    alPausar: (clave: String) -> Unit,
) {
    var ahora by remember { mutableStateOf(LocalDateTime.now()) }
    LaunchedEffect(Unit) {
        while (true) {
            // Se despierta justo después de cada cambio de segundo para que la cuenta no salte.
            delay(1_000L - System.currentTimeMillis() % 1_000L + 10L)
            ahora = LocalDateTime.now()
        }
    }

    // Se lee en cada segundo: si la sesión se extiende, la pantalla lo muestra al instante.
    val config = Almacen.config
    val estado = config.estado(ahora)
    // Con un límite, lo bloqueado se libera a las 00:00 (con el uso del día nuevo), o antes si
    // quitas el límite (uno de 0 minutos que todavía no bloqueó nada).
    val porLimite = claveLimite != null
    val limite = claveLimite?.let { config.limite(it) }
    val hoy = AlmacenUso.hoy()
    val tapado = objetivo?.let(Objetivo::desdeClave)
    val activo = sigueBloqueado(config, estado, claveLimite, tapado, hoy)
    // La pausa consciente: solo si este objetivo se puede pausar ahora (no si lo bloquea la sesión
    // o el enfoque del Pomodoro, ni sin pausas hoy). Si se abre con otro objetivo, empieza de cero.
    // Si es de un servicio de "Agregar rápido", la pausa también desbloquea lo demás de ese
    // servicio (la app y sus sitios), y se nombra el servicio.
    val aPausar = if (activo && tapado != null) objetivosAPausar(tapado, config, estado, hoy) else emptyList()
    val pausable = aPausar.isNotEmpty()
    val nombrePausa = servicioDePausa(aPausar) ?: nombre
    var pausando by rememberSaveable(objetivo) { mutableStateOf(false) }
    if (pausando && !pausable) pausando = false
    // Sin hora de fin si los horarios cubren toda la semana (estado.permanente).
    val hasta = if (porLimite) {
        ahora.toLocalDate().plusDays(1).atStartOfDay().takeIf { activo }
    } else {
        estado.hasta?.takeIf { activo }
    }

    val oscuro = isSystemInDarkTheme()
    val fondo = when {
        activo && oscuro -> ColoresEstado.RojoFondoOscuro
        activo -> ColoresEstado.RojoFondo
        oscuro -> ColoresEstado.VerdeFondoOscuro
        else -> ColoresEstado.VerdeFondo
    }
    val acento = when {
        activo && oscuro -> ColoresEstado.RojoTextoOscuro
        activo -> ColoresEstado.RojoTexto
        oscuro -> ColoresEstado.VerdeTextoOscuro
        else -> ColoresEstado.VerdeTexto
    }
    val texto = MaterialTheme.colorScheme.onSurface

    // Lo que no está en tu lista se bloquea por el modo estricto.
    val titulo = when {
        porLimite && (limite == null || !activo) -> "Ya puedes volver a usar $nombre"
        limite != null && hoy.bloqueadoTodoElDia(limite) -> "Hoy no puedes usar $nombre"
        limite != null && !hoy.agotadoPorTiempo(limite) -> "Se acabaron las aperturas de hoy de $nombre"
        limite != null -> "Se acabó el tiempo de hoy de $nombre"
        !activo -> "El bloqueo terminó"
        // Una dirección con ruta o una parte de tus listas, durante el bloqueo.
        esSitio || esParte -> "$nombre está bloqueado"
        paquete.isEmpty() || tapado?.tipo == TipoObjetivo.APP -> "${nombre.ifEmpty { "Esta app" }} está bloqueada"
        paquete == Paquetes.DIALOGO_VPN -> "Los ajustes de VPN están bloqueados mientras dure el bloqueo (modo estricto)"
        paquete.endsWith("packageinstaller") ->
            "Instalar o desinstalar apps está bloqueado mientras dure el bloqueo (modo estricto)"
        paquete in Paquetes.TIENDAS -> "Las tiendas de apps están bloqueadas mientras dure el bloqueo (modo estricto)"
        else -> "Ajustes está bloqueado mientras dure el bloqueo (modo estricto)"
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(fondo)
            .safeDrawingPadding(),
    ) {
        Column(
            modifier = Modifier
                .align(Alignment.Center)
                .widthIn(max = 480.dp)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 24.dp, vertical = 32.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            if (pausando && tapado != null) {
                PasosPausa(
                    nombre = nombrePausa,
                    minutos = config.pausa.minutos,
                    acento = acento,
                    fondo = fondo,
                    alPausar = { alPausar(tapado.clave) },
                    alCancelar = { pausando = false },
                )
            } else {
                Icon(
                    imageVector = if (activo) Icons.Filled.Lock else Icons.Filled.CheckCircle,
                    contentDescription = null,
                    tint = acento,
                    modifier = Modifier.size(72.dp),
                )
                Spacer(Modifier.height(24.dp))
                Text(
                    text = titulo,
                    modifier = Modifier.semantics { heading() },
                    color = acento,
                    style = MaterialTheme.typography.headlineSmall,
                    fontWeight = FontWeight.SemiBold,
                    textAlign = TextAlign.Center,
                )
                if (limite != null && activo) {
                    Spacer(Modifier.height(16.dp))
                    Text(
                        text = motivoLimite(limite, hoy),
                        color = texto,
                        style = MaterialTheme.typography.bodyLarge,
                        textAlign = TextAlign.Center,
                    )
                }
                if (hasta != null) {
                    Spacer(Modifier.height(16.dp))
                    Text(
                        text = if (porLimite) "Vuelve a estar disponible ${cuando(hasta, ahora)}"
                        else "El bloqueo termina ${cuando(hasta, ahora)}",
                        color = texto,
                        style = MaterialTheme.typography.bodyLarge,
                        textAlign = TextAlign.Center,
                    )
                    Spacer(Modifier.height(8.dp))
                    Text(
                        text = "Faltan ${duracion(ahora, hasta)}",
                        color = texto,
                        style = MaterialTheme.typography.titleLarge,
                        fontWeight = FontWeight.Medium,
                        textAlign = TextAlign.Center,
                    )
                } else if (activo && estado.permanente) {
                    Spacer(Modifier.height(16.dp))
                    Text(
                        text = "Sin fin: tus horarios cubren toda la semana",
                        color = texto,
                        style = MaterialTheme.typography.bodyLarge,
                        textAlign = TextAlign.Center,
                    )
                }
                Spacer(Modifier.height(32.dp))
                if (activo && esSitio) {
                    // El navegador sigue disponible para otras páginas.
                    Button(
                        onClick = alAbrirOtraPagina,
                        colors = ButtonDefaults.buttonColors(containerColor = acento, contentColor = fondo),
                    ) {
                        Text("Abrir otra página")
                    }
                    Spacer(Modifier.height(8.dp))
                    TextButton(onClick = { alPulsar(true) }) {
                        Text("Volver al inicio", color = acento)
                    }
                } else {
                    Button(
                        onClick = { alPulsar(activo) },
                        colors = ButtonDefaults.buttonColors(containerColor = acento, contentColor = fondo),
                    ) {
                        Text(if (activo) "Volver al inicio" else "Cerrar")
                    }
                }
                if (pausable) {
                    Spacer(Modifier.height(8.dp))
                    TextButton(onClick = { pausando = true }) {
                        Text(textoBotonPausa(pausasQuedan(config.pausa, hoy), config.pausa.porDia), color = acento)
                    }
                }
            }
        }
    }
}
