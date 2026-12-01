package com.bloqueador.android.bloqueo

import android.accessibilityservice.AccessibilityService
import android.app.ActivityManager
import android.app.KeyguardManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.ComponentName
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ResolveInfo
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.telecom.TelecomManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import android.widget.Toast
import com.bloqueador.android.datos.Almacen
import com.bloqueador.android.datos.AlmacenUso
import com.bloqueador.android.dominio.AVISO_PAUSA_MS
import com.bloqueador.android.dominio.ArbolVistas
import com.bloqueador.android.dominio.Config
import com.bloqueador.android.dominio.Direccion
import com.bloqueador.android.dominio.Limite
import com.bloqueador.android.dominio.LineaCuenta
import com.bloqueador.android.dominio.Listas
import com.bloqueador.android.dominio.NodoVista
import com.bloqueador.android.dominio.Objetivo
import com.bloqueador.android.dominio.PAQUETES_CON_PARTES
import com.bloqueador.android.dominio.PARTES
import com.bloqueador.android.dominio.Paquetes
import com.bloqueador.android.dominio.PausaEnCurso
import com.bloqueador.android.dominio.Pomodoro
import com.bloqueador.android.dominio.Tapado
import com.bloqueador.android.dominio.TipoObjetivo
import com.bloqueador.android.dominio.limitesEnUso
import com.bloqueador.android.dominio.lineaPomodoro
import com.bloqueador.android.dominio.lineasCuenta
import com.bloqueador.android.dominio.lineasPausa
import com.bloqueador.android.dominio.nombre
import com.bloqueador.android.dominio.objetivosALaVista
import com.bloqueador.android.dominio.partesDeApp
import com.bloqueador.android.dominio.partesEnPantalla
import com.bloqueador.android.dominio.pausasEnCurso
import java.time.Instant

/**
 * Detecta qué app pasa a primer plano y, si está bloqueada, la tapa con [PantallaBloqueoActivity].
 * Durante un bloqueo también revisa las ventanas que se ven sin tener el foco: la otra mitad de
 * la pantalla dividida, las ventanas flotantes y las PiP. Si la pantalla de bloqueo ya se ve, no
 * la vuelve a abrir en cada revisión, así que una app bloqueada en la otra mitad de la pantalla
 * dividida o en una ventana flotante sigue a la vista.
 *
 * También mide el tiempo en pantalla y las aperturas de lo que está en tus listas o en algún
 * límite diario (para los límites y el historial) y, cuando un límite se acaba (o si hoy tiene 0
 * minutos), tapa lo suyo hasta las 00:00, haya o no un bloqueo. Mientras usas algo con límite,
 * muestra en una esquina cuánto le queda ([CuentaFlotante]).
 *
 * Las partes (YouTube Shorts, Instagram Reels, Facebook Reels) y las direcciones con ruta se
 * bloquean cuando se ven: en el navegador, como un sitio; dentro de su app, pulsando Atrás (y, si
 * no sale, con la pantalla de bloqueo).
 *
 * Lo que bloquean las listas es la unión de las de los perfiles activos (sesión, horarios en curso
 * y enfoque del Pomodoro), sin lo que tiene una pausa consciente en curso. Mientras corre el
 * Pomodoro, la cuenta flotante muestra su fase, y el servicio se revisa justo al cambiar de fase
 * y al terminar una pausa.
 *
 * Solo usa el nombre de paquete y la clase de cada ventana, con dos excepciones. Si en tus listas
 * o en tus límites hay algún sitio o alguna parte, lee la barra de direcciones del navegador que
 * está a la vista (solo esa vista) para saber qué página es. Si hay alguna parte, en la app de
 * YouTube, Instagram o Facebook busca las vistas que solo muestra esa parte (por su id; no lee su
 * contenido). Nada de eso se guarda: solo se anota el tiempo de lo de tus listas o límites que
 * coincide. Todo corre en el hilo principal (eventos y revisión periódica).
 */
class ServicioAccesibilidad : AccessibilityService() {

    private val handler = Handler(Looper.getMainLooper())
    private var conectado = false

    // Caché de launchers, teclado, apps de teléfono y paquetes de Ajustes (se refresca cada REFRESCO_MS).
    private var lanzadores: Set<String> = emptySet()
    private var teclado: String? = null
    private var marcadores: Set<String> = emptySet()
    private var estrictos: Set<String> = Paquetes.AJUSTES
    private var cacheLeidaEn = 0L

    // "paquete/clase" -> true si esa clase es una actividad del paquete.
    private val actividades = HashMap<String, Boolean>()

    // Última actividad que se vio de cada paquete de Ajustes (para el modo estricto).
    private val ultimaActividad = HashMap<String, String>()

    // Id de cada ventana PiP de una app bloqueada -> intentos de cerrarla.
    private val intentosPip = HashMap<Int, Int>()

    // Anti-ráfagas: último paquete bloqueado y cuándo (SystemClock.elapsedRealtime).
    private var ultimoPaquete: String? = null
    private var ultimoBloqueoEn = 0L

    // Cuándo se pidió abrir la pantalla de bloqueo por última vez (SystemClock.elapsedRealtime).
    private var pantallaAbiertaEn = 0L

    // Veces seguidas que la pantalla de bloqueo no apareció, y Servicios.pantallaBloqueoVista en
    // la última. Si la pantalla apareció en medio, la cuenta vuelve a empezar.
    private var fallosPantalla = 0
    private var vistaEnFallo = 0L

    // Cuándo pulsamos inicio por un fallo que sí contó (SystemClock.elapsedRealtime).
    private var inicioPulsadoEn = 0L

    // True mientras hay una revisión de ventanas programada (agrupa los eventos seguidos).
    private var ventanasPendientes = false

    // Última vez que se contó el tiempo de uso (SystemClock.elapsedRealtime), o 0.
    private var ultimoConteo = 0L

    // La parte que se está sacando de la pantalla con Atrás, y cuántas veces se pulsó ya.
    private var parteAtras: String? = null
    private var intentosAtras = 0

    // True mientras hay una vigilancia de partes programada (ver vigilanciaPartes).
    private var vigilandoPartes = false

    // Cuenta regresiva: su ventana, los límites con tiempo de lo que está a la vista, hasta cuándo
    // se muestra la vista previa (SystemClock.elapsedRealtime) y el nombre visible de cada app.
    private var cuenta: CuentaFlotante? = null
    private var enPantalla: List<Limite> = emptyList()
    private var vistaPreviaHasta = 0L
    private val nombresApps = HashMap<String, String>()
    private var quitarOyentes: List<() -> Unit> = emptyList()

    // Claves de lo pausado que está a la vista (su pausa va en la cuenta regresiva).
    private var pausasEnPantalla: Set<String> = emptySet()

    // Pausas ("clave@fin") cuyo aviso de "te queda 1 minuto" ya se mostró.
    private val pausasAvisadas = HashSet<String>()

    // La última fase del Pomodoro que se vio ("inicio|inicio de la fase"), para avisar al cambiar.
    private var faseVista: String? = null

    /** Baja la cuenta regresiva cada segundo mientras se ve. */
    private val ticCuenta = Runnable { actualizarCuenta(porTic = true) }

    /** Al cambiar de app (o de ajustes): muestra u oculta la cuenta sin esperar a la revisión. */
    private val refrescoCuenta = Runnable {
        try {
            val config = Almacen.config
            val hayQueMirar = config.limites.isNotEmpty() || AlmacenUso.pausados().isNotEmpty()
            val aLaVista = if (conectado && hayQueMirar) medidosALaVista(config, primerPlano(config), bloqueo(config)) else emptySet()
            enPantalla = limitesNoAgotados(config, aLaVista)
            pausasEnPantalla = pausadosALaVista(aLaVista)
            actualizarCuenta()
        } catch (e: Exception) {
            // La próxima revisión la deja bien.
        }
    }

    /** Al cambiar de fase el Pomodoro, o al terminar (o casi) una pausa: se revisa en ese momento. */
    private val revisionProgramada = Runnable {
        try {
            if (conectado) revisar()
        } catch (e: Exception) {
            // Lo hace la revisión periódica.
        }
    }

    /** Cuando la cuenta llega a cero: se cuenta y se bloquea sin esperar a la revisión periódica. */
    private val revisionInmediata = Runnable {
        try {
            if (conectado) revisar()
        } catch (e: Exception) {
            // Lo hace la revisión periódica.
        }
    }

    /** Revisión periódica mientras el servicio está conectado. */
    private val revision = object : Runnable {
        override fun run() {
            if (!conectado) return
            try {
                revisar()
            } catch (e: Exception) {
                // Nunca debe cortar la revisión periódica.
            }
            handler.postDelayed(this, INTERVALO_MS)
        }
    }

    /** Respaldo por si la pantalla de bloqueo no llega a verse. */
    private val comprobacionPantalla = Runnable { comprobarPantalla() }

    /** Revisión de ventanas después de TYPE_WINDOWS_CHANGED. */
    private val revisionVentanas = Runnable {
        ventanasPendientes = false
        try {
            val config = Almacen.config
            val b = bloqueo(config)
            val conApps = AlmacenUso.agotados(config).any { l -> l.objetivos.any { it.tipo == TipoObjetivo.APP } }
            if (conectado && (b.activo || conApps)) {
                revisarVentanas(config, b)
            }
        } catch (e: Exception) {
            // Se vuelve a intentar en la próxima revisión.
        }
    }

    /** Al abrir un navegador: si muestra algo bloqueado (ver [revisarNavegador]), lo tapa sin esperar a la revisión. */
    private val revisionSitio = Runnable {
        try {
            val config = Almacen.config
            val vista = if (conectado) primerPlano(config, conPartes = false) else null
            if (vista != null) revisarNavegador(vista, config, bloqueo(config))
        } catch (e: Exception) {
            // Lo ve la próxima revisión.
        }
    }

    /**
     * Mientras se ve una app con una parte bloqueada en este momento (YouTube con Shorts
     * bloqueado), mira cada [INTERVALO_PARTES_MS] si la parte está a la vista: dentro de la app,
     * pasar a la pestaña de Shorts no siempre manda un evento. Se detiene sola en otra app.
     */
    private val vigilanciaPartes = Runnable {
        vigilandoPartes = false
        try {
            if (conectado) vigilarPartes()
        } catch (e: Exception) {
            // La próxima revisión periódica la vuelve a programar.
        }
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        conectado = true
        Servicios.accesibilidadConectada = true
        // Si el filtro de sitios no corre (por ejemplo, porque se reinició el proceso), lo vuelve a
        // arrancar. Tras reiniciar el teléfono lo arranca ReceptorArranque, que llama a prepare();
        // aquí no se llama, para no desconectar otra VPN fuera de un bloqueo.
        try {
            if (!Servicios.vpnActiva && Servicios.permisoVpnConcedido(this)) {
                Servicios.iniciarVpn(this)
            }
        } catch (e: Exception) {
            // La revisión periódica lo reintenta durante un bloqueo con sitios.
        }
        handler.removeCallbacks(revision)
        handler.postDelayed(revision, INTERVALO_MS)

        cuenta = CuentaFlotante(this)
        quitarOyentes.forEach { it() }
        quitarOyentes = listOf(
            Servicios.escucharVistaPrevia {
                handler.post {
                    vistaPreviaHasta = SystemClock.elapsedRealtime() + VISTA_PREVIA_MS
                    actualizarCuenta()
                }
            },
            // Si cambian los límites, el Pomodoro o las opciones de la cuenta, se nota en seguida.
            Almacen.escuchar { nueva ->
                handler.post {
                    if (!nueva.cuenta.visible) vistaPreviaHasta = 0L
                    programarRefrescoCuenta()
                }
            },
            // Al empezar o terminar una pausa (o acabarse un límite), la cuenta lo muestra en seguida.
            AlmacenUso.escuchar { handler.post { programarRefrescoCuenta() } },
        )
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (event == null) return
        try {
            when (event.eventType) {
                AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED -> {
                    val paquete = event.packageName?.toString()
                    if (!paquete.isNullOrEmpty()) {
                        alCambiarVentana(paquete, event.className?.toString(), event.windowId)
                    }
                }
                AccessibilityEvent.TYPE_WINDOWS_CHANGED -> programarRevisionVentanas()
                else -> Unit   // accesibilidad.xml solo pide estos dos tipos
            }
        } catch (e: Exception) {
            // Un error puntual no debe detener el servicio.
        }
    }

    override fun onInterrupt() {
        // No hay nada que interrumpir: el servicio no da respuesta hablada ni táctil.
    }

    override fun onUnbind(intent: Intent?): Boolean {
        desconectar()
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        desconectar()
        super.onDestroy()
    }

    private fun desconectar() {
        conectado = false
        ventanasPendientes = false
        vigilandoPartes = false
        parteAtras = null
        intentosAtras = 0
        Servicios.accesibilidadConectada = false
        handler.removeCallbacksAndMessages(null)
        quitarOyentes.forEach { it() }
        quitarOyentes = emptyList()
        enPantalla = emptyList()
        pausasEnPantalla = emptySet()
        cuenta?.ocultar()
    }

    // ------------------------------------------------------------------ reglas

    /**
     * El bloqueo en este momento: [activo] si hay uno (sesión, horario o enfoque del Pomodoro), y
     * [listas], lo que bloquean las listas de sus perfiles sin lo pausado (vacías sin bloqueo).
     */
    private class Bloqueo(val activo: Boolean, val listas: Listas)

    private fun bloqueo(config: Config): Bloqueo {
        val estado = config.estado()
        return Bloqueo(estado.activo, AlmacenUso.bloqueadas(estado))
    }

    /**
     * La clave del objetivo que se tapa al bloquear la app [paquete] (lo que se podría pausar): la
     * app, si está en las listas o su límite se acabó; null si la tapa solo el modo estricto.
     */
    private fun objetivoApp(paquete: String, b: Bloqueo, agotada: Limite?): String? =
        if (paquete in b.listas.apps || agotada != null) Objetivo.app(paquete).clave else null

    /**
     * Una ventana de [paquete] pasó a primer plano. [clase] es su className: no siempre es una
     * actividad. [ventana] es el id de la ventana que envió el evento.
     */
    private fun alCambiarVentana(paquete: String, clase: String?, ventana: Int) {
        val config = Almacen.config
        val b = bloqueo(config)
        val actividad = clase?.takeIf { it.isNotEmpty() }
        if (paquete in b.listas.apps || AlmacenUso.appAgotada(paquete, config) != null) {
            // Las superposiciones y burbujas de una app bloqueada no son actividades: no se tocan,
            // para no sacarte de lo que estás usando. Si las usas, revisar() las ve como ventana activa.
            if (actividad != null && !esActividad(paquete, actividad)) return
        } else if (actividad != null && esEstricto(paquete) && esActividad(paquete, actividad)) {
            // Se guarda siempre, no solo durante un bloqueo, para que nunca quede un valor viejo.
            ultimaActividad[paquete] = actividad
        }
        val tapada = evaluar(paquete, config, b, ventana, porEvento = true)
        if (paquete in Paquetes.BARRAS_DE_DIRECCION && AlmacenUso.hayQueMirarNavegador(config, b.listas)) {
            handler.removeCallbacks(revisionSitio)
            handler.postDelayed(revisionSitio, ESPERA_SITIO_MS)
        }
        // En YouTube, Instagram o Facebook, con alguna parte medida: si está bloqueada, te saca de
        // ella. Si ya hay una vigilancia en marcha, se deja: así una ráfaga de eventos no la retrasa.
        if (!tapada && paquete in PAQUETES_CON_PARTES && config.partesMedidas.isNotEmpty() && !vigilandoPartes) {
            programarVigilancia(ESPERA_SITIO_MS)
        }
        val conCuenta = config.limites.isNotEmpty() || cuenta?.visible == true || AlmacenUso.pausados().isNotEmpty()
        if (conCuenta) programarRefrescoCuenta()
    }

    /**
     * Aplica la regla de bloqueo a [paquete], la app que está en primer plano, con el bloqueo [b].
     * [ventana] es el id de su ventana, si se conoce. [porEvento] es true si acaba de pasar a primer
     * plano, y false si la encontró la revisión periódica. Devuelve true si la tapó (o lo intentó).
     */
    private fun evaluar(
        paquete: String,
        config: Config,
        b: Bloqueo,
        ventana: Int = SIN_VENTANA,
        porEvento: Boolean = false,
    ): Boolean {
        if (paquete.isEmpty()) return false
        // Primero lo más barato; los launchers, el teclado y las ventanas solo se consultan si hace falta.
        val agotada = AlmacenUso.appAgotada(paquete, config)
        if (agotada == null && (!b.activo || !estaEnLista(paquete, config, b))) return false
        if (ignorado(paquete)) return false
        // Lo que solo bloquea el modo estricto se tapa si es una pantalla normal (una actividad o
        // un diálogo), no si es una superposición: la barra lateral de juegos de Xiaomi o el menú
        // de asistencia de Samsung viven en paquetes de Ajustes y no sirven para desactivar nada.
        // No se usa esActividad(): desde Android 11 da false para los paquetes que la app no ve,
        // como el diálogo de VPN, y dejarían de bloquearse.
        if (paquete !in b.listas.apps && agotada == null && esSuperposicion(ventana)) return false
        // Desde ahora, ese límite no se puede aflojar hasta mañana.
        agotada?.let { AlmacenUso.anotarChoque(it) }
        bloquear(paquete, porEvento, limiteAgotado(paquete, config, b), objetivo = objetivoApp(paquete, b, agotada))
        return true
    }

    /**
     * El límite de [paquete] si se bloquea solo porque se acabó (o porque hoy tiene 0 minutos).
     * Si además lo bloquea el bloqueo [b], null: la pantalla muestra el bloqueo.
     */
    private fun limiteAgotado(paquete: String, config: Config, b: Bloqueo): Limite? {
        val limite = AlmacenUso.appAgotada(paquete, config) ?: return null
        return if (b.activo && estaEnLista(paquete, config, b)) null else limite
    }

    /**
     * Si el navegador de [vista] muestra algo que hay que tapar ahora (un sitio, una dirección con
     * ruta o una parte de las listas del bloqueo [b], o un sitio o una parte de un límite que se
     * acabó), lo tapa con la pantalla de bloqueo, que ofrece abrir otra página y, si se puede, la
     * pausa consciente.
     */
    private fun revisarNavegador(vista: Vista, config: Config, b: Bloqueo) {
        val direccion = vista.direccion ?: return
        val tapado = AlmacenUso.tapado(config, b.listas, direccion, emptySet()) ?: return
        if (ignorado(vista.paquete)) return
        // Desde ahora, ese límite no se puede aflojar hasta mañana.
        tapado.limite?.let { AlmacenUso.anotarChoque(it) }
        // El nombre de lo de tu lista o tu límite ("instagram.com", "YouTube Shorts"), no el de la página.
        bloquear(
            vista.paquete,
            porEvento = false,
            limite = tapado.limite,
            sitio = tapado.objetivo.nombreVisible,
            objetivo = tapado.objetivo.clave,
        )
    }

    /**
     * Pantalla de bloqueo para [paquete]; con [limite], explica que se acabó lo de hoy. Con
     * [sitio], lo tapado es ese sitio (o esa parte), abierto en el navegador [paquete]. Con
     * [parte], lo tapado es esa parte de la app [paquete] (su nombre visible). [objetivo] es la
     * clave de lo tapado (para ofrecer la pausa consciente), o null si lo tapa el modo estricto.
     */
    private fun intentBloqueo(paquete: String, limite: Limite?, sitio: String?, parte: String?, objetivo: String?): Intent =
        PantallaBloqueoActivity.crearIntent(
            this,
            sitio ?: parte ?: nombreVisible(paquete),
            paquete,
            limite,
            esSitio = sitio != null,
            esParte = parte != null,
            objetivo = objetivo,
        )

    /** True si [paquete] se bloquea durante el bloqueo [b]: por las listas o por el modo estricto. */
    private fun estaEnLista(paquete: String, config: Config, b: Bloqueo): Boolean {
        if (paquete in b.listas.apps) return true
        if (!config.modoEstricto) return false
        // El diálogo de permiso de VPN se deja abrir un momento cuando la app lo pide.
        if (paquete == Paquetes.DIALOGO_VPN && System.currentTimeMillis() < Servicios.permitirDialogoVpnHasta) {
            return false
        }
        // Las tiendas, para que no puedas instalar otra app que se salte el bloqueo.
        if (paquete in Paquetes.TIENDAS) return true
        // Ajustes, salvo las pantallas que hacen falta y no sirven para desactivar el bloqueo.
        return esEstricto(paquete) && !Paquetes.actividadPermitida(ultimaActividad[paquete])
    }

    /** True si [paquete] abre pantallas de Ajustes en este teléfono (los del fabricante incluidos). */
    private fun esEstricto(paquete: String): Boolean {
        refrescarCache()
        return paquete in estrictos
    }

    /**
     * Paquetes que nunca se tocan: el propio Bloqueador, la barra del sistema, las apps protegidas
     * (teléfono, emergencias), los launchers, el teclado y las apps de llamadas.
     */
    private fun ignorado(paquete: String): Boolean {
        if (paquete == packageName || paquete == SYSTEMUI || paquete in Paquetes.PROTEGIDOS) return true
        refrescarCache()
        return paquete in lanzadores || paquete == teclado || paquete in marcadores
    }

    /**
     * Tapa [paquete] con la pantalla de bloqueo. [porEvento] es true si la app acaba de pasar a
     * primer plano, y false si la encontró una revisión. [limite], [sitio], [parte] y [objetivo]:
     * ver [intentBloqueo].
     */
    private fun bloquear(
        paquete: String,
        porEvento: Boolean = false,
        limite: Limite? = null,
        sitio: String? = null,
        parte: String? = null,
        objetivo: String? = null,
    ) {
        // Con una app fijada (Fijar app), Android no deja salir de ella ni abrir otra pantalla, y
        // reintentarlo cada pocos segundos solo repetiría el aviso del sistema.
        if (pantallaFijada()) return
        val ahora = SystemClock.elapsedRealtime()
        if (Servicios.pantallaBloqueoEnFrente) {
            // La pantalla de bloqueo ya se ve, pero la app también: está en la otra mitad de la
            // pantalla dividida, en una ventana flotante o en una burbuja. Volver a abrirla en
            // cada revisión no la tapa y la haría parpadear sin fin. Solo se vuelve a abrir
            // cuando la app pasa a primer plano: así se cierra su burbuja y se muestra su nombre.
            // No hace falta el respaldo de inicio, porque la pantalla ya está a la vista.
            if (porEvento && ahora - ultimoBloqueoEn >= ANTI_RAFAGA_MS) {
                ultimoPaquete = paquete
                ultimoBloqueoEn = ahora
                abrir(intentBloqueo(paquete, limite, sitio, parte, objetivo))
            }
            return
        }
        if (paquete == ultimoPaquete && ahora - ultimoBloqueoEn < ANTI_RAFAGA_MS) return
        ultimoPaquete = paquete
        ultimoBloqueoEn = ahora

        // Se abre directamente encima de la app, sin pulsar inicio antes: el botón de inicio hace
        // que las apps de video pasen a PiP y, hasta Android 11, retrasa unos 5 s la pantalla nueva.
        val abierta = abrir(intentBloqueo(paquete, limite, sitio, parte, objetivo))
        pantallaAbiertaEn = ahora
        handler.removeCallbacks(comprobacionPantalla)
        handler.postDelayed(comprobacionPantalla, if (abierta) ESPERA_PANTALLA_MS else 0L)
    }

    /** Abre la pantalla de bloqueo. Devuelve false si Android lo rechazó con un error. */
    private fun abrir(intent: Intent): Boolean = try {
        // Los servicios de accesibilidad pueden abrir actividades desde segundo plano.
        startActivity(intent)
        true
    } catch (e: Exception) {
        false
    }

    /**
     * Si la pantalla de bloqueo no llegó a verse (en Xiaomi, sin el permiso de ventanas emergentes
     * en segundo plano, Android la descarta sin avisar), vuelve a la pantalla de inicio. Si pasa
     * dos veces seguidas, lo guarda para que la interfaz lo explique.
     */
    private fun comprobarPantalla() {
        val vista = Servicios.pantallaBloqueoVista
        if (!conectado || vista >= pantallaAbiertaEn || Servicios.pantallaBloqueoEnFrente) return
        // Con la pantalla apagada o el teléfono bloqueado, aparece al desbloquearlo.
        if (!pantallaEnUso() || pantallaFijada()) return
        // Hasta Android 11, después de pulsar inicio Android puede retrasar unos 5 s las
        // pantallas que abren las apps en segundo plano (por ejemplo, si vuelves a la app desde
        // Recientes). Si este fallo cae en esa espera, provocada por nuestro respaldo anterior,
        // no cuenta. La espera se mide desde un fallo que sí contó, así que no se encadena: el
        // aviso se demora como mucho esos 5 s.
        val enEspera = Build.VERSION.SDK_INT <= Build.VERSION_CODES.R &&
            inicioPulsadoEn != 0L && pantallaAbiertaEn - inicioPulsadoEn < ESPERA_TRAS_INICIO_MS
        try {
            performGlobalAction(AccessibilityService.GLOBAL_ACTION_HOME)
        } catch (e: Exception) {
            // No hay nada más que hacer.
        }
        if (enEspera) return
        inicioPulsadoEn = SystemClock.elapsedRealtime()
        // Un solo fallo puede ser un arranque lento. Por eso solo se avisa con dos seguidos.
        fallosPantalla = if (vista == vistaEnFallo) fallosPantalla + 1 else 1
        vistaEnFallo = vista
        if (fallosPantalla >= FALLOS_PARA_AVISAR) Servicios.marcarPantallaNoAparece(this, true)
    }

    /** False si la pantalla está apagada o el teléfono está bloqueado. */
    private fun pantallaEnUso(): Boolean = try {
        val encendida = getSystemService(PowerManager::class.java)?.isInteractive ?: true
        val bloqueado = getSystemService(KeyguardManager::class.java)?.isKeyguardLocked ?: false
        encendida && !bloqueado
    } catch (e: Exception) {
        true
    }

    /** True si hay una app fijada en pantalla (Fijar app) o en modo quiosco. */
    private fun pantallaFijada(): Boolean = try {
        val modo = getSystemService(ActivityManager::class.java)?.lockTaskModeState
        modo != null && modo != ActivityManager.LOCK_TASK_MODE_NONE
    } catch (e: Exception) {
        false
    }

    // ------------------------------------------------------- revisión periódica

    /**
     * Cubre un horario (o un enfoque del Pomodoro) que empieza mientras ya estás dentro de una app
     * bloqueada, y lo que vuelve a bloquearse al terminar una pausa; revisa las ventanas sin foco y
     * vuelve a levantar la VPN si se cayó durante un bloqueo con sitios.
     */
    private fun revisar() {
        try {
            revisarPomodoroYPausas()
        } catch (e: Exception) {
            // Solo son avisos y limpieza: lo bloqueado se revisa igual.
        }
        val config = Almacen.config
        val b = bloqueo(config)
        if (config.medidos.isEmpty()) {
            ultimoConteo = 0L
            enPantalla = emptyList()
            pausasEnPantalla = emptySet()
            actualizarCuenta()
            if (!b.activo) {
                intentosPip.clear()
                return
            }
        }
        val vista = try {
            primerPlano(config)
        } catch (e: Exception) {
            null
        }
        val aLaVista = try {
            medidosALaVista(config, vista, b)
        } catch (e: Exception) {
            emptySet()
        }
        try {
            contarUso(config, aLaVista)
        } catch (e: Exception) {
            // Se pierde este rato: la próxima revisión sigue contando.
        }
        try {
            enPantalla = limitesNoAgotados(config, aLaVista)
            pausasEnPantalla = pausadosALaVista(aLaVista)
            actualizarCuenta()
        } catch (e: Exception) {
            // Solo es un aviso.
        }
        val agotados = AlmacenUso.agotados(config)
        if (!b.activo && agotados.isEmpty()) {
            intentosPip.clear()
            return
        }
        try {
            if (vista != null && !evaluar(vista.paquete, config, b, vista.ventana)) {
                revisarNavegador(vista, config, b)
                // Dentro de las apps con partes, de sacarte de la parte bloqueada se encarga la vigilancia.
                if (vista.paquete in PAQUETES_CON_PARTES && config.partesMedidas.isNotEmpty() && !vigilandoPartes) {
                    programarVigilancia(0L)
                }
            }
        } catch (e: Exception) {
            // Se vuelve a intentar en la próxima revisión.
        }
        try {
            revisarVentanas(config, b)
        } catch (e: Exception) {
            // Ídem.
        }
        try {
            // Solo los sitios enteros van al filtro: las direcciones con ruta las tapa este servicio.
            if (b.activo && b.listas.sitiosEnteros.isNotEmpty() && !Servicios.vpnActiva) {
                // Si otra VPN la desplazó para saltarse el bloqueo, la recupera.
                Servicios.recuperarVpnDuranteBloqueo(this)
            }
        } catch (e: Exception) {
            // Ídem.
        }
    }

    /**
     * En cada revisión: borra las pausas que terminaron (la VPN vuelve a bloquear su sitio), avisa
     * un minuto antes del final de cada pausa y al cambiar de fase el Pomodoro, pone en null el
     * Pomodoro que terminó, y programa una revisión justo en el próximo de esos momentos.
     */
    private fun revisarPomodoroYPausas() {
        AlmacenUso.revisarPausas()
        val pausas = AlmacenUso.pausasActivas()
        val ahora = System.currentTimeMillis()
        // La pausa de todo un servicio (la app y sus sitios) avisa una sola vez, con su nombre.
        val enCurso = pausasEnCurso(pausas)
        fun id(p: PausaEnCurso) = "${p.claves.joinToString(",")}@${p.finMs}"
        pausasAvisadas.retainAll(enCurso.map(::id).toSet())
        for (p in enCurso) {
            if (p.finMs - ahora <= AVISO_PAUSA_MS && pausasAvisadas.add(id(p))) {
                avisar("Te queda 1 minuto de pausa de ${p.servicio ?: nombreObjetivo(p.claves.first())}")
            }
        }
        anunciarFase(Almacen.config.pomodoro)
        Almacen.limpiarVencidos()

        // El próximo cambio: fin de la fase del Pomodoro, aviso o fin de una pausa.
        handler.removeCallbacks(revisionProgramada)
        val momentos = pausas.values.flatMap { listOf(it - AVISO_PAUSA_MS, it) }.toMutableList()
        Almacen.config.pomodoro.fase(Instant.ofEpochMilli(ahora))?.let { momentos += it.fin.toEpochMilli() }
        val proximo = momentos.filter { it > ahora }.minOrNull() ?: return
        // Un poco después, para caer ya en la fase nueva (o con la pausa ya terminada).
        handler.postDelayed(revisionProgramada, proximo - ahora + MARGEN_CAMBIO_MS)
    }

    /**
     * Al cambiar de fase el Pomodoro (no al empezarlo), lo avisa: "Descanso: 5 min", "Enfoque 2
     * de 4: 25 min" o "Terminó el Pomodoro".
     */
    private fun anunciarFase(p: Pomodoro) {
        val inicio = p.inicio
        val fase = p.fase(Instant.now())
        val id = if (inicio == null) null else "$inicio|${fase?.inicio}"
        val antes = faseVista
        faseVista = id
        if (id == null || antes == null || id == antes || antes.substringBefore('|') != id.substringBefore('|')) return
        avisar(
            when {
                fase == null -> "Terminó el Pomodoro"
                fase.enfoque -> "Enfoque ${fase.numero} de ${p.ciclos}: ${p.enfoque} min"
                else -> "${fase.nombre()}: ${if (fase.largo) p.descansoLargo else p.descanso} min"
            }
        )
    }

    /**
     * La app en primer plano, el id de su ventana, la página que muestra (si es un navegador) y
     * las partes medidas que se ven dentro de ella (si es YouTube, Instagram o Facebook).
     */
    private class Vista(val paquete: String, val ventana: Int, val direccion: Direccion?, val partes: Set<String>)

    /**
     * Paquete e id de la ventana activa: solo lee el nodo raíz, sin recorrer el árbol de vistas.
     * Si es un navegador conocido y se mide algún sitio o alguna parte, también lee su barra de
     * direcciones; si es una app con partes medidas (y [conPartes]), busca sus vistas por id.
     */
    private fun primerPlano(config: Config, conPartes: Boolean = true): Vista? {
        val raiz = rootInActiveWindow ?: return null
        return try {
            val paquete = raiz.packageName?.toString()
            if (paquete.isNullOrEmpty()) {
                null
            } else {
                val conSitios = config.medidos.any { it.tipo != TipoObjetivo.APP }
                Vista(
                    paquete,
                    raiz.windowId,
                    if (conSitios) leerDireccion(raiz, paquete) else null,
                    if (conPartes) leerPartes(raiz, paquete, config.partesMedidas) else emptySet(),
                )
            }
        } finally {
            reciclar(raiz)
        }
    }

    /**
     * La página que muestra la barra de direcciones de [paquete], o null. Según el navegador, el
     * texto trae o no "https://" y la ruta ("youtube.com/shorts/abc" o solo "youtube.com"):
     * [Direccion.leer] acepta las dos formas.
     */
    private fun leerDireccion(raiz: AccessibilityNodeInfo, paquete: String): Direccion? {
        val ids = Paquetes.BARRAS_DE_DIRECCION[paquete] ?: return null
        for (id in ids) {
            val nodos = try {
                raiz.findAccessibilityNodeInfosByViewId("$paquete:id/$id")
            } catch (e: Exception) {
                null
            } ?: continue
            try {
                for (nodo in nodos) {
                    val texto = nodo.text?.toString() ?: continue
                    Direccion.leer(texto)?.let { return it }
                }
            } finally {
                nodos.forEach { reciclar(it) }
            }
        }
        return null
    }

    /**
     * Las partes de [buscadas] que se ven dentro de la app [paquete]. Sin ninguna parte de esa app
     * entre las [buscadas] (o si es otra app), no pregunta nada al árbol.
     */
    private fun leerPartes(raiz: AccessibilityNodeInfo, paquete: String, buscadas: Collection<String>): Set<String> {
        val deLaApp = partesDeApp(paquete, buscadas)
        if (deLaApp.isEmpty()) return emptySet()
        return try {
            partesEnPantalla(paquete, deLaApp, ArbolNodos(raiz))
        } catch (e: Exception) {
            emptySet()
        }
    }

    /**
     * El árbol de la ventana activa para el detector de partes. Cada búsqueda la hace la app en
     * su propio árbol (findAccessibilityNodeInfosBy...): no se recorre nodo por nodo. De cada nodo
     * encontrado se copia lo poco que mira el detector, y se recicla.
     */
    private inner class ArbolNodos(private val raiz: AccessibilityNodeInfo) : ArbolVistas {
        override fun porId(id: String): List<NodoVista> = copiar { raiz.findAccessibilityNodeInfosByViewId(id) }

        override fun porTexto(texto: String): List<NodoVista> = copiar { raiz.findAccessibilityNodeInfosByText(texto) }

        private fun copiar(buscar: () -> List<AccessibilityNodeInfo>?): List<NodoVista> {
            val nodos = try {
                buscar()
            } catch (e: Exception) {
                null
            } ?: return emptyList()
            return try {
                nodos.map { NodoVista(it.isVisibleToUser, it.isSelected, it.contentDescription?.toString()) }
            } finally {
                nodos.forEach { reciclar(it) }
            }
        }
    }

    /**
     * Lo medido que está a la vista ([objetivosALaVista]), sin lo que tapan las listas del bloqueo
     * [b]. Vacío con la pantalla apagada o bloqueada, o si se ve el propio Bloqueador.
     */
    private fun medidosALaVista(config: Config, vista: Vista?, b: Bloqueo): Set<String> {
        if (vista == null || vista.paquete == packageName) return emptySet()
        val claves = objetivosALaVista(config, vista.paquete, vista.direccion, vista.partes, b.listas)
        return if (claves.isEmpty() || !pantallaEnUso()) emptySet() else claves
    }

    /** Las claves de [aLaVista] que tienen una pausa en curso. */
    private fun pausadosALaVista(aLaVista: Set<String>): Set<String> {
        if (aLaVista.isEmpty()) return emptySet()
        val pausados = AlmacenUso.pausados()
        return if (pausados.isEmpty()) emptySet() else aLaVista.filterTo(HashSet()) { it in pausados }
    }

    // ------------------------------------------------------- partes dentro de las apps

    private fun programarVigilancia(espera: Long) {
        if (!conectado) return
        handler.removeCallbacks(vigilanciaPartes)
        vigilandoPartes = true
        handler.postDelayed(vigilanciaPartes, espera)
    }

    /**
     * Si la app a la vista muestra una parte bloqueada en este momento, te saca de ella
     * ([sacarDeParte]). Mientras sigas en esa app, vuelve a mirar cada [INTERVALO_PARTES_MS]; en
     * otra app, o sin partes bloqueadas, deja de vigilar (la revisión periódica y el cambio de app
     * la vuelven a empezar).
     */
    private fun vigilarPartes() {
        val config = Almacen.config
        val b = bloqueo(config)
        val bloqueadas = AlmacenUso.partesBloqueadas(config, b.listas)
        if (bloqueadas.isEmpty()) return olvidarParte()
        val raiz = rootInActiveWindow ?: return olvidarParte()
        var paquete = ""
        val vistas: Set<String>? = try {
            paquete = raiz.packageName?.toString().orEmpty()
            val buscadas = partesDeApp(paquete, bloqueadas)
            // Si la app entera está bloqueada, la tapa evaluar(): no hace falta pulsar Atrás.
            if (buscadas.isEmpty() || appTapada(paquete, config, b)) {
                null
            } else {
                partesEnPantalla(paquete, buscadas, ArbolNodos(raiz))
            }
        } catch (e: Exception) {
            emptySet()
        } finally {
            reciclar(raiz)
        }
        if (vistas == null) return olvidarParte()
        val parte = vistas.firstOrNull()
        if (parte != null) {
            sacarDeParte(paquete, parte, config, b)
        } else {
            olvidarParte()
            programarVigilancia(INTERVALO_PARTES_MS)
        }
    }

    /** True si la app [paquete] entera se tapa ahora: está en las listas del bloqueo [b], o su límite se acabó. */
    private fun appTapada(paquete: String, config: Config, b: Bloqueo): Boolean =
        (b.activo && estaEnLista(paquete, config, b)) || AlmacenUso.appAgotada(paquete, config) != null

    /**
     * Te saca de la [parte] bloqueada de la app [paquete]: pulsa Atrás (con un aviso la primera
     * vez) y vuelve a mirar en [ESPERA_ATRAS_MS]. Si después de [MAX_ATRAS] veces sigue a la vista,
     * la tapa con la pantalla de bloqueo. Si la bloquea un límite, anota el choque.
     */
    private fun sacarDeParte(paquete: String, parte: String, config: Config, b: Bloqueo) {
        val tapado: Tapado = AlmacenUso.tapado(config, b.listas, null, setOf(parte)) ?: return olvidarParte()
        if (ignorado(paquete) || pantallaFijada()) return olvidarParte()
        // Desde ahora, ese límite no se puede aflojar hasta mañana.
        tapado.limite?.let { AlmacenUso.anotarChoque(it) }
        val nombre = PARTES[parte] ?: parte
        if (parteAtras != parte) {
            parteAtras = parte
            intentosAtras = 0
        }
        if (intentosAtras < MAX_ATRAS) {
            if (intentosAtras == 0) avisar("$nombre está bloqueado", corto = true)
            intentosAtras++
            try {
                performGlobalAction(AccessibilityService.GLOBAL_ACTION_BACK)
            } catch (e: Exception) {
                // Si Atrás no funciona, al final se tapa con la pantalla de bloqueo.
            }
            programarVigilancia(ESPERA_ATRAS_MS)
        } else {
            olvidarParte()
            bloquear(paquete, porEvento = false, limite = tapado.limite, parte = nombre, objetivo = tapado.objetivo.clave)
            programarVigilancia(INTERVALO_PARTES_MS)
        }
    }

    /** Ya no se está sacando a nadie de una parte: la próxima vez se vuelve a empezar por Atrás. */
    private fun olvidarParte() {
        parteAtras = null
        intentosAtras = 0
    }

    /**
     * Suma el rato desde la revisión anterior a lo medido que está a la vista y cuenta sus
     * aperturas. El rato no cuenta si es muy largo (el teléfono estuvo dormido). También anota
     * los límites que se acabaron, aunque no estén a la vista: el de aperturas se acaba un rato
     * después de dejar de usar lo suyo.
     */
    private fun contarUso(config: Config, aLaVista: Set<String>) {
        val ahora = SystemClock.elapsedRealtime()
        val paso = if (ultimoConteo == 0L) 0L else ahora - ultimoConteo
        ultimoConteo = ahora
        if (aLaVista.isEmpty() && config.limites.isEmpty()) return
        val cambio = AlmacenUso.registrar(config, aLaVista, if (paso in 1L..MAX_PASO_MS) paso else 0L)
        for (l in cambio.porAgotarse) avisar("Te quedan 5 minutos de ${nombreLimite(l)} por hoy")
        for (l in cambio.ultimaApertura) avisar("Última apertura de hoy de ${nombreLimite(l)}")
    }

    private fun avisar(texto: String, corto: Boolean = false) {
        try {
            Toast.makeText(this, texto, if (corto) Toast.LENGTH_SHORT else Toast.LENGTH_LONG).show()
        } catch (e: Exception) {
            // Solo es un aviso.
        }
    }

    // ------------------------------------------------------- cuenta regresiva

    /** Los límites de [aLaVista] (claves de objetivos) que no se acabaron. */
    private fun limitesNoAgotados(config: Config, aLaVista: Set<String>): List<Limite> {
        if (aLaVista.isEmpty()) return emptyList()
        val hoy = AlmacenUso.hoy()
        return limitesEnUso(config, aLaVista).filter { !hoy.agotado(it) }
    }

    private fun programarRefrescoCuenta() {
        if (!conectado) return
        handler.removeCallbacks(refrescoCuenta)
        handler.postDelayed(refrescoCuenta, ESPERA_CUENTA_MS)
    }

    /**
     * Muestra, actualiza u oculta la cuenta regresiva. Mientras se ve, se repite cada segundo
     * ([porTic] es true en esas repeticiones).
     */
    private fun actualizarCuenta(porTic: Boolean = false) {
        handler.removeCallbacks(ticCuenta)
        val c = cuenta ?: return
        if (!conectado) {
            c.ocultar()
            return
        }
        val config = Almacen.config
        val ahora = SystemClock.elapsedRealtime()
        val previa = ahora < vistaPreviaHasta
        val lineas = when {
            previa -> lineasVistaPrevia(config)
            config.cuenta.visible -> lineasActuales(config, ahora).takeIf { it.isNotEmpty() && pantallaEnUso() }.orEmpty()
            else -> emptyList()
        }
        if (lineas.isEmpty()) {
            c.ocultar()
            return
        }
        c.mostrar(lineas, config.cuenta)
        if (porTic && !previa && lineas.any { (it.ms ?: 1L) <= 0L }) {
            handler.removeCallbacks(revisionInmediata)
            handler.post(revisionInmediata)
        }
        handler.postDelayed(ticCuenta, TIC_CUENTA_MS)
    }

    /**
     * Lo que muestra la cuenta ahora ([ahora]: SystemClock.elapsedRealtime): la fase del Pomodoro
     * (si corre, en cualquier app), las pausas de lo que está a la vista y lo que le queda a sus
     * límites.
     */
    private fun lineasActuales(config: Config, ahora: Long): List<LineaCuenta> {
        val lineas = mutableListOf<LineaCuenta>()
        lineaPomodoro(config.pomodoro, Instant.now())?.let { lineas += it }
        if (pausasEnPantalla.isNotEmpty()) {
            // Una línea por pausa: la de todo un servicio, con su nombre, aunque se vea más de una clave.
            val pausas = pausasEnCurso(AlmacenUso.pausasActivas()).filter { p -> p.claves.any { it in pausasEnPantalla } }
            lineas += lineasPausa(pausas.map { p -> (p.servicio ?: nombreObjetivo(p.claves.first())) to p.finMs }, System.currentTimeMillis())
        }
        if (enPantalla.isNotEmpty()) {
            // Lo que pasó desde la última revisión todavía no se sumó al uso.
            val pendiente = if (ultimoConteo == 0L) 0L else minOf(ahora - ultimoConteo, MAX_PASO_MS)
            lineas += lineasCuenta(enPantalla, AlmacenUso.hoy(), pendiente, ::nombreLimite)
        }
        return lineas
    }

    /** El nombre de lo que tiene la clave [clave]: el de la app, el sitio o la parte. */
    private fun nombreObjetivo(clave: String): String {
        val o = Objetivo.desdeClave(clave) ?: return clave
        return if (o.tipo == TipoObjetivo.APP) nombresApps.getOrPut(o.nombre) { nombreVisible(o.nombre) } else o.nombreVisible
    }

    /** Para ver cómo queda: tu primer límite que no se acabó, o uno de ejemplo. */
    private fun lineasVistaPrevia(config: Config): List<LineaCuenta> {
        val hoy = AlmacenUso.hoy()
        val l = config.limites.firstOrNull { !hoy.agotado(it) }
            ?: return listOf(LineaCuenta("Instagram", EJEMPLO_CUENTA_MS))
        return lineasCuenta(listOf(l), hoy, 0L, ::nombreLimite)
    }

    /** El nombre del grupo en un límite compartido; el de su app o su sitio en uno simple. */
    private fun nombreLimite(l: Limite): String {
        if (l.compartido) return l.grupo.orEmpty()
        val o = l.objetivos.first()
        return if (o.tipo == TipoObjetivo.APP) nombresApps.getOrPut(o.nombre) { nombreVisible(o.nombre) } else o.nombreVisible
    }

    private fun programarRevisionVentanas() {
        if (!conectado || ventanasPendientes) return
        ventanasPendientes = true
        handler.postDelayed(revisionVentanas, ESPERA_VENTANAS_MS)
    }

    /**
     * Revisa las ventanas de apps que se ven aunque no tengan el foco: la otra mitad de la
     * pantalla dividida, una ventana flotante o una PiP. Las PiP de las apps de tu lista se
     * cierran; si hay otra ventana bloqueada, se abre la pantalla de bloqueo (salvo que ya se vea).
     */
    private fun revisarVentanas(config: Config, b: Bloqueo) {
        val vistas = HashSet<Int>()
        var bloqueada: String? = null
        var oculta: Int? = null
        for (ventana in ventanas()) {
            try {
                if (ventana.type != AccessibilityWindowInfo.TYPE_APPLICATION) continue
                vistas += ventana.id
                val paquete = revisarVentana(ventana, config, b)
                if (bloqueada == null) bloqueada = paquete
                if (oculta == null && ventana.isActive && ventanaOculta(ventana)) oculta = ventana.id
            } finally {
                reciclar(ventana)
            }
        }
        intentosPip.keys.retainAll(vistas)
        if (bloqueada != null) {
            val agotada = AlmacenUso.appAgotada(bloqueada, config)
            agotada?.let { AlmacenUso.anotarChoque(it) }
            bloquear(bloqueada, limite = limiteAgotado(bloqueada, config, b), objetivo = objetivoApp(bloqueada, b, agotada))
        } else if (oculta != null && b.activo) {
            revisarOculta(oculta, config, b)
        }
    }

    /** True si Android no deja ver el contenido de la ventana (ni de qué app es). */
    private fun ventanaOculta(ventana: AccessibilityWindowInfo): Boolean {
        val raiz = ventana.root ?: return true
        reciclar(raiz)
        return false
    }

    /**
     * Desde Android 14, algunas pantallas (por ejemplo, partes de Ajustes) se ocultan a los
     * servicios de accesibilidad: no mandan eventos y su ventana no dice de qué app es. Si la
     * ventana activa es una de esas, se pregunta a las estadísticas de uso qué app está en
     * primer plano. Hace falta que el usuario haya dado «Acceso a datos de uso».
     */
    private fun revisarOculta(ventana: Int, config: Config, b: Bloqueo) {
        val (paquete, clase) = appEnPrimerPlano() ?: return
        if (paquete == packageName) return
        if (clase != null && paquete !in b.listas.apps && esEstricto(paquete) && esActividad(paquete, clase)) {
            ultimaActividad[paquete] = clase
        }
        evaluar(paquete, config, b, ventana)
    }

    /**
     * Paquete y actividad de la última app que pasó a primer plano, según las estadísticas de
     * uso de los últimos minutos. Devuelve null sin «Acceso a datos de uso».
     */
    private fun appEnPrimerPlano(): Pair<String, String?>? {
        if (!Servicios.accesoUso(this)) return null
        return try {
            val uso = getSystemService(UsageStatsManager::class.java) ?: return null
            val ahora = System.currentTimeMillis()
            val eventos = uso.queryEvents(ahora - VENTANA_USO_MS, ahora) ?: return null
            @Suppress("DEPRECATION")
            val enFrente = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                UsageEvents.Event.ACTIVITY_RESUMED
            } else {
                UsageEvents.Event.MOVE_TO_FOREGROUND
            }
            val evento = UsageEvents.Event()
            var ultimo: Pair<String, String?>? = null
            while (eventos.hasNextEvent()) {
                eventos.getNextEvent(evento)
                if (evento.eventType == enFrente) ultimo = Pair(evento.packageName, evento.className)
            }
            ultimo
        } catch (e: Exception) {
            null
        }
    }

    /** Cierra la PiP de una app de tu lista. Si la ventana es de una app bloqueada, devuelve su paquete. */
    private fun revisarVentana(ventana: AccessibilityWindowInfo, config: Config, b: Bloqueo): String? {
        val raiz = ventana.root ?: return null
        return try {
            val paquete = raiz.packageName?.toString()
            if (paquete.isNullOrEmpty()) return null
            val agotada = AlmacenUso.appAgotada(paquete, config) != null
            if (ventana.isInPictureInPictureMode) {
                // Solo las de tu lista: la PiP de una videollamada o de un mapa se respeta.
                if ((paquete in b.listas.apps || agotada) && !ignorado(paquete)) cerrarPip(ventana.id, raiz)
                return null
            }
            paquete.takeIf { ((b.activo && estaEnLista(it, config, b)) || agotada) && !ignorado(it) }
        } finally {
            reciclar(raiz)
        }
    }

    private fun cerrarPip(id: Int, raiz: AccessibilityNodeInfo) {
        val intentos = intentosPip[id] ?: 0
        if (intentos >= MAX_INTENTOS_PIP) return
        val cerrada = raiz.performAction(AccessibilityNodeInfo.ACTION_DISMISS)
        // Si Android no deja cerrarla, no se insiste en cada revisión.
        intentosPip[id] = if (cerrada) intentos + 1 else MAX_INTENTOS_PIP
    }

    /** Ventanas visibles en todas las pantallas (Android 11+) o en la principal. */
    private fun ventanas(): List<AccessibilityWindowInfo> =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val porPantalla = windowsOnAllDisplays
            (0 until porPantalla.size()).flatMap { porPantalla.valueAt(it) }
        } else {
            windows
        }

    /**
     * True si la ventana [id] no es de una app sino una superposición o una ventana del sistema.
     * Si todavía no aparece en la lista de ventanas, o no se puede leer, devuelve false.
     */
    private fun esSuperposicion(id: Int): Boolean {
        if (id < 0) return false
        var tipo: Int? = null
        try {
            for (ventana in ventanas()) {
                try {
                    if (tipo == null && ventana.id == id) tipo = ventana.type
                } finally {
                    reciclar(ventana)
                }
            }
        } catch (e: Exception) {
            return false
        }
        return tipo != null && tipo != AccessibilityWindowInfo.TYPE_APPLICATION
    }

    @Suppress("DEPRECATION")
    private fun reciclar(nodo: AccessibilityNodeInfo) {
        // Desde Android 13 los nodos ya no se reutilizan y recycle() no hace nada.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            try {
                nodo.recycle()
            } catch (e: IllegalStateException) {
                // Ya estaba reciclado.
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun reciclar(ventana: AccessibilityWindowInfo) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            try {
                ventana.recycle()
            } catch (e: IllegalStateException) {
                // Ya estaba reciclada.
            }
        }
    }

    // ------------------------------------------------------------------- caché

    private fun refrescarCache() {
        val ahora = SystemClock.elapsedRealtime()
        if (cacheLeidaEn != 0L && ahora - cacheLeidaEn < REFRESCO_MS) return
        cacheLeidaEn = ahora
        teclado = leerTeclado()
        marcadores = leerMarcadores()
        val inicio = leerLanzadores()
        if (inicio != null) {
            lanzadores = inicio
            // Solo con launchers conocidos, para no bloquear nunca la pantalla de inicio.
            leerEstrictos()?.let { estrictos = it }
        }
        // Por si una app se actualizó y cambió sus actividades o su nombre.
        actividades.clear()
        nombresApps.clear()
    }

    /** Apps que responden a la pantalla de inicio (launchers). Devuelve null si falla. */
    private fun leerLanzadores(): Set<String>? = try {
        val inicio = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
        consultarActividades(inicio)
            .mapNotNull { it.activityInfo?.packageName }
            // Ajustes trae un "inicio de reserva" (FallbackHome) que también responde a
            // CATEGORY_HOME; si no se excluye, el modo estricto nunca lo bloquearía.
            .filterNot { it in Paquetes.AJUSTES }
            .toSet()
    } catch (e: Exception) {
        null
    }

    /**
     * [Paquetes.AJUSTES] más las apps del sistema que abren las pantallas de Ajustes en este
     * teléfono (cada fabricante usa las suyas), sin launchers, apps protegidas ni la barra del
     * sistema. Devuelve null si falla.
     */
    private fun leerEstrictos(): Set<String>? = try {
        val propio = Uri.fromParts("package", packageName, null)
        val pantallas = listOf(
            Intent(Settings.ACTION_SETTINGS),
            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, propio),
            Intent(Settings.ACTION_MANAGE_APPLICATIONS_SETTINGS),
            Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS),
            Intent(Settings.ACTION_VPN_SETTINGS),
            Intent(Intent.ACTION_DELETE, propio),
        )
        val fuera = lanzadores + marcadores + Paquetes.PROTEGIDOS + setOf(packageName, SYSTEMUI)
        val flags = PackageManager.MATCH_DEFAULT_ONLY or PackageManager.MATCH_SYSTEM_ONLY
        Paquetes.AJUSTES + pantallas
            .flatMap { consultarActividades(it, flags) }
            .mapNotNull { it.activityInfo?.packageName }
            .filterNot { it in fuera }
    } catch (e: Exception) {
        null
    }

    @Suppress("DEPRECATION")
    private fun consultarActividades(intent: Intent, flags: Int = 0): List<ResolveInfo> =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            packageManager.queryIntentActivities(intent, PackageManager.ResolveInfoFlags.of(flags.toLong()))
        } else {
            packageManager.queryIntentActivities(intent, flags)
        }

    /** Paquete del teclado actual ("com.ejemplo.teclado/.Servicio" -> "com.ejemplo.teclado"). */
    private fun leerTeclado(): String? = try {
        Settings.Secure.getString(contentResolver, Settings.Secure.DEFAULT_INPUT_METHOD)
            ?.let { id -> ComponentName.unflattenFromString(id)?.packageName ?: id.substringBefore('/') }
            ?.takeIf { it.isNotEmpty() }
    } catch (e: Exception) {
        teclado
    }

    /** Apps de llamadas (la predeterminada y la del sistema): nunca se bloquean. */
    private fun leerMarcadores(): Set<String> = try {
        val telecom = getSystemService(TelecomManager::class.java)
        setOfNotNull(
            telecom?.defaultDialerPackage,
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) telecom?.systemDialerPackage else null,
        )
    } catch (e: Exception) {
        marcadores
    }

    /**
     * True si [clase] es una actividad de [paquete], y no una superposición, una burbuja o un
     * diálogo. Si no se puede saber, se trata como actividad.
     */
    private fun esActividad(paquete: String, clase: String): Boolean {
        val clave = "$paquete/$clase"
        actividades[clave]?.let { return it }
        val es = try {
            leerActividad(ComponentName(paquete, clase))
            true
        } catch (e: PackageManager.NameNotFoundException) {
            false
        } catch (e: Exception) {
            return true
        }
        actividades[clave] = es
        return es
    }

    /** Lanza NameNotFoundException si [componente] no es una actividad instalada. */
    @Suppress("DEPRECATION")
    private fun leerActividad(componente: ComponentName) {
        val flags = PackageManager.MATCH_DISABLED_COMPONENTS
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            packageManager.getActivityInfo(componente, PackageManager.ComponentInfoFlags.of(flags.toLong()))
        } else {
            packageManager.getActivityInfo(componente, flags)
        }
    }

    /** Nombre visible de la app; si no se puede leer, el nombre de paquete. */
    @Suppress("DEPRECATION")
    private fun nombreVisible(paquete: String): String = try {
        val pm = packageManager
        val info = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            pm.getApplicationInfo(paquete, PackageManager.ApplicationInfoFlags.of(0L))
        } else {
            pm.getApplicationInfo(paquete, 0)
        }
        pm.getApplicationLabel(info).toString().trim().ifEmpty { paquete }
    } catch (e: Exception) {
        paquete
    }

    private companion object {
        const val SYSTEMUI = "com.android.systemui"
        const val INTERVALO_MS = 3_000L          // revisión periódica
        const val ANTI_RAFAGA_MS = 1_500L        // mínimo entre dos bloqueos del mismo paquete
        const val REFRESCO_MS = 60_000L          // caché de launchers, teclado y paquetes de Ajustes
        const val ESPERA_PANTALLA_MS = 1_000L    // si la pantalla de bloqueo no se vio, se pulsa inicio
        const val ESPERA_VENTANAS_MS = 300L      // agrupa los eventos de ventanas seguidos
        const val MAX_INTENTOS_PIP = 3           // intentos de cerrar una misma ventana PiP
        const val FALLOS_PARA_AVISAR = 2         // veces seguidas sin pantalla de bloqueo antes de avisar
        const val ESPERA_TRAS_INICIO_MS = 5_500L // hasta Android 11: retraso de las apps tras pulsar inicio
        const val SIN_VENTANA = -1               // id de ventana desconocido
        const val VENTANA_USO_MS = 10 * 60_000L  // estadísticas de uso que se miran (ventanas ocultas)
        const val MAX_PASO_MS = 10_000L          // un rato más largo entre revisiones no cuenta como uso
        const val ESPERA_SITIO_MS = 500L         // al abrir un navegador (o una app con partes), cuándo se mira qué muestra
        const val INTERVALO_PARTES_MS = 1_000L   // vigilancia de una app con una parte bloqueada
        const val ESPERA_ATRAS_MS = 500L         // tras pulsar Atrás en una parte, cuándo se vuelve a mirar
        const val MAX_ATRAS = 3                  // veces seguidas que se pulsa Atrás antes de la pantalla de bloqueo
        const val TIC_CUENTA_MS = 1_000L         // la cuenta regresiva baja cada segundo
        const val ESPERA_CUENTA_MS = 400L        // al cambiar de app, cuándo se revisa la cuenta regresiva
        const val VISTA_PREVIA_MS = 4_000L       // cuánto se ve la cuenta al cambiar su tamaño o su posición
        const val EJEMPLO_CUENTA_MS = (24 * 60 + 59) * 1000L   // la vista previa, si no hay límites
        const val MARGEN_CAMBIO_MS = 300L        // la revisión programada cae justo después del cambio de fase o de pausa
    }
}
