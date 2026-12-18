# Contribuimos a NETLAB360

### Formularios y actualización de la consola

Mantenemos etiquetas accesibles y ayudas internas (`placeholder`) en campos textuales propios.
Los campos de captura nueva se abren vacíos; preservamos datos de edición y valores operacionales deliberados.
No usamos el texto de ayuda como valor ni como sustituto de la etiqueta.
Los sondeos actualizan datos y vigencia, no reconstruyen selectores sin cambios ni interrumpen una selección activa.
Los cambios de permisos, caducidad y bloqueos de escritura prevalecen sobre la conservación visual.
Contrastamos estas reglas con pruebas de interfaz y revisamos los controles dinámicos nuevos.
Usamos un contorno de un píxel, radio compartido y colores semánticos de tema; conservamos las excepciones de controles internos y foco accesible.
La cuenta regresiva de inactividad emplea advertencia normal y alerta roja durante los diez segundos finales, sin alterar el vencimiento del servidor.
Respetamos la preferencia de movimiento reducido. Los avisos sonoros originales C, D y A distinguen advertencia, criticidad y resolución recibida, no prueban por sí mismos el retorno funcional.
No almacenamos eventos o credenciales en el navegador para coordinar avisos.
Evitamos textos introductorios redundantes y lenguaje educativo en las vistas operacionales; conservamos avisos de seguridad, estados, límites y ayudas necesarias para decidir o actuar.

## Validación explícita de formularios

Conservamos las restricciones del servidor y explicamos antes del envío el formato, intervalo y longitud de los campos con políticas específicas. Presentamos errores junto al campo, en español, con texto y asociación accesible; retiramos el error al corregirlo y conservamos la ayuda previa. No mostramos credenciales, valores sensibles, trazas ni datos de otras cuentas; el rechazo de autenticación sigue siendo genérico cuando distinguir causas revelaría información privada. Verificamos campos dinámicos, teclado, ambos temas, denegaciones del servidor y ausencia de mutación ante entradas inválidas.
