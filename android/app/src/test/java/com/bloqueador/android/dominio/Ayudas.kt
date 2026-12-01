package com.bloqueador.android.dominio

import java.time.Instant

// Ayudas para las pruebas.

/**
 * Una configuración con un solo perfil ("Principal") que tiene esas listas, como las de antes de
 * los perfiles.
 */
fun configCon(
    sitios: List<String> = emptyList(),
    apps: List<String> = emptyList(),
    partes: List<String> = emptyList(),
    horarios: List<Horario> = emptyList(),
    sesionFin: Instant? = null,
    modoEstricto: Boolean = false,
    limites: List<Limite> = emptyList(),
): Config = Config(
    perfiles = listOf(Perfil(PERFIL_PRINCIPAL, Listas.normalizadas(sitios, apps, partes))),
    horarios = horarios,
    sesionFin = sesionFin,
    modoEstricto = modoEstricto,
    limites = limites,
)
