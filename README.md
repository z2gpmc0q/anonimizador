# Anonimizador local de documentos

Herramienta web que corre en el NAS (Docker) para quitar los datos personales de un documento **antes** de enviarlo a un LLM externo (ChatGPT, Claude, Gemini…) y, si lo necesitas, **volver a poner los datos reales** en la respuesta del LLM.

**Versión actual: v1.11.0.** Los cambios de cada versión están en [CHANGELOG.md](CHANGELOG.md) y en *Releases*. La versión instalada aparece en la cabecera de la app.

Todo el procesamiento es local: el documento no sale del NAS y el contenedor no hace ninguna conexión a Internet mientras funciona (los modelos van dentro de la imagen; GitHub la prueba en una red sin Internet antes de publicarla).

```
PDF / foto ──► OCR (si es escaneado) ──► detección ──► TÚ REVISAS ──► texto con [PERSONA_1], [DNI_1]…  ──► LLM externo
                                                   (sobre el documento)  └► PDF tachado en negro              │
                         respuesta con datos reales ◄── restaurar (opcional) ◄── respuesta del LLM ◄──────────┘
```

## Qué detecta

| Marcador | Qué es | Cómo |
|---|---|---|
| `PERSONA` | Nombres y apellidos | spaCy + GLiNER (también en MAYÚSCULAS) + nombres tras «Titular:», «Cliente:», «Fdo.»… + tu lista «Ocultar siempre» |
| `LUGAR` | Ciudades, países, lugares | Modelo de lenguaje |
| `ORGANIZACION` | Empresas, organismos | Modelo de lenguaje (**desmarcado por defecto**) |
| `DNI`, `NIE` | Documentos de identidad | Patrón + **letra de control verificada** |
| `NSS` | Nº de la Seguridad Social | Patrón + dígitos de control verificados |
| `IBAN`, `TARJETA` | Cuentas y tarjetas | Patrón + dígitos de control verificados |
| `TELEFONO`, `EMAIL`, `IP` | Contacto | Patrones (teléfonos ES, AD, FR, GB, US) |
| `DIRECCION`, `CP` | Domicilios | Patrones (ES, CA, EN) con abreviaturas de factura (CL, AV, PZ…), piso/puerta, y «código postal + población» junto a una dirección |
| `MATRICULA` | Matrículas españolas | Patrón |
| `CUPS` | Código de suministro de luz y gas (identifica la vivienda) | Patrón + letras de control verificadas (python-stdnum) |
| `CATASTRO` | Referencia catastral (IBI, escrituras) | Patrón + caracteres de control verificados (python-stdnum) |
| `SANITARIO` | Tarjeta sanitaria (CIP), nº de historia clínica | Patrón **solo si hay contexto** cerca («CIP», «NHC», «historia clínica»…) |
| `REFERENCIA` | Nº de póliza, cliente, contrato, expediente | Patrón **solo si hay contexto** cerca («póliza», «cliente», «contrato»…) |
| `FECHA` | Fechas | Patrón (**desmarcado por defecto**: márcalas tú si son fechas de nacimiento) |

Idiomas: **español** (modelo grande, máxima calidad), **catalán** e **inglés** (modelo mediano). El idioma se detecta automáticamente en cada página.

**Doble detector:** además de spaCy y las reglas, un segundo modelo especializado en datos personales, **GLiNER** (`urchade/gliner_multi_pii-v1`, Apache-2.0, multilingüe), repasa cada página. Encuentra nombres y direcciones que se le escapan al primero, sobre todo en mayúsculas o en tablas. Se desactiva con `GLINER: "0"`.

**Varios documentos al mismo chat (opcional):** en *Opciones → Marcadores* puedes elegir «Los mismos que …» un documento anterior, para que la misma persona tenga el mismo marcador en ambos. Por defecto cada documento va solo.

**Memoria:** cada modelo (idioma y GLiNER) se carga solo cuando aparece un documento en ese idioma y se libera tras 15 minutos sin uso (`IDLE_SECONDS`). En reposo el contenedor apenas ocupa RAM. El primer documento tras un rato sin usarlo tarda unos segundos más mientras carga el modelo. Las cifras reales de cada versión aparecen en el resumen de la ejecución en GitHub Actions.

## Componentes (todos de código abierto)

| Pieza | Para qué | Proyecto |
|---|---|---|
| Microsoft Presidio | Motor de detección | github.com/microsoft/presidio |
| spaCy + modelos es/ca/en | Reconocer nombres, lugares, organizaciones | spacy.io |
| OCRmyPDF + Tesseract | OCR de escaneados y fotos | ocrmypdf.readthedocs.io |
| OpenCV | Contorno, recorte y enderezado de la foto del DNI | opencv.org |
| PyMuPDF | Tachado real (borra el texto, no solo lo tapa) y limpieza de metadatos | pymupdf.readthedocs.io |
| Lingua | Detección de idioma, local | github.com/pemistahl/lingua-py |
| python-stdnum | Validación de CUPS y referencia catastral | github.com/arthurdejong/python-stdnum |
| GLiNER | Segundo detector de datos personales | github.com/urchade/GLiNER |
| FastAPI | Servidor web | fastapi.tiangolo.com |

El código propio está en `app/` (unas 5.500 líneas con la interfaz, comentadas), por si quieres revisarlo o que alguien lo audite.

---

## Cómo se publica (automático)

Cada vez que cambia el código, y además cada lunes para recoger parches de seguridad, GitHub Actions:

1. ejecuta las pruebas de la lógica propia;
2. construye la imagen con los modelos dentro (spaCy es/ca/en y GLiNER);
3. la arranca **sin acceso a Internet** y con el mismo endurecimiento que en el NAS;
4. le pasa un contrato ficticio (español, catalán e inglés, con DNI, NIE, IBAN, CUPS, referencia catastral, póliza…) y un escaneado con OCR, y comprueba que detecta, tacha, verifica y restaura, y que dos documentos pueden compartir marcadores;
5. mide la RAM al arrancar, con los modelos cargados y tras la inactividad (aparece en el resumen de cada ejecución);
6. **solo si todo pasa**, la publica como `ghcr.io/z2gpmc0q/anonimizador:vX.Y.Z` (el número del archivo `VERSION`) y como `latest`, y si la versión es nueva crea su entrada en **Releases** con las notas de `CHANGELOG.md`.

Puedes ver cada ejecución en la pestaña **Actions** del repositorio.

## Instalación en el NAS (sin SSH)

Tiempo: unos 10 minutos, más la descarga de la imagen (aproximadamente 4–5 GB, una sola vez por versión).

### 1. Comprobar que la imagen está publicada

En GitHub, en tu repositorio `anonimizador`:
1. Pestaña **Actions**: la última ejecución debe tener una marca verde ✔.
2. A la derecha, en **Packages**, aparece `anonimizador`. Entra → **Package settings** → *Change visibility* → **Public**. Así el NAS puede descargarla sin contraseña. La imagen no contiene ningún dato tuyo.

### 2. Crear el proyecto en la app Docker de UGOS

1. Abre **Docker** en UGOS → **Proyecto** → **Crear**, igual que con Immich o Paperless.
2. Nombre: `anonimizador`.
3. Pega el contenido de `docker-compose.yml` (ya apunta a la versión actual, `v1.11.0`) y cambia `ANON_PASSWORD` por una contraseña larga (12 caracteres o más, distinta a la del NAS). Guárdala en tu gestor de contraseñas.
4. **Desplegar**. UGOS descarga la imagen y arranca el contenedor. Tras 1–2 minutos, mientras carga los modelos, su estado pasa a *healthy* (en ejecución).

No hay que crear carpetas ni cambiar permisos: los datos van en un volumen de Docker que se crea solo, con los permisos correctos.

### 3. Firewall y acceso

- Tus reglas del firewall de UGOS para `192.168.1.0/24` y `100.64.0.0/10` deben permitir el puerto **8010**. Si permiten «todos los puertos», no hay que hacer nada; si van puerto a puerto, añade el 8010 en ambas.
- **No abras el 8010 en el router.**
- En casa: `http://192.168.1.150:8010`
- Fuera de casa, con Tailscale activo en tu dispositivo: `http://nas-casa:8010` (o la IP `100.x.x.x` del NAS). Funciona si tu contenedor de Tailscale usa `network_mode: host`, que es lo habitual.

Aparece la página de acceso: usuario (`anon`) y la contraseña que pusiste.

- **Recordarme en este dispositivo**: no vuelve a pedir la contraseña durante 30 días (`SESSION_DAYS` en el compose). Sin marcarla, la sesión dura hasta cerrar el navegador (máximo 12 h). No la marques en un equipo compartido.
- **Salir** (arriba a la derecha) cierra la sesión en ese dispositivo.
- La sesión es una cookie firmada, solo para este sitio (`HttpOnly`, `SameSite=Strict`). Si cambias `ANON_PASSWORD`, todas las sesiones recordadas dejan de valer: es la forma de cerrar la sesión de un móvil perdido.
- Tras 10 intentos fallidos en 15 minutos desde un mismo dispositivo, el acceso se bloquea hasta que pasen 15 minutos, también con la contraseña correcta. Las sesiones ya abiertas siguen funcionando; reiniciar el contenedor quita el bloqueo.

### 4. Tus listas (recomendado, desde la web)

Pestaña **Listas**:
- **Ocultar siempre**: nombres y apellidos de la familia, vuestra dirección, nº de póliza, etc. Se ocultan aunque el detector no los vea (por ejemplo, en mayúsculas o en una tabla):
  ```
  María García López;PERSONA
  García López;PERSONA
  Carrer de Balmes 45;DIRECCION
  ```
- **No ocultar nunca**: palabras que el detector marca por error (Agencia Tributaria, tu banco, hospitales con nombre de persona…). Se compara el valor completo: añade la forma exacta que veas en la revisión.

Pulsa **Guardar listas**. Si cambias de pestaña sin guardar, lo escrito se conserva y la app te lo recuerda. Si entretanto otra persona ha cambiado las listas, se juntan los dos cambios.

**Desde la revisión (v1.3.0)**, sin ir a la pestaña Listas. Así las listas se van completando con el uso; el programa no aprende solo:
- En la vista **Como lista**, cada dato tiene dos botones: **Ocultar siempre** y **No ocultar nunca**. Se guarda al momento y aparece un aviso con **Deshacer** durante unos segundos. «No ocultar nunca» además lo desmarca en ese documento.
- Para lo que añades a mano (escrito o seleccionado en el documento), marca **«Guardar también en Ocultar siempre lo que añadas a mano»**: se guarda al pulsar *Ocultar datos*.
- No se duplica nada: si el valor ya estaba en la lista, solo avisa.

---

## Cómo se usa

La app tiene tres secciones: **Documento** (el flujo de tres pasos), **Copia DNI** y **Listas**.

1. **Subir**: arrastra el PDF o la foto a la zona de subida, o púlsala para elegirlo. Luego pulsa **Buscar datos personales**. Un PDF digital tarda segundos; uno escaneado, aproximadamente 5–20 s por página. Verás por qué página va y puedes **Cancelar**. El análisis se hace en el NAS: puedes cerrar la página y abrir el documento más tarde. Si hay otro en marcha, el tuyo espera su turno.
2. **Revisar**: ves el documento entero con los datos encontrados resaltados en colores según su tipo. Este es el paso importante:
   - **pulsa un dato resaltado** para dejarlo visible (queda con borde discontinuo); vuelve a pulsarlo para ocultarlo;
   - **selecciona con el ratón o el dedo cualquier otro texto** y en la barra que aparece abajo elige el tipo y pulsa **Ocultar**. Se oculta en todo el documento;
   - si lo prefieres, en **Como lista** tienes los mismos datos agrupados por tipo, con la frase donde aparece cada uno.
3. **Copiar al LLM**: verás el documento tal como lo recibirá el LLM, con los datos tapados por barras de tinta. Pulsa **Copiar texto** y pégalo en Claude o Gemini. También puedes descargar el PDF tachado.
4. **(Opcional) Volver a poner los nombres**: debajo del resultado, en «Ya tengo la respuesta: volver a poner los nombres», pega la respuesta del LLM y los marcadores se cambian por los datos reales solo en tu pantalla. Esa respuesta restaurada **no** se la reenvíes al LLM.
5. **Terminar y borrar del NAS**: elimina al momento el documento, el resultado y la tabla de marcadores (y los demás documentos que compartan marcadores con él; te avisa antes). Si algo no se puede borrar, lo dice. Si no lo pulsas, se borran solos al cumplirse el plazo (`RETENTION_DAYS`), aunque nadie abra la web.

**Documentos recientes** (debajo de la zona de subida): los que siguen en el NAS, con su estado y cuándo se borran. Con **Abrir** vuelves a la revisión o al resultado, por ejemplo para poner los nombres en la respuesta del LLM días después; con **Borrar** lo quitas al momento. Lo que marcas en la revisión se guarda solo. Hay una única cuenta: quien entre con ella ve los documentos de todos.

Consejos:
- Envía al LLM **el texto**, no el PDF: es más fiable y el LLM lo procesa mejor.
- El mismo valor siempre recibe el mismo marcador dentro de un documento, así que el LLM puede razonar («[PERSONA_1] le debe dinero a [PERSONA_2]»).
- La interfaz se adapta al móvil y al modo oscuro del sistema.

### Copia DNI: tapar datos, marca de agua y registro

Para las copias del DNI, NIE o pasaporte que entregas a una inmobiliaria, gestoría, etc. Antes de dar una copia, comprueba si de verdad hace falta: según la AEPD, para contratar un servicio o ejercer tus derechos normalmente basta con enseñar el documento, y los hoteles no pueden pedir copia. Los bancos y otras entidades obligadas por la ley de blanqueo sí pueden exigirla completa: ahí no tapes nada.

La pestaña tiene dos vistas: **Nueva copia** (los pasos) y **Registro** (las copias que ya has entregado).

1. **Documento.** **Copia DNI** → **Nueva copia** → elige **DNI o NIE** o **Pasaporte** → sube la foto del **anverso** y, si es otra foto, la del **reverso** (o un PDF con las dos caras) → **Continuar**. En el móvil, **📷 Foto del anverso / del reverso** abre directamente la cámara.
   - **Encuadrar.** La app marca el contorno de cada cara. Si no coincide, arrastra los puntos amarillos hasta las esquinas (la lupa enseña lo que tapa el dedo) y pulsa **Recortar y enderezar**: quita el fondo y lo deja recto. Es lo que más ayuda a encontrar los datos. Si el documento ya llena la imagen, usa **Usar la foto sin recortar**.
2. **Datos de la entrega.** Destinatario, finalidad y fecha (obligatorios); persona de contacto, medio de entrega (correo, WhatsApp, en mano, web o app…) y notas (opcionales). Destinatario, finalidad y contacto se autocompletan con lo que ya usaste. Aquí eliges también si se anota en el registro y cuándo recordarte pedir que la borren.
3. **Qué hacer con la copia.** Marca una de las dos opciones o las dos. Si alguna cara sale de lado, gírala con ↺ ↻: los recuadros giran con ella.
   - **Tapar datos.** La app propone recuadros según el modo:
     - **Mínimo**: número de soporte (también en la zona de códigos del reverso, donde se repite) y equipo de expedición. Es lo que recomienda la AEPD.
     - **Recomendado** (por defecto): además, firma y nombre de los padres.
     - **Manual**: nada automático; eliges tú.

     Toca un recuadro para moverlo, cambiar su tamaño (círculos amarillos) o quitarlo; **Deshacer** vuelve atrás. **Foto**, **Domicilio** y **Firma** los tapan de un toque; si la app no los encuentra, pone el recuadro en un sitio aproximado y te avisa para que lo coloques. **Tapar otra parte** abre la imagen a pantalla completa para dibujar un recuadro donde quieras; con dos dedos amplías. **Lo que veas en negro es lo que saldrá en negro.**

     La búsqueda tarda unos segundos y tiene un tope de unos 20 por cara; se puede cancelar para tapar a mano. Mientras busca no deja generar la copia, para que no salga nada sin tapar.
   - **Añadir marca de agua** con el destinatario, la finalidad y la fecha:
     - **Fuerte**: para enviar a personas (correo, WhatsApp, en papel).
     - **Suave**: para webs que leen el DNI automáticamente. Si aun así la rechazan, sube la copia sin marca, pero **solo en su web o app oficial**.
**Pasaporte.** Solo hace falta la foto de la página de datos (la de la foto y los códigos). Sus modos son:
   - **Mínimo**: oficina expedidora.
   - **Recomendado**: además, firma y número personal (el del DNI; en menores de 14 años sin DNI, el del padre, la madre o el tutor), también en las líneas de códigos de abajo. El **número de pasaporte queda visible**; si a quien recibe la copia le basta tu DNI, hazlo al revés con los atajos **Número personal** y **Nº de pasaporte**.
   - **Manual**: eliges tú.

   La AEPD no tiene un criterio específico para pasaportes: estos modos aplican el del DNI (tapar lo que no hace falta para identificarte) a los datos que fija el Real Decreto 896/2003, art. 10. Está pensado para el pasaporte español; con otros, revisa más y tapa a mano. Si la app avisa de que no ha leído las líneas de códigos, tapa ahí el número personal.
4. **Generar la copia** → comprueba la vista previa → **Descargar**. Con dos caras sale un solo JPG (una debajo de otra) o un PDF de dos páginas.

Lo tapado y la marca se **aplanan a imagen**: no se pueden quitar editando el archivo. La copia sale sin EXIF ni metadatos y **el documento no se guarda en el NAS**.

**Registro de copias entregadas** (vista **Registro**). Si dejas marcada «Anotar la entrega», se guarda (sin la imagen) a quién, para qué, cuándo, por qué medio, a qué persona y qué se tapó, con una **referencia** de 6 caracteres. Si la copia lleva marca de agua, la referencia va impresa en la franja roja: si aparece donde no debe, te dice de dónde salió.
- **Recordatorio**: eliges cuándo pedir que la borren (1, 3, 6 o 12 meses). Cuando llega la fecha, la copia se resalta y la pestaña muestra un número.
- **Pedir borrado** copia una solicitud de supresión (art. 17 RGPD) lista para pegar en un correo a esa empresa; añade tu nombre y envíala. La copia pasa a «Borrado solicitado»; cuando te lo confirmen, pulsa **Borrado confirmado**.
- **Buscar** por destinatario, finalidad, contacto, notas o referencia, y **filtrar** por estado.
- **Exportar** descarga el registro en CSV (se abre con Excel); en el menú **⋯**, **Importar desde un CSV** lo restaura (no duplica ni pisa lo que ya está).
- El registro vive en su propio volumen de Docker, `anonimizador_registro`: inclúyelo en la copia de seguridad (ver *Mantenimiento*).

## Limitaciones (léelas)

- **Ninguna detección automática es perfecta.** Revisa siempre el texto antes de enviarlo. Los fallos típicos son nombres poco comunes, nombres en MAYÚSCULAS dentro de tablas y apodos. Usa la lista «Ocultar siempre» para los nombres que se repiten, o selecciónalos en la revisión.
- **Nombres que son palabras comunes**: desde v1.2.0, un nombre o lugar cuyas palabras aparecen también en minúscula en el documento se descarta (evita tachar títulos y palabras como «Restaurante»). Un nombre suelto que coincida con una palabra común del texto y no esté en `NOMBRES_AMBIGUOS` puede no detectarse: con tratamiento («Sr. …») o tras una etiqueta («Titular: …») sí se detecta siempre. Añádelo en la revisión o a «Ocultar siempre».
- **Metadatos**: el PDF tachado sale sin metadatos (autor, título, programa, fechas, XMP), sin archivos adjuntos ni enlaces, y desde v1.4.2 sin el EXIF de las fotos (ubicación GPS, móvil, fecha, autor). El documento original que subes no se modifica.
- **Reidentificación por contexto**: «el alcalde de Vic en 2024» identifica a alguien aunque no aparezca su nombre. La herramienta no detecta eso.
- **Imágenes dentro de PDF digitales** (firmas escaneadas, logotipos con nombre, sellos) no pasan por OCR, así que pueden quedar visibles en el PDF tachado. La app te dice en qué páginas hay. El texto de salida no las incluye.
- **Escaneados de mala calidad o texto manuscrito**: si el OCR lee mal un nombre, no se detecta. Revisa con más cuidado.
- La conexión es `http` sin cifrar dentro de tu LAN. Por Tailscale va cifrada. No lo expongas nunca a Internet.

## Privacidad: qué se guarda y dónde

| Qué | Dónde | Cuánto tiempo |
|---|---|---|
| Documento original subido | No se guarda; se borra tras el análisis | — |
| Copias del DNI (original y resultado) | No se guardan: solo en memoria mientras se generan | — |
| Registro de copias entregadas (sin imágenes) | Volumen Docker propio `anonimizador_registro` (`copias.json`) | Hasta que quites cada entrada |
| PDF de trabajo (con datos) y tabla de correspondencias | Volumen Docker `anonimizador_anon_datos` (SSD) | `RETENTION_DAYS` días (1 si no se cambia), o al pulsar «Terminar y borrar» o «Borrar» |
| Texto y PDF anonimizados | Mismo volumen | Igual |
| Tus listas | Volumen `anonimizador_registro` (`listas/`) | Hasta que las cambies |
| Registros (logs) | Docker; solo peticiones, sin contenido | Rotación de 10 MB |

El contenedor funciona sin root, con el sistema de archivos en solo lectura, sin capacidades de Linux, con límites de memoria y CPU y sin llamadas a Internet: no hay telemetría ni APIs externas, y GitHub lo prueba en una red sin salida.

Lo único que hay en GitHub es el código y la imagen, públicos y sin datos tuyos. Tus documentos, tus listas y tu contraseña solo existen en el NAS.

## Mantenimiento

- **Versiones**: el compose usa una versión fija (`…/anonimizador:v1.11.0`). El número sale del archivo `VERSION`; cuando cambia, GitHub crea la versión en **Releases** con sus cambios (también en `CHANGELOG.md`). Las reconstrucciones semanales actualizan la imagen de la misma versión con los parches de seguridad.
- **Actualizar**: en la app Docker de UGOS, edita el proyecto `anonimizador`, cambia el número de versión en la línea `image:` y vuelve a desplegarlo. Al cambiar el número, UGOS descarga la imagen nueva sí o sí. Los datos y las listas se conservan.
- **Dependencias fijas** (desde v1.1.1): `constraints.txt` fija la versión exacta de todos los paquetes de Python, y el `Dockerfile` la de torch, los modelos de spaCy y la revisión del modelo GLiNER. Dos compilaciones del mismo commit instalan lo mismo; la reconstrucción semanal solo cambia los parches de Debian de la imagen base (`python:3.12-slim-trixie`). Para actualizar dependencias:
  1. Cambiar los rangos en `requirements.txt` (o la versión en el `Dockerfile`) y regenerar `constraints.txt` con lo que instala la imagen nueva: `docker run --rm --entrypoint pip ghcr.io/z2gpmc0q/anonimizador:<commit> freeze --exclude torch --exclude es-core-news-lg --exclude ca-core-news-md --exclude en-core-web-md`.
  2. Subir `VERSION` y anotar el cambio en `CHANGELOG.md`: las pruebas de GitHub Actions validan la imagen antes de publicarla.
- **Volver atrás**: si una versión da problemas, pon el número anterior y despliega de nuevo.
- **Sin Internet**: la app no hace conexiones salientes (GitHub lo prueba en una red sin salida). No uses `networks: internal: true` en el compose: esa red impide publicar el puerto 8010 y dejarías de poder abrir la web.
- **Estado**: en la app Docker, el contenedor debe aparecer en ejecución (*healthy*).
- **Copia de seguridad**: las **listas** y el **registro de copias entregadas** van en un volumen propio, `anonimizador_registro`, para que Backrest los copie solo. Los trabajos son temporales y no necesitan copia (y no deben salir del NAS: contienen documentos con datos). En el proyecto `backup`, monta el volumen en solo lectura (formato largo, porque UGOS puede descartar en silencio el corto) y añade la ruta `/userdata/anonimizador` a los planes:

  ```yaml
      volumes:
        - type: volume
          source: anonimizador_registro
          target: /userdata/anonimizador
          read_only: true
  # …y al final del compose:
  volumes:
    anonimizador_registro:
      external: true
  ```

  Comprueba con `docker inspect backrest` que aparece y restaura un archivo de prueba. Lo que borres del registro sigue en las copias antiguas hasta que caduquen.
- **Actualizar a la v1.11.0 desde una anterior**: solo cambia el número de versión. Al arrancar, las listas se copian solas al volumen `anonimizador_registro` (en el registro del contenedor aparece «Listas copiadas…»); las antiguas se quedan donde estaban, por si vuelves atrás.
- **Avisos de seguridad de las librerías**: cada lunes GitHub comprueba las versiones de `constraints.txt`. Si alguna tiene un fallo conocido con arreglo, abre una incidencia en el repositorio y te llega un correo. Los avisos revisados que no afectan a esta app están en `scripts/avisos-aceptados.txt`. La reconstrucción de los lunes solo actualiza el sistema base, no las librerías. GitHub desactiva las tareas programadas de los repositorios públicos tras 60 días sin actividad: si te avisa por correo, reactívalas en la pestaña **Actions**.
- **Actualizar a la v1.8.0 desde una anterior**: pega el `docker-compose.yml` nuevo, que añade el volumen `anon_registro`. Al arrancar, el registro se mueve solo del volumen de datos al nuevo (en el registro del contenedor aparece «Registro migrado…»). Si no añades el volumen, todo sigue funcionando como antes.

## Solución de problemas

| Síntoma | Causa / solución |
|---|---|
| No descarga la imagen («denied» o «not found») | El paquete en GitHub no es público (paso 1). |
| El contenedor se reinicia sin parar | Mira su registro en la app Docker. Si dice «Define ANON_USER y ANON_PASSWORD», la contraseña tiene menos de 12 caracteres. |
| No carga la web | Espera 1–2 minutos tras arrancar (carga de modelos). Revisa el firewall de UGOS para el puerto 8010. |
| «Fallo de OCR» | PDF dañado o con restricciones. Prueba a imprimirlo a PDF de nuevo. |
| «El PDF está protegido con contraseña» | Quita la contraseña antes de subirlo. |
| PDF con firma digital | Se procesa con normalidad (desde v1.3.1); el PDF tachado ya no lleva la firma, porque anonimizarlo cambia su contenido. |
| No encuentra el contorno del DNI | Fotografíalo sobre un fondo liso y de otro color, con las cuatro esquinas a la vista, o coloca las esquinas a mano. |
| «No ha dado tiempo a leer…» | Suele pasar con fotos sin recortar sobre telas o maderas. Vuelve al encuadre y recórtala, o tapa a mano. |
| Se queda sin memoria | Sube `mem_limit` en el proyecto (tienes 24 GB de RAM). |
| Se escapan datos | Añádelos a «Ocultar siempre» o selecciónalos en la revisión. Para que GLiNER detecte más, baja `GLINER_UMBRAL` (por defecto `0.45`; prueba `0.35`). |
| Marca cosas que no son datos personales | Añádelas a «No ocultar nunca». Si son muchas y las marca GLiNER, sube `GLINER_UMBRAL` (por ejemplo `0.55`). |
| El análisis tarda más que antes | GLiNER añade unos segundos por página. Si te sobra precisión y prefieres velocidad, pon `GLINER: "0"`. |
| El primer análisis tarda más | Normal: está cargando los modelos. Si te molesta, sube `IDLE_SECONDS` (por ejemplo `3600`) o ponlo a `0` para no liberarlo nunca. |

## Pruebas

- `tests/test_basico.py`: lógica propia (DNI/NIE/NSS, CUPS, catastro, direcciones, tratamientos, seudonimización, marcadores compartidos y restauración). No necesita Docker.
- `tests/e2e.py`: prueba completa contra el contenedor; la ejecuta GitHub Actions en cada publicación.
- `tests/ui.py`: recorre la app en un móvil simulado (Chromium, con gestos táctiles) y guarda capturas; también en cada publicación.
- `tests/generar_fixtures.py`: genera los documentos ficticios de prueba.

## Licencias

Uso personal. Componentes: Presidio (MIT), spaCy (MIT; algunos modelos de idioma son GPL), GLiNER y su modelo (Apache-2.0), PyTorch (BSD), OpenCV (Apache-2.0), PyMuPDF (AGPL), OCRmyPDF (MPL-2.0), Tesseract (Apache-2.0), Lingua (Apache-2.0), python-stdnum (LGPL) y FastAPI (MIT). Las licencias copyleft (GPL/AGPL) solo importan si redistribuyes el software, no para uso doméstico.
