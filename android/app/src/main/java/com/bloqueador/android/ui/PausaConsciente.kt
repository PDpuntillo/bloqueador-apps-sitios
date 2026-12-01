package com.bloqueador.android.ui

import android.os.SystemClock
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.bloqueador.android.dominio.ESPERA_PAUSA_S
import com.bloqueador.android.dominio.FRASE_PAUSA
import com.bloqueador.android.dominio.esLaFrase
import kotlinx.coroutines.delay

/** "Pausa consciente (te quedan 2 de 3 hoy)": el texto del botón que la abre. */
fun textoBotonPausa(quedan: Int, porDia: Int): String = "Pausa consciente (te quedan $quedan de $porDia hoy)"

/**
 * Los pasos de la pausa consciente de [nombre]: esperar [ESPERA_PAUSA_S] segundos con la cuenta a
 * la vista, escribir la frase ([FRASE_PAUSA], sin distinguir mayúsculas ni tildes) y tocar el
 * botón, que desbloquea solo eso durante [minutos]. La espera empieza al abrirla y sigue al girar
 * la pantalla; si se cierra antes ([alCancelar]), no cuenta ni se gasta. Usa los colores [acento]
 * y [fondo] de la pantalla que la muestra.
 */
@Composable
fun PasosPausa(
    nombre: String,
    minutos: Int,
    acento: Color,
    fondo: Color,
    alPausar: () -> Unit,
    alCancelar: () -> Unit,
) {
    val foco = LocalFocusManager.current
    // Cuándo se abrió (SystemClock.elapsedRealtime): se guarda al girar la pantalla.
    val abiertaEn = rememberSaveable { SystemClock.elapsedRealtime() }
    var quedanS by remember { mutableIntStateOf(ESPERA_PAUSA_S) }
    var frase by rememberSaveable { mutableStateOf("") }
    LaunchedEffect(abiertaEn) {
        while (true) {
            val pasados = ((SystemClock.elapsedRealtime() - abiertaEn) / 1000L).toInt()
            quedanS = maxOf(0, ESPERA_PAUSA_S - pasados)
            if (quedanS == 0) break
            delay(250L)
        }
    }
    val texto = MaterialTheme.colorScheme.onSurface
    val correcta = esLaFrase(frase)
    Column(
        modifier = Modifier.fillMaxWidth(),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text(
            "Pausa consciente",
            modifier = Modifier.semantics { heading() },
            color = acento,
            style = MaterialTheme.typography.headlineSmall,
            fontWeight = FontWeight.SemiBold,
            textAlign = TextAlign.Center,
        )
        Text(
            "Se desbloqueará solo $nombre durante $minutos min. Antes, tómate un momento: " +
                "¿de verdad quieres usarlo ahora?",
            color = texto,
            style = MaterialTheme.typography.bodyLarge,
            textAlign = TextAlign.Center,
        )
        if (quedanS > 0) {
            Text(
                "Espera $quedanS s",
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                color = acento,
                style = MaterialTheme.typography.displaySmall,
                fontWeight = FontWeight.Medium,
                textAlign = TextAlign.Center,
            )
        } else {
            Text(
                "Escribe: «$FRASE_PAUSA»",
                color = texto,
                style = MaterialTheme.typography.bodyLarge,
                textAlign = TextAlign.Center,
            )
            OutlinedTextField(
                value = frase,
                onValueChange = { frase = it.take(120) },
                modifier = Modifier.fillMaxWidth(),
                label = { Text("La frase") },
                singleLine = true,
                keyboardOptions = KeyboardOptions(
                    capitalization = KeyboardCapitalization.Sentences,
                    imeAction = ImeAction.Done,
                ),
                keyboardActions = KeyboardActions(onDone = { foco.clearFocus() }),
            )
            Button(
                onClick = {
                    foco.clearFocus()
                    alPausar()
                },
                enabled = correcta,
                colors = ButtonDefaults.buttonColors(containerColor = acento, contentColor = fondo),
            ) {
                Text("Desbloquear $minutos min")
            }
        }
        TextButton(onClick = alCancelar) {
            Text("Cancelar", color = acento)
        }
    }
}
