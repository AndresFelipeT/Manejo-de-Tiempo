# TurnoEmpleados

Aplicación de escritorio para controlar los turnos y las horas trabajadas de los empleados. Reemplaza un libro de Excel con macros que se usaba antes.

- Los **trabajadores** marcan su entrada y su salida escribiendo su ID.
- El **administrador** gestiona los trabajadores y los turnos, cierra los meses y exporta las horas de la semana a Excel.

Los datos se guardan en una base SQLite local en el propio computador.

## Instalación

Requiere Python 3.11 o superior y Windows.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe main.py
```

### Ejecutable (.exe)

`dist\TurnoEmpleados.exe` abre la app con doble clic, sin necesidad de tener Python. Se puede copiar a otro computador con Windows y tarda unos segundos en abrir. La ventana se llama **Turnos**.

Para volver a generarlo después de cambiar el código:

```powershell
.venv\Scripts\python.exe -m PyInstaller --noconfirm TurnoEmpleados.spec
```

### Dónde se guardan los datos

La base se crea automáticamente en `~/TurnoEmpleados/datos.db` (por ejemplo, `C:\Users\<usuario>\TurnoEmpleados\datos.db`). Para hacer un respaldo, basta con copiar ese archivo.

Las versiones anteriores guardaban la base en `~/SalariosInventario`. Si la carpeta nueva no tiene base, la primera vez que se abre la app se copia la anterior. La copia original no se modifica y se puede borrar cuando ya no haga falta.

## Uso

### Trabajadores: marcar entrada y salida

Al abrir la app aparece **"Por favor entre su ID"**.

1. El trabajador escribe su ID (ej. `001`) y pulsa **Entrar**. Si el ID no existe, aparece un aviso.
2. Se ve **"Bienvenido" + su nombre** y dos botones grandes:
   - Sin turno iniciado: **Inicio de turno** brilla en verde.
   - Con turno iniciado: **Fin de turno** brilla en rojo.
3. Al pulsar el botón se ve la hora de entrada o la de salida, y a los 3 segundos vuelve a la pantalla inicial. Si nadie toca nada en 20 segundos, también vuelve sola (o con *← Volver*).

Al marcar la salida, el turno queda registrado con su fecha (el día de entrada), la hora de entrada, la de salida y las horas trabajadas.

### Administrador: acceso

La pestaña **Admin** (arriba a la derecha) pide usuario y contraseña. Si todavía no hay ningún administrador, la pantalla pide crear el primero.

Con la sesión iniciada, arriba a la derecha aparecen:
- **👤 nombre**: abre *Mi cuenta*, donde se cambia el nombre para mostrar, el usuario o la contraseña. Para guardar hay que escribir la contraseña actual; si la contraseña nueva se deja vacía, no se cambia.
- **Cerrar sesión**: vuelve a la pantalla de ID.

Las contraseñas nunca se guardan en texto: se guarda solo un *hash* PBKDF2-SHA256 con sal.

### Administrador: pestañas

**Datos Empleado** (se abre al ingresar)
- Agregar, editar (doble clic o *Editar*) y eliminar trabajadores: ID, cédula, nombre y cargo.
- El ID tiene tres números (`001`, `002`…). Se sugiere solo, se puede cambiar y no se puede repetir.
- Si el trabajador ya tiene turnos, al eliminarlo solo se desactiva, para conservar su historial.

**Turnos**: turnos terminados del periodo abierto
- Columnas: fecha, ID, cédula, trabajador, hora de entrada, hora de salida, horas trabajadas y observaciones.
- **Registrar turno**, **Editar turno** (o doble clic) y **Eliminar turno**. El trabajador se busca por ID o por parte del nombre. Las horas trabajadas se calculan solas: de 07:30 a 12:15 son 4.75 h, y si la salida es menor que la entrada el turno pasa la medianoche (de 22:00 a 06:00 son 8 h).
- Filtro *Trabajador (ID)*: vacío muestra a todos; con un trabajador muestra sus turnos y, debajo, sus **horas por semana** (lunes a domingo); con otro texto filtra por parte del ID.

**Turnos abiertos**: quienes marcaron la entrada y todavía no la salida
- Muestra la hora de entrada, el tiempo transcurrido y la hora en que se cerrará automáticamente.
- **Cerrar turno** lo cierra con la hora actual del computador. **Descartar turno** lo borra sin registrarlo.

**Turnos Mensuales**: archivo de los meses cerrados
- **Cerrar mes** archiva un mes ya terminado (por ejemplo, noviembre a partir del 1 de diciembre): sus turnos salen de *Turnos* y queda guardado el total de horas de cada trabajador.
- Quien trabajó **menos de 210 horas** en el mes aparece en rojo con la observación *"No trabajó todas sus horas"*.
- *Ver*: **Por mes**, **Por trabajador** o **Con observación**.
- **Exportar semana a Excel** pregunta qué semana exportar (de lunes a domingo): la semana actual, que viene elegida, o cualquier semana anterior con turnos. Guarda un `.xlsx` con las horas de cada trabajador: una columna por día, el total y la observación si no llegó a **42 horas**. Las horas se ven como `8:30` y se pueden sumar en Excel.

### Reglas de los turnos

- **Máximo 12 horas** por turno.
- **Turno olvidado**: si alguien no marca la salida, a las 12 horas el turno se cierra solo con salida = entrada + 12:00 y la observación *"Olvidó cerrar el turno"*.
- **Filas en rojo**: turnos olvidados, turnos de 12 horas registrados a mano y turnos cerrados por el administrador. El motivo aparece en *Observaciones*, y la fila deja de estar en rojo cuando se edita el turno.
- **Filas en amarillo**: días en que el trabajador suma **menos de 7:50 horas** entre todos sus turnos. Si un mismo día tiene varios turnos (08:00–12:00 y 13:00–17:00 = 8 h), las horas se suman. El rojo tiene prioridad sobre el amarillo.
- **Sin cruces**: un trabajador no puede tener dos turnos que compartan tiempo. Los turnos pegados (08:00–12:00 y 12:00–16:00) sí se permiten.
- Un turno que pasa la medianoche cuenta en el día de entrada. Un turno de menos de 1 minuto no se acepta.
- **Mes cerrado**: solo se puede cerrar un mes terminado y sin turnos abiertos de ese mes. Después ya no se pueden registrar ni editar turnos de ese mes, así que conviene revisar antes las filas rojas.
- Los turnos de un trabajador desactivado se siguen viendo y se pueden editar, pero no se le pueden registrar turnos nuevos.

### Lo que la app ya no muestra

La app no muestra pagos (salario, valor hora, bonificaciones, deducciones ni totales en $) ni horas extras o recargos. La base de datos conserva esos datos y cálculos, y no se pierden al editar. Las horas extras se pueden volver a mostrar con `MOSTRAR_HORAS_EXTRAS = True` en `app/ui/pagos_view.py`.

## Base de demostración

Para probar la app sin tocar los datos reales:

```powershell
.venv\Scripts\python.exe main.py --demo     # abre ~/TurnoEmpleados/demo.db (la crea si no existe)
.venv\Scripts\python.exe -m app.demo        # vuelve a crear la demostración desde cero
```

La ventana se llama **"Turnos (DEMO)"**. Trae 5 trabajadores, 3 meses cerrados, turnos del mes actual, un turno abierto y un turno olvidado (en rojo). No trae administrador: se crea uno la primera vez que se pulsa *Admin*.

La demostración solo funciona desde la consola: el `.exe` siempre abre los datos reales y no incluye el código de la demostración.

## Administradores desde la terminal

```powershell
.venv\Scripts\python.exe -m app.auth crear <usuario>           # pide la contraseña sin mostrarla
.venv\Scripts\python.exe -m app.auth cambiar-clave <usuario>
.venv\Scripts\python.exe -m app.auth listar
```

Con `--db <ruta>` se usa otra base.

## Estructura del proyecto

```
main.py               Punto de entrada: abre la base y la ventana principal
app/
  db.py               Esquema SQLite y vistas de cálculo
  pagos.py            Trabajadores, turnos y cierre de mes (los turnos se guardan en la tabla `pago`)
  auth.py             Administradores: contraseñas, login y línea de comandos
  exportar.py         Exportación de las horas de la semana a Excel
  demo.py             Base de demostración
  ui/                 Pantallas PySide6 (solo llaman a la lógica de arriba)
tests/                Pruebas unitarias
TurnoEmpleados.spec   Configuración de PyInstaller para generar el .exe
```

## Pruebas

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -t .
```
