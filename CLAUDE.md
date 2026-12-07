# TurnoEmpleados (app de escritorio, ventana "Turnos")

Reemplazo en Python de un libro de Excel con macros (módulo Pagos).**El módulo de Inventario se eliminó** (código, pruebas y pantallas); `_migrar` borra las tablas `producto`/`movimiento` y la vista `v_resumen` solo si están vacías.

## Convenciones
- Python 3.11+, SQLite (`sqlite3` estándar), UI con PySide6. Explicaciones breves y precisas.
- Toda la lógica de negocio vive en `app/db.py`, `app/pagos.py`, `app/auth.py` (y `app/exportar.py` arma el Excel); la UI (`app/ui/`) solo llama a esas funciones y muestra `ValueError` al usuario.
- Los cálculos se definen una vez en SQL (`v_pago`); `pagos.calcular_pago_dia` es solo vista previa y debe coincidir (hay test).
- Pruebas: `python -m unittest discover -s tests -t .`
- Ejecutar: `python main.py` (datos en `db.RUTA_DATOS` = `~/TurnoEmpleados/datos.db`). `db.preparar_ruta_datos()` (main y CLI) crea la carpeta y, si no hay base, copia la de `RUTA_ANTERIOR` (`~/SalariosInventario`) con la API de backup; nunca sobrescribe ni borra la anterior.
- Ejecutable: `python -m PyInstaller --noconfirm TurnoEmpleados.spec` → `dist/TurnoEmpleados.exe` (onefile, sin consola). Título de la ventana: "Turnos" (`MainWindow`).
- **Demostración**: `python main.py --demo` abre `~/TurnoEmpleados/demo.db` (título "Turnos (DEMO)"; la crea si no existe). `python -m app.demo` la recrea: 5 trabajadores, 3 meses cerrados (con y sin observación), turnos del mes actual, un turno abierto y uno olvidado (rojo). `app/demo.py` nunca escribe en `RUTA_DATOS` y no crea administrador (se crea al entrar a Admin). **Solo desde la consola**: el .exe ignora `--demo` (`main.ES_EXE` = `sys.frozen`) y `app.demo` está en `excludes` de `TurnoEmpleados.spec`, así que el .exe solo abre la versión real.
- Al terminar cada cambio, actualizar este `CLAUDE.md` y `requirements.txt` si corresponde.
- Esquema: tablas en `db.SCHEMA`; columnas nuevas para bases existentes van en `db._migrar`; las vistas (`db.VISTAS`) se borran y recrean en cada `conectar`, así que pueden usar columnas nuevas.

## Pantalla del administrador (`app/ui/pagos_view.py`, `PagosView`)
- Pestañas: **Datos Empleado** (por defecto al ingresar, `mostrar_inicio`), **Turnos** (registros terminados del periodo abierto), **Turnos abiertos** y **Turnos Mensuales** (meses cerrados). "Pago Mensual" (en $) se eliminó.
- **Sin pagos en la UI**: no se muestran salario, valor hora, bonificaciones, auxilio, deducciones, pago día ni totales en $. La base y `pagos.py` los conservan (los turnos son filas de la tabla `pago`). Al editar, los campos ocultos conservan su valor (`_guardar_registro(base=...)`; el salario en `_editar_emp`).
- Turnos: columnas Fecha, ID, Cédula, Trabajador, Hora de entrada, Hora de salida, Horas trabajadas y **Observaciones** (olvidó cerrar, cerrado por el administrador, turno de 12 horas o lo que escriba el admin). También se ve como tooltip de la fila (`Tabla(nota=...)`) y se edita en el formulario.

- **Jornada corta (amarillo)**: `v_pago.horas_dia` = suma de horas de TODOS los turnos del trabajador en esa fecha (día de entrada); `v_pago.jornada_corta` = 1 si `round(horas_dia*60) < db.MINUTOS_JORNADA_MINIMA` (470 = 7:50). Se calcula al consultar (no se guarda): un día partido (08-12 y 13-17) deja de estar en amarillo al cerrarse el segundo turno, y vuelve si se elimina uno. Rojo (`cierre_automatico`) tiene prioridad (`PagosView._color_registro`). `Tabla(resaltar=...)` acepta "rojo"/True o "amarillo". Índice `ix_pago_empleado_fecha` para la suma.

## Turnos Mensuales (cierre de mes)
- `pagos.cerrar_mes(conn, 'YYYY-MM', hoy=None)`: cierra **un mes calendario terminado** (`mes < mes actual`), sin cerrar antes y sin turnos abiertos que empezaran en ese mes; debe tener turnos. Marca `pago.cierre_id` solo de los turnos con fecha en ese mes (salen de la pestaña Turnos, que muestra `cierre_id IS NULL`) y guarda una foto en `cierre_horas` (cierre_id, empleado_id, codigo, trabajador, horas, observacion) para cada trabajador activo o que trabajó ese mes. Todo en una transacción.
- Observación automática `OBS_HORAS_MES` = "No trabajó todas sus horas" si `round(horas, 4) < HORAS_MES` (210). Las horas se guardan redondeadas a 4 decimales (sumas de minutos dan 210.00000000000014).
- `cierre.mes` ('YYYY-MM', índice único; cierres viejos sin mes no se listan). `meses_cerrables` = meses terminados con turnos sin archivar (lo que ofrece el botón). `mes_cerrado`: `_validar_pago` impide registrar/editar/mover turnos a un mes cerrado.
- `turnos_mensuales(mes=, empleado_id=, solo_observacion=)` ordenado por mes y ID. UI: "Ver" = Por mes (combo de meses cerrados) / Por trabajador (`Buscador`, incluye inactivos con historial) / Con observación; filas con observación en rojo.
- `eliminar_empleado` desactiva (no borra) si el trabajador aparece en `cierre_horas`.
- **Exportar semana a Excel** (botón en Turnos Mensuales): primero pregunta **qué semana** (lunes a domingo) con un combo (`pedir`, tipo `combo`, valor = lunes en ISO): `pagos.semanas_exportables(conn, hoy=None)` = la semana actual (marcada "Esta semana ·", elegida por defecto) más toda semana con turnos de cualquier mes, de la más reciente a la más antigua; texto con `exportar.etiqueta_semana` ("Lun 30 nov al Dom 6 dic 2026"). Luego `exportar_horas_semana(conn, ruta, dia)`. `pagos.horas_semana(conn, dia=None)` = horas de cada trabajador por día (cada turno en su fecha de entrada; turnos abiertos no cuentan; turnos de meses cerrados sí), total y observación `OBS_HORAS_MES` si `round(total*60) < db.HORAS_SEMANA*60` (**42 h**). Entran activos y quienes tengan turnos esa semana. `app/exportar.py` escribe las horas como **duraciones de Excel** (horas/24 con formato `[h]:mm`, redondeadas al minuto): se ven 8:30 y se suman (42:00); openpyxl las relee como `timedelta`. Archivo sugerido `Horas_semana_<lunes>.xlsx`. El aviso de 42 h es solo del Excel; el cierre de mes sigue usando 210 h.

## Acceso (login)
- Flujo en `app/ui/main_window.py` (constantes de pantalla `INICIO_ID, LOGIN_ADMIN, PAGOS, CUENTA, TURNO`): la app abre en "Por favor entre su ID" (`_inicio_id`). La pestaña *Admin* (arriba a la derecha) lleva al login; al ingresar se va a la pantalla del administrador en la pestaña **Datos Empleado** (`PagosView.mostrar_inicio`; ya no hay menú Entrada). *Cerrar sesión* vuelve al inicio.
- Usuarios en la tabla `usuario`; **nunca** guardar contraseñas en texto ni credenciales en el código. `app/auth.py`: hash PBKDF2-HMAC-SHA256 (biblioteca estándar, `ITERACIONES = 600_000`, sal aleatoria de 16 bytes) guardado como `pbkdf2_sha256$iter$sal$hash`; `verificar_admin(conn, ...)` da el mismo error exista o no el usuario.
- Sesión: `MainWindow.usuario` (fila de `auth.obtener_usuario`, la devuelven `verificar_admin`/`crear_primer_admin`). `_ir` manda al inicio si se pide una pantalla de `_REQUIEREN_SESION` sin sesión.
- Pantallas con sesión usan `_barra_sesion()`: arriba a la derecha la pestaña "👤 <nombre visible>" (abre `CUENTA`) y "Cerrar sesión". `auth.nombre_visible` = `nombre_mostrar` o, si está vacío, el usuario.
- "Mi cuenta" → `auth.actualizar_cuenta(conn, uid, clave_actual, nombre_mostrar, usuario, nueva_clave, confirmacion)`: exige la contraseña actual; nueva clave vacía = no se cambia. Al guardar vuelve a la pantalla anterior.
- Base sin usuarios → la pantalla de login pasa a "Crear administrador" (`crear_primer_admin`, solo funciona si no hay ninguno).
- Línea de comandos: `python -m app.auth crear|cambiar-clave <usuario>` (pide la clave con getpass) y `python -m app.auth listar`; `--db` para otra base. Por defecto usa `db.RUTA_DATOS`.
- Pruebas de auth bajan `auth.ITERACIONES` para ir rápido.

## Turnos (pantalla de ID → marcar entrada/salida)
- *Entrar* → `pagos.buscar_empleado_por_codigo` (activo, sin mayúsculas/espacios); inválido = aviso. Válido → `app/ui/turno_view.py` (`TurnoView`): "Bienvenido <nombre>" y botones *Inicio de turno* / *Fin de turno*, letra muy grande.
- El botón activo lo decide `pagos.turno_abierto`: sin turno → Inicio brilla verde (Fin gris y deshabilitado); con turno → Fin brilla rojo. Brillo = `QGraphicsDropShadowEffect` animado.
- Tabla `turno_abierto` (máx. uno por trabajador, `inicio` con fecha y hora completas). `iniciar_turno` lo guarda; todo cierre pasa por `pagos._cerrar_turno` (borra el turno y llama a `registrar_pago` en una sola transacción; fecha = día de entrada, demás campos 0).
- Duración medida con los minutos guardados (`_minuto`): < 1 min o reloj atrasado → error.
- **Máximo 12:00 horas en todo pago** (`HORAS_MAXIMAS_TURNO`, validado en `_validar_pago` para registrar/editar/turnos): 12:00 se acepta, 12:01 no.
- **Turno olvidado**: `cerrar_turnos_vencidos` cierra los de más de 12:00 con salida = entrada + 12:00, `observaciones = OBS_OLVIDO` ('Olvidó cerrar el turno') y `pago.cierre_automatico = 1` (fila roja en la pestaña Turnos vía `Tabla(resaltar=...)`). Se ejecuta al abrir la app, cada `MS_REVISAR_TURNOS` (30 s, `MainWindow._revisar_turnos`), al entrar un ID, en `PagosView.refrescar` y dentro de `finalizar_turno` (si el turno venció, error "se cerró automáticamente").
- Avisos (rojo + observación, `cierre_automatico = 1`): turno olvidado (`OBS_OLVIDO`), turno manual de 12:00 h en `registrar_pago` (`OBS_12_HORAS`, se antepone a lo escrito con `_con_aviso`) y turno cerrado por el admin (`OBS_CERRADO_ADMIN`). Los cierres de la pantalla de ID pasan `_cierre_automatico=False` (sin aviso aunque sean 12:00).
- `editar_pago` (solo mes abierto) pone `cierre_automatico = 0` (deja de estar en rojo); conserva el valor hora salvo que cambie el trabajador. Un turno de un trabajador **inactivo** se puede editar si sigue siendo suyo (`permitir_inactivo`); el formulario lo muestra como "ID - Nombre (inactivo)". Turnos nuevos para inactivos: no.
- **Sin cruces**: `_validar_sin_cruce` (llamado desde `_validar_pago`, o sea registrar/editar/todo cierre de turno, y desde `iniciar_turno`) impide que un trabajador tenga dos turnos que compartan tiempo; pegados (08-12 y 12-16) sí. Usa fecha+hora reales (`_intervalo`, los nocturnos llegan al día siguiente), mira turnos de cualquier mes (sin los viejos con `hora_entrada = ''`) y el turno abierto como [entrada, entrada + 12:00]. Al editar se excluye el propio turno. Si al cerrar un turno abierto hay cruce, no se cierra (queda en "Turnos abiertos" para el admin).
- Pestaña **Turnos abiertos** (PagosView): mismo filtro `Buscador` que Pagos (`listar_turnos_abiertos(empleado_id, codigo)`), tiempo transcurrido y hora de cierre automático; *Cerrar turno* (`cerrar_turno_manual`: usa la **hora del equipo**, no se escribe; pide confirmación) y *Descartar turno* (`descartar_turno`, sin pago).
- Mensaje "¡Bienvenido! / Hora de entrada" o "¡Que tengas un buen día! / Hora de salida" por `MS_MENSAJE` (3 s) y vuelve al inicio; sin tocar nada, vuelve tras `MS_INACTIVIDAD` (20 s). `TurnoView.terminado` solo saca de la pantalla TURNO.
- `eliminar_empleado` borra su turno abierto.

## Trabajadores
- `empleado.codigo` = ID interno del trabajador: **tres números** (`001`…) desde el 2026-11-24; los `T001` anteriores se conservan. `db.siguiente_codigo` sigue al mayor número existente contando ambos formatos (con T002 → 003), único sin distinguir mayúsculas, se guarda en mayúsculas. Vacío al crear → `pagos.siguiente_codigo`; vacío al editar → se conserva. `_migrar` asigna IDs a bases viejas por orden de `id`.
- `cedula` sigue siendo opcional y distinta del ID.
- El trabajador se elige escribiendo su ID con `widgets.Buscador` (combo editable, autocompletado "contiene"; opciones "ID - Nombre"). `Buscador.valor()` acepta texto exacto, solo el ID o una coincidencia única; si no, None. Se usa en "Registrar/Editar turno" (campo `buscar` de `FormDialog`; None → `registrar_pago` lanza ValueError) y como filtro de las pestañas Turnos y Turnos abiertos.
- Filtro de la pestaña Turnos (y Turnos abiertos): vacío = todos; trabajador reconocido = sus turnos + tabla "Horas por semana"; otro texto = ID parcial (`pagos.listar_pagos(..., codigo=)`).
- `pagos.horas_por_semana(conn, empleado_id, cierre_id=None)`: semanas lunes–domingo (SQL `date(fecha,'weekday 0','-6 days')`), con días distintos, horas, horas extras, total y pago (la UI muestra solo días y horas).

## Equivalencias con el Excel
- Valor Hora = Salario / 210 (`db.HORAS_MES`).
- Horas trabajadas = Hora de salida − Hora de entrada (`pagos.horas_trabajadas`, HH:MM). Si la salida es menor, el turno cruza medianoche; iguales = error. Se guarda en `pago.horas` al registrar (junto con `hora_entrada`/`hora_salida`); pagos viejos tienen las horas con entrada/salida en ''.
- **Horas extras y recargos están desactivados en la UI** (`pagos_view.MOSTRAR_HORAS_EXTRAS = False`): se ocultan los campos del formulario, las columnas, la pestaña "Datos Recargo" y las columnas extras de "Horas por semana" (vía `_sin_extras`). La base, `registrar_pago` y las vistas SQL los conservan (se registran con 0 / sin recargo) y las pruebas los siguen cubriendo. Para reactivarlos, poner `True`.
- Pago Día = VH·Horas + (1+%recargo)·VH·HorasExtras + Bonif + Auxilio − Deducciones. Sin tipo de recargo, las horas extras valen 0 (igual que en Excel).
- `CerrarPagos` → `pagos.cerrar_mes(mes 'YYYY-MM')` (ver *Turnos Mensuales*).
- Filtro G3 → filtro Trabajador (ID); `SincronizarTrabajadores` ya no hace falta.
- Hojas Productos/Costos/Registro/Resumen (inventario): ya no se usan. Hoja Entrada → reemplazada por la pantalla de ID.
