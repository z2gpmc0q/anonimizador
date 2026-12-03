# Versiones

## v1.4.0 — 03/12/2026

Trabajar con documentos que ya están en el NAS, sin descargarlos al PC.

- **Elegir de la carpeta «Anonimizar»** (montada solo lectura): lista con buscador, los más recientes primero, también en subcarpetas. Rutas con `..` o enlaces que salgan de la carpeta se rechazan.
- **Guardar en el NAS**: copia el PDF tachado y el texto a «Anonimizados», sin sobrescribir (`_2`, `_3`…).
- El contenedor corre como `Admin-nas` (`1002:10`), igual que el resto de servicios con carpetas del NAS. Nuevo contenedor de un solo uso `permisos` que cambia el propietario de los datos existentes al desplegar.
- Pruebas de extremo a extremo con carpetas simuladas: listar, analizar desde la carpeta, intento de salir con «..», guardar y no sobrescribir.

**Al actualizar**: crea antes `Documentos/Anonimizar` y `Documentos/Anonimizados` y usa el compose nuevo entero (lleva el servicio `permisos`, las dos carpetas y `user: "1002:10"`). Mantén tu `ANON_PASSWORD` y tus ajustes.

## v1.3.2 — 03/12/2026

- **Direcciones completas**: la regla de direcciones incluye la población y el código postal de la misma línea («calle del Prado 13, Madrid 28014», «C/ Mayor 5, 2º B, 08001 Barcelona»). Sin código postal no se alarga, para no llevarse lo que siga.
- **Lo que seleccionas a mano manda**: en la vista del documento, si tu selección se solapa con algo detectado, se marca entera tu selección (antes ganaba lo detectado si empezaba antes y el resto quedaba sin marcar).

## v1.3.1 — 03/12/2026

- Los PDF con **firma digital** ya no fallan en el OCR («DigitalSignatureError»). Anonimizar un documento ya invalida su firma, así que el OCR sigue adelante (`--invalidate-digital-signatures`). El PDF tachado no conserva la firma.

## v1.3.0 — 03/12/2026

Completar las listas desde la revisión, sin ir a la pestaña Listas.

- En la vista «Como lista», cada dato tiene **Ocultar siempre** y **No ocultar nunca**. Se guarda al momento, con aviso y **Deshacer**. «No ocultar nunca» lo desmarca también en ese documento.
- Casilla **«Guardar también en Ocultar siempre lo que añadas a mano»** para los datos escritos o seleccionados en la revisión.
- Nuevas rutas `POST /api/listas/termino` y `/api/listas/termino/quitar`: no duplican (mayúsculas y espacios), rechazan valores con «;» y escriben la lista de forma atómica.

## v1.2.1 — 03/12/2026

- **Página de acceso propia** en lugar de la ventana del navegador, con la casilla **«Recordarme en este dispositivo»** (30 días, `SESSION_DAYS`). Sin marcarla, la sesión dura hasta cerrar el navegador (máximo 12 h).
- Botón **Salir**.
- Sesión con cookie firmada (HMAC-SHA256, `HttpOnly`, `SameSite=Strict`). La clave de firma depende de un secreto aleatorio guardado en el volumen y de `ANON_PASSWORD`: cambiar la contraseña invalida todas las sesiones.
- Freno a la fuerza bruta: 1 s de espera por intento fallido y bloqueo de 15 min tras 10 fallos.
- La autenticación básica sigue funcionando para scripts y pruebas.

## v1.2.0 — 03/12/2026

Muchos menos falsos positivos en documentos largos (pólizas, contratos, condiciones generales).

- **Títulos de apartado** ya no se toman por personas: «A. Definiciones», «E. Formas», «Duración El».
- **Funciones y roles** ya no son personas: «el Asegurado», «El Asegurador», «Tomador», «abogado», «cónyuge», «ascendientes o descendientes»… (lista `ROLES`, es/ca/en).
- **Palabras comunes con mayúscula** (inicio de línea o de lista) ya no son lugares: «Restaurante», «Tapicería», «SITUACIÓN DE LA VIVIENDA». Criterio: un nombre o lugar detectado por los modelos se descarta si todas sus palabras aparecen **en minúscula en otra parte del documento** o son funciones; los nombres propios nunca se escriben en minúscula.
- No se descarta nunca lo que viene de tus listas, lo que sigue a una etiqueta («Titular: …») o lleva tratamiento («Sr. …»), ni los nombres que también son palabras comunes («Pilar», «Dolores», «Guerra», «Prado»…, lista `NOMBRES_AMBIGUOS`).
- Se quitan palabras funcionales al final («Ana Ruiz y» → «Ana Ruiz»).

## v1.1.1 — 02/12/2026

Compilación reproducible. **Sin cambios de funcionamiento**: instala exactamente las mismas versiones que la v1.1.0.

- `constraints.txt` fija la versión exacta de los 93 paquetes de Python (directos y transitivos).
- El Dockerfile fija torch (`2.15.0+cpu`), los modelos de spaCy (`3.8.0`) y la revisión del modelo GLiNER; la app carga GLiNER con esa misma revisión.
- Imagen base con Debian explícito (`python:3.12-slim-trixie`) y comprobación `pip check` al construir.
- Compose: `cpus: 4.0` y `GLINER_HILOS: "4"` (antes 2). Con 2 hilos, una póliza de 72 páginas tardaba unos 5 minutos y Firefox cortaba la petición con «NetworkError» mientras el NAS seguía procesando.

## v1.1.0 — 30/11/2026

Mejor detección en facturas y contratos, y menos falsos positivos.

- **Ya no tacha palabras sueltas** como «es», «en», «ES» o «Total»: se descartan palabras funcionales (es/ca/en) y valores de menos de 3 letras, y se quitan preposiciones al inicio («En Barcelona» → «Barcelona»).
- **Nombres en MAYÚSCULAS:** los modelos analizan también una copia de esas líneas en formato normal.
- **Nombres tras una etiqueta:** Titular, Cliente, Arrendador/a, Arrendatario/a, Paciente, Tomador, Asegurado, Fdo., Nombre y apellidos…
- **Direcciones de factura:** abreviaturas CL, AV, PZ, PS, CR…, escalera/planta/puerta/bajo/ático, y la línea «código postal + población» (con contexto de dirección).
- GLiNER algo más sensible (umbral 0,45; ajustable con `GLINER_UMBRAL`).

## v1.0.1 — 27/11/2026

- La app muestra su número de versión en la cabecera (y en `/salud`), para comprobar qué versión hay instalada.
- Documentación al día: nombres de las listas («Ocultar siempre» / «No ocultar nunca»), versiones fijas en el compose, proceso de publicación y licencias.

## v1.0.0 — 27/11/2026

Primera versión numerada.

- **Detección:** spaCy (español grande, catalán e inglés) + GLiNER multilingüe + reglas españolas con verificación (DNI, NIE, NSS, IBAN, CUPS, referencia catastral) y reglas con contexto (tarjeta sanitaria, póliza, cliente, contrato).
- **Revisión sobre el documento:** pulsar un dato para dejarlo visible y seleccionar texto para ocultarlo; vista de lista sincronizada.
- **Resultado:** texto con marcadores para el LLM, PDF tachado (borrado real, sin metadatos) y verificación automática de restos.
- **Restaurar (opcional):** volver a poner los datos reales en la respuesta del LLM.
- **Privacidad:** todo local y sin Internet en ejecución; datos borrados a las 24 h o con «Terminar y borrar del NAS».
- **Interfaz:** rediseño con modo oscuro y adaptada al móvil.
- **Memoria:** modelos bajo demanda y liberados tras 15 min sin uso.
