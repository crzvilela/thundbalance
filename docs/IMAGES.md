## Imágenes de la web: subida, tamaños y encuadre

El administrador elige la foto tal como sale del móvil; no hace falta reducirla a mano.

### Subida

**En el navegador** (`src/utils/prepareImage.js`): se aplica la orientación de la cámara, se reduce y se guarda como WebP (JPEG o PNG si el navegador no puede), bajando la calidad poco a poco hasta el peso objetivo; si sigue muy pesada, se reduce el tamaño enseguida. Se ve «8,2 MB → 640 KB», la barra de progreso y el botón Cancelar. Si el servidor está dormido u ocupado, se reintenta una vez («El servidor se está despertando, reintentando…»).

**En el servidor** (`backend/images.py`), que nunca se fía del navegador: máximo **15 MB** (413 mientras llega, antes incluso de leer el formulario), formato comprobado por sus primeros bytes, máximo **60 megapíxeles** (una foto de 48 o 50 MP pasa; 20000 × 20000 no), orientación EXIF aplicada, **todos los metadatos eliminados** (también la posición GPS), WebP, como mucho 1,5 MB y dos imágenes procesándose a la vez. El nombre lo pone el servidor.

| Tipo de encaje | Dónde | Lado mayor | Peso objetivo | Copias para móvil |
|---|---|---|---|---|
| Fondo grande | fondo del hero y de cualquier sección | 2560 px | 900 KB | 640, 1024, 1600 |
| Foto / tarjeta | fotos de servicios, imágenes de contenido, carrusel, testimonios | 1200 px | 400 KB | 640, 1024 |
| Logo | logo de la barra | 800 px | 200 KB | — |
| Avatar | foto de perfil del cliente | 800 px | 200 KB | — |

Nunca se amplía una imagen: solo se hacen las copias más pequeñas que el original. **Formatos:** JPG, PNG y WebP. GIF animado solo hasta 2 MB (se guarda tal cual). SVG no. HEIC (iPhone) solo si el propio navegador puede abrirlo; si no, hay que pasarlo a JPG.

### En la web pública

Cada imagen nueva guarda en el contenido sus medidas, sus copias, su color medio y una vista previa minúscula (`content.imageMeta`). La web usa `srcset` y `sizes` (el móvil descarga la copia pequeña), `width` y `height` (la página no salta), el color o la vista previa mientras carga, `fetchpriority="high"` sin carga diferida en el hero y carga diferida en el resto. Esto vale para el hero, los fondos, las fotos de servicios y de contenido, **el carrusel y las fotos de los testimonios** (en estos dos últimos, sin punto focal ni blanco y negro). **Las imágenes antiguas (solo una dirección, sin datos) se ven exactamente igual que antes.**

### Encuadre y estilo (editor)

En el panel de cada imagen, «Encuadre y estilo»:

* **Punto focal:** haz clic en lo que tiene que verse siempre (una cara, el logo de la pared). Las dos vistas previas muestran cómo se recorta en **móvil** y en **ordenador**. Por defecto, el centro; «Centrar» vuelve a él. También con las flechas del teclado.
* **Oscurecer imagen** (fondos, 0–80 %): si el texto puede leerse mal sobre la foto, aparece un aviso con el contraste estimado; súbelo hasta que desaparezca. No impide publicar.
* **Blanco y negro:** un filtro, la foto no se cambia. Apagado por defecto.
* **Texto alternativo:** qué muestra la foto, para quien no puede verla. Los fondos son decorativos por defecto.

Cambiar la foto mantiene el encuadre y las opciones. Todo va al borrador y solo llega a la web al **publicar**. Una imagen de la landing que ninguna versión del contenido usa desde hace más de un día se borra sola (con sus copias) en la limpieza diaria.

### Imágenes antiguas y espacio

**Admin › Estado del sistema** muestra el espacio que ocupan las imágenes y avisa por encima de `IMAGE_STORAGE_WARN_MB` (500 MB por defecto). Desde ahí, **Optimizar imágenes** lista las de más de 1 MB: «Optimizar» las reduce con **la misma dirección y el mismo aspecto**; el original se guarda hasta «Confirmar» y «Deshacer» lo recupera.

### Vídeos

Se suben tal cual (máximo 300 MB) con barra de progreso, Cancelar y mensajes claros. **Se guardan en el disco de Render y se pierden en cada despliegue o reinicio**: para los vídeos importantes, mejor un enlace de YouTube o Vimeo (opciones a futuro: un almacenamiento de ficheros en Google al migrar, o un disco persistente de pago en Render).
