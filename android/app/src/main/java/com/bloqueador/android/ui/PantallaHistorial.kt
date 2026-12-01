package com.bloqueador.android.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.bloqueador.android.datos.AlmacenUso
import com.bloqueador.android.dominio.Config
import com.bloqueador.android.dominio.DIAS
import com.bloqueador.android.dominio.DiaUso
import com.bloqueador.android.dominio.Historial
import com.bloqueador.android.dominio.Objetivo
import com.bloqueador.android.dominio.PREFIJO_GRUPO
import com.bloqueador.android.dominio.TipoObjetivo
import com.bloqueador.android.dominio.duracionCorta
import com.bloqueador.android.dominio.filasHistorial
import com.bloqueador.android.dominio.plural
import java.time.LocalDate
import java.time.LocalDateTime

/** Índice del día de la semana de [fecha]: 0 = lunes ... 6 = domingo. */
private fun indice(fecha: LocalDate): Int = fecha.dayOfWeek.value - 1

/**
 * La racha: días seguidos sin que se acabe ningún límite con tope, y la mejor hasta ahora. Con
 * [alVerHistorial], muestra el botón que abre el historial (en Inicio).
 */
@Composable
internal fun TarjetaRacha(config: Config, historial: Historial, hoy: LocalDate, alVerHistorial: (() -> Unit)? = null) {
    Tarjeta(titulo = "Racha") {
        if (config.limites.none { it.conTope }) {
            Text(
                "Para tener una racha, crea un límite diario con tope de tiempo o de aperturas " +
                    "(en la pestaña Límites).",
                style = MaterialTheme.typography.bodyMedium,
            )
        } else {
            val actual = historial.racha(hoy)
            // La guardada se actualiza al medir el uso: puede ir unos segundos por detrás.
            val mejor = maxOf(historial.mejorRacha, actual)
            Row(Modifier.fillMaxWidth()) {
                Dato(plural(actual, "día", "días"), "Racha actual", Modifier.weight(1f))
                Dato(plural(mejor, "día", "días"), "Mejor racha", Modifier.weight(1f))
            }
            TextoAyuda(
                if (historial.dia(hoy).rompeRacha) {
                    "Hoy se acabó un límite: la racha vuelve a empezar mañana."
                } else {
                    "Días seguidos sin que se acabe ningún límite. Los de 0 minutos no la cortan."
                }
            )
        }
        if (alVerHistorial != null) {
            OutlinedButton(onClick = alVerHistorial, modifier = Modifier.fillMaxWidth()) { Text("Ver historial") }
        }
    }
}

/** Un número grande con su explicación debajo. */
@Composable
private fun Dato(valor: String, etiqueta: String, modifier: Modifier = Modifier) {
    Column(modifier) {
        Text(valor, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold)
        Text(etiqueta, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/**
 * Historial de uso: la racha, el tiempo de cada uno de los últimos 7 días y, por app, sitio o
 * grupo, el tiempo de hoy, el promedio de 7 días y las aperturas de hoy.
 */
@Composable
fun PantallaHistorial(
    config: Config,
    ahora: LocalDateTime,
    catalogo: CatalogoApps,
    reanudaciones: Int,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val tamIcono = with(LocalDensity.current) { TAM_ICONO.roundToPx() }
    DisposableEffect(Unit) {
        catalogo.enUso()
        onDispose { catalogo.sinUso() }
    }
    // Para mostrar el nombre de las apps.
    LaunchedEffect(reanudaciones, tamIcono) { catalogo.cargar(context, tamIcono) }

    val hoy = ahora.toLocalDate()
    // Se vuelve a leer cada segundo (con [ahora]): el uso de hoy avanza mientras usas algo.
    val historial = remember(ahora) { AlmacenUso.historial() }
    val filas = remember(historial, config, hoy) { filasHistorial(config, historial, hoy) }
    val lista = catalogo.lista
    fun nombre(clave: String): String {
        if (clave.startsWith(PREFIJO_GRUPO)) return clave.removePrefix(PREFIJO_GRUPO)
        val o = Objetivo.desdeClave(clave) ?: return clave
        return if (o.tipo == TipoObjetivo.APP) lista?.todas?.get(o.nombre)?.nombre ?: o.nombre else o.nombreVisible
    }

    Column(
        modifier = modifier
            .verticalScroll(rememberScrollState())
            .padding(MARGEN),
        verticalArrangement = Arrangement.spacedBy(MARGEN),
    ) {
        TarjetaRacha(config, historial, hoy)
        Tarjeta(titulo = "Últimos 7 días") {
            GraficoSemana(historial.ultimos(hoy), hoy)
            TextoAyuda("Tiempo total de lo que se mide, por día.")
        }
        val semana = historial.ultimos(hoy)
        if (config.pausa.activa || semana.any { it.second.pausas > 0 }) {
            Tarjeta(titulo = "Pausas conscientes") {
                val usadas = historial.dia(hoy).pausas
                Text(
                    if (config.pausa.activa) "Hoy: $usadas de ${config.pausa.porDia}" else "Hoy: $usadas (desactivadas)",
                    style = MaterialTheme.typography.bodyLarge,
                )
                TextoAyuda(
                    "Por día: " + semana.joinToString(" · ") { (fecha, dia) ->
                        "${if (fecha == hoy) "Hoy" else DIAS[indice(fecha)]} ${dia.pausas}"
                    }
                )
            }
        }
        Tarjeta(titulo = "Por app, sitio o grupo") {
            if (filas.isEmpty()) {
                Text("Todavía no hay uso medido en los últimos 7 días.", style = MaterialTheme.typography.bodyMedium)
            }
            filas.forEachIndexed { i, f ->
                if (i > 0) HorizontalDivider()
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            nombre(f.clave) + if (f.clave.startsWith(PREFIJO_GRUPO)) " (compartido)" else "",
                            modifier = Modifier.weight(1f),
                            style = MaterialTheme.typography.bodyLarge,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Text(
                            "Hoy: ${duracionCorta(f.hoyMs)}",
                            modifier = Modifier.padding(start = 8.dp),
                            style = MaterialTheme.typography.titleSmall,
                        )
                    }
                    TextoAyuda(
                        "Promedio de 7 días: ${duracionCorta(f.promedioMs)} · Aperturas hoy: ${f.aperturasHoy}"
                    )
                }
            }
        }
        TextoAyuda(
            "Solo se mide lo que está en las listas de apps, sitios y partes de tus perfiles o en tus límites, y queda en " +
                "este teléfono durante 8 semanas. No se guardan las páginas que visitas."
        )
    }
}

/**
 * Gráfico de barras del tiempo total de cada día, del más viejo a hoy. Los días en que se acabó
 * algún límite (cortaron la racha) van en rojo.
 */
@Composable
private fun GraficoSemana(dias: List<Pair<LocalDate, DiaUso>>, hoy: LocalDate) {
    val colorBarra = MaterialTheme.colorScheme.primary
    val colorCorte = MaterialTheme.colorScheme.error
    val colorBase = MaterialTheme.colorScheme.outlineVariant
    // Al menos una hora de escala, para que unos pocos minutos no llenen el gráfico.
    val maximo = maxOf(60 * 60_000L, dias.maxOfOrNull { it.second.totalMs } ?: 0L)
    val descripcion = dias.joinToString("; ") { (fecha, dia) ->
        val nombreDia = if (fecha == hoy) "Hoy" else DIAS[indice(fecha)]
        "$nombreDia: ${duracionCorta(dia.totalMs)}" + if (dia.rompeRacha) ", se acabó un límite" else ""
    }
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Canvas(
            Modifier
                .fillMaxWidth()
                .height(140.dp)
                .semantics { contentDescription = "Tiempo por día. $descripcion" },
        ) {
            val ancho = size.width / dias.size.coerceAtLeast(1)
            val barra = ancho * 0.6f
            val radio = CornerRadius(4.dp.toPx())
            dias.forEachIndexed { i, (_, dia) ->
                val alto = size.height * (dia.totalMs.toFloat() / maximo).coerceIn(0f, 1f)
                if (alto > 0f) {
                    drawRoundRect(
                        color = if (dia.rompeRacha) colorCorte else colorBarra,
                        topLeft = Offset(i * ancho + (ancho - barra) / 2f, size.height - alto),
                        size = Size(barra, alto),
                        cornerRadius = radio,
                    )
                }
            }
            drawLine(colorBase, Offset(0f, size.height), Offset(size.width, size.height), strokeWidth = 1.dp.toPx())
        }
        Row(Modifier.fillMaxWidth()) {
            dias.forEach { (fecha, dia) ->
                Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(
                        if (fecha == hoy) "Hoy" else DIAS[indice(fecha)],
                        style = MaterialTheme.typography.labelMedium,
                        fontWeight = if (fecha == hoy) FontWeight.Bold else FontWeight.Normal,
                        maxLines = 1,
                        softWrap = false,
                        overflow = TextOverflow.Clip,
                    )
                    Text(
                        duracionCorta(dia.totalMs),
                        style = MaterialTheme.typography.labelSmall,
                        color = if (dia.rompeRacha) colorCorte else MaterialTheme.colorScheme.onSurfaceVariant,
                        textAlign = TextAlign.Center,
                        maxLines = 1,
                        softWrap = false,
                        overflow = TextOverflow.Clip,
                    )
                }
            }
        }
        if (dias.any { it.second.rompeRacha }) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    Modifier
                        .size(10.dp)
                        .background(colorCorte, RoundedCornerShape(2.dp)),
                )
                Spacer(Modifier.width(8.dp))
                TextoAyuda("Se acabó algún límite (cortó la racha)")
            }
        }
    }
}
