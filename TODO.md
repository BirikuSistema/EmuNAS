# 📋 EmuNAS - Lista de Tareas y Mejoras (TODO)

Este documento recoge las tareas, mejoras de usabilidad (UX/UI) y nuevas funcionalidades implementadas en EmuNAS v3.4.1.

---

## 🎨 1. Interfaz y Experiencia de Usuario (UI / UX)

- [x] **Reducción de texto y redundancias**
  - Revisar y simplificar textos en diálogos y pantallas principales.
  - Eliminar explicaciones excesivas o repetitivas para hacer la interfaz más directa y limpia.
- [x] **Coherencia visual en componentes**
  - Homogeneizar tamaños y proporciones de botones (alturas y anchos estándar).
  - Mantener espaciados y tipografías consistentes en toda la aplicación.
- [x] **Mejora visual de la ventana de Saves / Backups**
  - Rediseñar el layout de la ventana para mayor claridad.
  - Mejorar la visualización del listado de copias de seguridad y estados de sincronización.
- [x] **Versión en el encabezado y limpieza de botones**
  - Mostrar el número de versión directamente al lado del título de la ventana (`EmuNAS v3.4.1`).
  - Retirar el botón manual de "Buscar actualizaciones" (la comprobación ya se realiza automáticamente al iniciar y solo aparece el botón de actualizar cuando hay una versión nueva disponible).
- [x] **Simplificación del indicador de estado del NAS**
  - No mostrar la dirección IP en el estado "NAS online"; dejar únicamente el indicador claro de conectividad (`● NAS conectado` / `○ NAS no disponible`).

---

## 📁 2. Gestión de Carpetas y Configuración

- [x] **Edición rápida de carpetas ya añadidas**
  - Mantener la guía paso a paso para añadir carpetas nuevas, pero añadir un modo directo de edición/ajuste para carpetas existentes (`EditShareDialog`) con líneas completas para cada ruta de carpeta sin recorrer todo el wizard.
- [x] **Sincronización global de la carpeta `roms`**
  - Permitir sincronizar la carpeta de ROMs al completo en lugar de obligar a configurarla sistema por sistema.
- [x] **Corrección del mensaje al eliminar carpeta de "Solo Dolphin"**
  - Revisar la lógica y los textos al desvincular/eliminar una carpeta en modo Solo Dolphin.
  - Evitar menciones incoherentes sobre restaurar configuraciones de EmuDeck cuando no proceda.

---

## 💾 3. Sistema de Saves y Backups

- [x] **Estructura unificada de carpetas para Backups**
  - Ubicar la carpeta de copias de seguridad en la misma raíz que los saves (`saves/` y `saves_backups/`).
- [x] **Rotación y limpieza automática de backups antiguos**
  - Implementar autoeliminación de backups antiguos (mantener únicamente los últimos 10 backups) para evitar uso excesivo de espacio.

---

## 🕹️ 4. Integración con EmuDeck y Steam ROM Manager (SRM)

- [x] **Soporte para migración de EmuDeck**
  - Detectar cuando el usuario migra su instalación de EmuDeck a una ruta válida con permisos de escritura (por ejemplo, entre almacenamiento interno y tarjeta SD) leyendo `settings.sh`.
  - Actualizar rutas y enlaces automáticamente o permitir descartar el aviso si se usa una ruta personalizada.
- [x] **Optimización de la integración con SRM (Steam ROM Manager)**
  - Añadir lanzador asistido 1-clic que detecta y cierra Steam de forma segura antes de abrir SRM, además de traducción automática de rutas al exportar/importar `userConfigurations.json` entre distintos dispositivos.
