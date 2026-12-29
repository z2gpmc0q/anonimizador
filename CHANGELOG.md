# Versiones

## v1.11.0 — 29/12/2026

Documentos recientes, análisis en segundo plano y más seguridad en lo que se borra y lo que se copia.

**Nuevo**
- **Documentos recientes**: lista de lo que sigue en el NAS, para reabrirlo, volver a poner los nombres en la respuesta del LLM o borrarlo. Antes, al recargar o cerrar la página se perdía. La revisión se guarda sola mientras marcas.
- **Progreso real** al analizar (por página) y **Cancelar**. El análisis sigue en el NAS aunque cierres la página, y si hay dos documentos, se hacen por turno.
- **Aviso de imágenes**: dice en qué páginas de un PDF hay firmas, sellos o logotipos que no se analizan y pueden quedar a la vista.
- **Las listas pasan al volumen del registro** (`anonimizador_registro`), para que la copia de seguridad las incluya sin hacer nada a mano. Se copian solas al arrancar.

**Corregido**
- «Borrado del NAS» se mostraba aunque el borrado hubiera fallado. Ahora solo si se ha borrado de verdad.
- Los documentos caducados solo se borraban al abrir la web. Ahora, al arrancar y cada hora. También se borra lo que quede de un análisis interrumpido.
- Las listas perdían lo escrito sin guardar al cambiar de pestaña. Y si dos personas las cambian a la vez, se juntan los cambios.
- Si fallaba «Ocultar datos», el error salía fuera de la pantalla.
- Un dato ya ocultado seguía tapado aunque lo desmarcaras y repitieras.

**Seguridad y mantenimiento**
- Cabeceras de protección: la página solo puede hablar con el propio NAS, y nada se queda en la caché del navegador.
- Tras 10 intentos fallidos, el bloqueo es efectivo (antes la contraseña correcta seguía entrando).
- GitHub revisa cada lunes los avisos de seguridad de las librerías, y prueba la app en un móvil simulado antes de publicar cada versión.
- Actualizados GLiNER 0.2.31, Transformers 5.25.0, filelock 4.3.0 y setuptools 84.1.0.
- API: `POST /api/documentos` (en segundo plano), `GET /api/tareas/<id>`, `GET`/`DELETE /api/documentos/<id>`; `PUT /api/listas` admite `version`.

## v1.10.0 — 28/12/2026

**Copia DNI** admite ahora **pasaportes**.

- Al empezar se elige **DNI o NIE** o **Pasaporte**. Si la app lee el otro documento, avisa y permite cambiar sin perder los datos de la entrega.
- **Modos propios del pasaporte**: **Mínimo** (oficina expedidora), **Recomendado** (además, firma y número personal, que es el del DNI) y **Manual**. El número de pasaporte queda visible. La AEPD no tiene un criterio específico para pasaportes: se aplica el del DNI a los datos que lleva la página.
- El **número personal se tapa también en las líneas de códigos**, donde se repite. Si esas líneas no se leen bien, la app lo dice para que se tape a mano.
- **Atajos**: Foto, Firma, Número personal y Nº de pasaporte.
- Una sola foto y la proporción correcta de la página (antes se estiraba como una tarjeta). Si se encuadra el pasaporte abierto por las dos páginas, se puede recortar la de los datos con un toque.
- **Corregido:** con un pasaporte, se tapaban el número de pasaporte y la fecha de nacimiento al confundirlos con el número de soporte del DNI.
- `POST /api/marca/preparar` y `POST /api/marca` admiten `documento` (`dni` o `pasaporte`).

## v1.9.0 — 28/12/2026

**Copia DNI**: recortar y enderezar la foto, zoom y arreglos en la búsqueda y el giro.

- **Encuadrar.** Después de la foto, la app marca el contorno del documento; se ajusta arrastrando las esquinas (con lupa) y, al continuar, quita el fondo y lo deja recto. También se puede usar la foto sin recortar. Si la foto está de lado o del revés, la endereza sola.
- **La búsqueda ya no se queda colgada.** Va cara a cara, muestra el tiempo, se puede cancelar y tiene un tope de unos 20 segundos por cara. Empieza mientras rellenas los datos de la entrega, y las fotos grandes se reducen antes de subirlas.
- **Corregido: se podía generar la copia durante la búsqueda y salía sin tapar.** Ahora el botón espera. Tampoco deja generar con «Tapar datos» marcado si no hay nada tapado.
- **Corregido: girar.** Gira al momento, a izquierda o derecha, con los recuadros. Ya no borra los que has puesto, ni recupera los que has quitado, ni duplica los que has movido.
- **Corregido:** al cambiar de documento durante la búsqueda se mezclaban los dos.
- **Zoom** con dos dedos o con los botones, y **lupa** al ajustar los bordes. **Deshacer** y **Quitar**.
- «Añadir zona» pasa a ser **«Tapar otra parte»**: se dibuja el recuadro a pantalla completa. Atajos para tapar **Foto**, **Domicilio** y **Firma**.
- **Mínimo, Recomendado y Manual** llevan su explicación siempre visible.
- **Registro** en su propia vista, separada de «Nueva copia»: consultar, buscar, pedir el borrado y **Exportar**. Importar está en el menú «⋯».
- La búsqueda reconoce los datos que van **debajo de su rótulo** (como el nombre de los padres) y los rótulos en catalán.
- `POST /api/marca/preparar` admite `esquinas`, `detectar`, `auto_giro` y `pagina`; `POST /api/marca`, `esquinas`. Nueva dependencia: OpenCV (sin conexión, dentro de la imagen).

## v1.8.0 — 21/12/2026

Mejoras de uso en **Copia DNI** y registro a salvo en las copias de seguridad.

- **Cámara directa**: botones «📷 Foto del anverso» y «📷 Foto del reverso», que en el móvil abren la cámara trasera.
- **Girar cada cara 90°** en la vista previa. Al girar se vuelve a buscar lo que conviene tapar en esa cara.
- **OCR solo si hace falta**: el primer paso solo prepara la vista previa (más rápido); la búsqueda de zonas se hace al llegar a «Tapar datos» y no se hace si no vas a tapar.
- **Autocompletar** destinatario, finalidad y persona de contacto con lo ya usado en el registro.
- **Buscar y filtrar** el registro (texto libre; por estado o «toca pedir el borrado»).
- **Importar CSV** para restaurar el registro desde una exportación. No duplica ni pisa lo que ya está.
- **Registro en su propio volumen** (`anonimizador_registro`, montado en `/registro`), para poder incluirlo en las copias de seguridad sin meter los trabajos temporales. Al arrancar, si el registro estaba en el volumen de datos, se mueve solo. Si no se monta el volumen nuevo, sigue funcionando como antes.
- GitHub Actions actualizadas a versiones con Node 24.

## v1.7.0 — 21/12/2026

Pestaña **Copia DNI** en cuatro pasos: Documento → **Datos de la entrega** → Tapar y marcar → Descargar.

- **Formulario de la entrega** antes de generar la copia: destinatario, finalidad y fecha (obligatorios), y además **persona de contacto**, **medio de entrega** (correo, WhatsApp, en mano, web o app, otro) y **notas**. Ahí mismo se elige si se anota en el registro y el recordatorio de borrado.
- **Tapar datos** y **Añadir marca de agua** son ahora opcionales, cada una con su casilla. Hay que elegir al menos una. Sin marca de agua no se añade la franja; la entrega se anota igualmente, pero la referencia no va impresa en la copia.
- El registro muestra el contacto, el medio, las notas y si la copia lleva marca de agua. La solicitud de borrado va dirigida a la persona de contacto si la hay. El CSV incluye las columnas nuevas.
- `POST /api/marca` admite `tapar`, `con_marca`, `contacto`, `medio` y `notas`. Las entradas del registro de la v1.6 siguen funcionando.

## v1.6.0 — 20/12/2026

La pestaña **Marca de agua** pasa a ser **Copia DNI**: tapar datos, marca de agua y registro de entregas.

- **Tapar datos antes de entregar la copia.** Sube el anverso y, si es otra foto, el reverso (o un PDF con las dos caras). Con el OCR, la app propone qué tapar según el modo:
  - **Mínimo**: número de soporte y equipo de expedición (criterio de la AEPD). El soporte se tapa también donde se repite, en la zona de códigos del reverso.
  - **Recomendado** (por defecto): además, la firma y el nombre de los padres.
  - **Manual**: solo lo que añadas tú.
- **Vista previa editable**: cada recuadro se mueve arrastrándolo, cambia de tamaño con el círculo amarillo y se quita con la ×. «Añadir zona» tapa cualquier otra cosa (foto, domicilio…). La app avisa de lo que no ha encontrado para que lo añadas a mano.
- Lo tapado se **aplana** con la marca de agua: no se puede recuperar editando el archivo. Las dos caras salen en un solo JPG (una debajo de otra) o en un PDF de dos páginas.
- **Registro de copias entregadas**: cada copia se anota (sin la imagen) con destinatario, finalidad, fecha, datos tapados y una **referencia** de 6 caracteres que va impresa en la franja roja. Si una copia aparece donde no debe, la referencia dice de dónde salió.
  - **Recordatorio** para pedir el borrado (1, 3, 6 o 12 meses, o ninguno); la pestaña muestra cuántas copias ya tocan.
  - **Pedir borrado** copia una solicitud de supresión (art. 17 RGPD) lista para pegar en un correo y marca la copia como «Borrado solicitado»; después, «Borrado confirmado».
  - **Exportar (CSV)** para tener una copia del registro fuera del NAS.
- Nuevas rutas: `POST /api/marca/preparar`, `GET /api/registro`, `GET /api/registro.csv`, `PATCH` y `DELETE /api/registro/{ref}`. `POST /api/marca` admite `reverso`, `zonas`, `registrar` y `plazo`.
- Pruebas: una tarjeta de identidad ficticia (anverso y reverso); se comprueba que se proponen las zonas y, pasando la copia por el OCR, que lo tapado no se puede leer y el número de DNI sí.

## v1.5.0 — 20/12/2026

Nueva pestaña **Marca de agua** para las copias del DNI, NIE o pasaporte que entregas a terceros.

- Formulario con **destinatario**, **finalidad** y **fecha** (hoy, editable). Escribe «SOLO PARA: … · FINALIDAD: … · fecha» sobre el documento.
- Dos intensidades: **Fuerte**, mosaico diagonal bien visible, para enviar a personas (inmobiliaria, gestoría, correo, WhatsApp); **Suave**, mosaico muy tenue y espaciado, para webs que leen el documento automáticamente y podrían rechazar una copia muy marcada.
- En las dos, el texto completo va también en una **franja roja añadida debajo** del documento: no tapa nada.
- **Aplanada a imagen**: la marca no se puede quitar editando el PDF. Sale sin EXIF ni metadatos.
- Admite foto (JPG, PNG, TIFF; respeta la orientación del móvil) o PDF de hasta 10 páginas. Descarga en JPG o PDF.
- **No se guarda nada en el NAS**: se genera en memoria y se descarga al momento.
- Nueva ruta `POST /api/marca`. GitHub Actions guarda en cada ejecución unos ejemplos generados (artefacto «ejemplos-marca-de-agua») para revisarlos a ojo.

## v1.4.2 — 13/12/2026

- **Fotos sin EXIF**: el PDF tachado ya no conserva los metadatos de las fotos JPEG que lleva dentro (ubicación GPS, modelo del móvil, fecha, autor, XMP, IPTC y comentarios). Antes, una foto del móvil los arrastraba al PDF aunque se borraran los metadatos del propio PDF. Se quitan sin recomprimir la imagen: no pierde calidad. Vale también para las fotos incrustadas en PDF digitales.
- Los metadatos del PDF (autor, título, programa, fechas, XMP), los adjuntos y los enlaces ya se quitaban desde la primera versión.

## v1.4.1 — 04/12/2026

- **Retirada la función de carpetas del NAS** de la v1.4.0 (elegir de «Anonimizar» y guardar en «Anonimizados»): exigía un contenedor más y cambiar el usuario. Mismo funcionamiento que la v1.3.2; el compose vuelve a ser el de antes (`user: "10001:10001"`, sin carpetas).

## v1.4.0 — 03/12/2026 (retirada en v1.4.1)

Carpetas del NAS «Anonimizar» y «Anonimizados». No usar.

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
