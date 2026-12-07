import unittest
from datetime import datetime

from app import pagos
from app.db import conectar


class PagosTest(unittest.TestCase):
    def setUp(self):
        self.c = conectar(":memory:")
        self.ana = pagos.guardar_empleado(self.c, "Ana", 2_100_000, "Operaria", "123")
        self.luis = pagos.guardar_empleado(self.c, "Luis", 4_200_000, "Jefe", "456")

    def test_valor_hora_y_recargos_iniciales(self):
        self.assertAlmostEqual(pagos.listar_empleados(self.c)[0]["valor_hora"], 10_000)
        num = {r["nombre"]: r["numerico"] for r in pagos.listar_recargos(self.c)}
        self.assertEqual(len(num), 7)
        self.assertAlmostEqual(num["Hora extra nocturna dominical o festiva"], 2.65)
        self.assertAlmostEqual(num["Recargo Nocturno en Jornada Ordinaria"], 1.35)

    def test_pago_dia_formula_excel(self):
        rid = [r["id"] for r in pagos.listar_recargos(self.c) if r["nombre"] == "Hora extra diurna"][0]
        pid = pagos.registrar_pago(self.c, "2026-11-03", self.ana, "08:00", "16:00", 2, rid, 5000, 2000, 1000)
        esperado = 10_000 * 8 + 1.25 * 10_000 * 2 + 5000 + 2000 - 1000
        fila = pagos.listar_pagos(self.c)[0]
        self.assertAlmostEqual(fila["pago_dia"], esperado)
        self.assertAlmostEqual(pagos.calcular_pago_dia(10_000, 8, 2, 1.25, 5000, 2000, 1000), esperado)
        self.assertEqual(fila["id"], pid)

    def test_sin_recargo_extras_valen_cero_como_en_excel(self):
        pagos.registrar_pago(self.c, "2026-11-03", self.ana, "08:00", "16:00", 3)
        self.assertAlmostEqual(pagos.listar_pagos(self.c)[0]["pago_dia"], 80_000)

    def _llenar_mes(self, emp, anio_mes, dias, entrada="08:00", salida="18:00"):
        for d in range(1, dias + 1):
            pagos.registrar_pago(self.c, f"{anio_mes}-{d:02d}", emp, entrada, salida)

    def test_turnos_mensuales_cierre_y_filtros(self):
        from datetime import date
        carlos = pagos.guardar_empleado(self.c, "Carlos", 0)               # 003, sin turnos
        self._llenar_mes(self.ana, "2026-11", 21)                          # 21 x 10 h = 210 -> sin observación
        pagos.registrar_pago(self.c, "2026-11-03", self.luis, "08:00", "16:00")   # 8 h -> observación
        self._llenar_mes(self.ana, "2026-10", 20)                          # octubre: 200 h
        pagos.registrar_pago(self.c, "2026-12-01", self.ana, "08:00", "12:00")    # diciembre sigue abierto
        hoy = date(2026, 12, 5)
        self.assertEqual(pagos.meses_cerrables(self.c, hoy), ["2026-10", "2026-11"])
        for mes in ("2026-12", "2027-01", "2026-13", "nov"):              # no terminado / inválido
            with self.assertRaises(ValueError):
                pagos.cerrar_mes(self.c, mes, hoy)
        # un turno abierto que empezó en noviembre impide cerrarlo
        pagos.iniciar_turno(self.c, carlos, _m("2026-11-30 22:00"))
        with self.assertRaises(ValueError) as e:
            pagos.cerrar_mes(self.c, "2026-11", hoy)
        self.assertIn("Turnos abiertos", str(e.exception))
        pagos.descartar_turno(self.c, carlos)

        pagos.cerrar_mes(self.c, "2026-11", hoy)
        self.assertEqual([p["fecha"] for p in pagos.listar_pagos(self.c, empleado_id=self.luis)], [])
        self.assertEqual([p["fecha"] for p in pagos.listar_pagos(self.c)],   # noviembre salió de "Turnos"
                         [f"2026-10-{d:02d}" for d in range(1, 21)] + ["2026-12-01"])
        fila = lambda r: (r["nombre_mes"], r["codigo"], r["trabajador"], r["horas"], r["observacion"])
        self.assertEqual([fila(r) for r in pagos.turnos_mensuales(self.c, mes="2026-11")],
                         [("Noviembre 2026", "001", "Ana", 210, ""),
                          ("Noviembre 2026", "002", "Luis", 8, "No trabajó todas sus horas"),
                          ("Noviembre 2026", "003", "Carlos", 0, "No trabajó todas sus horas")])
        self.assertEqual(pagos.meses_cerrables(self.c, hoy), ["2026-10"])
        with self.assertRaises(ValueError):
            pagos.cerrar_mes(self.c, "2026-11", hoy)                       # ya cerrado
        # el mes cerrado queda congelado: no se agregan ni se mueven turnos a él
        with self.assertRaises(ValueError) as e:
            pagos.registrar_pago(self.c, "2026-11-25", self.luis, "08:00", "16:00")
        self.assertIn("Noviembre 2026 ya está cerrado", str(e.exception))
        dic = [p for p in pagos.listar_pagos(self.c) if p["fecha"] == "2026-12-01"][0]
        with self.assertRaises(ValueError):
            pagos.editar_pago(self.c, dic["id"], "2026-11-29", self.ana, "08:00", "12:00")

        pagos.cerrar_mes(self.c, "2026-10", hoy)
        self.assertEqual([r["nombre"] for r in pagos.listar_cierres(self.c)], ["Noviembre 2026", "Octubre 2026"])
        # por trabajador: todos sus meses en orden
        self.assertEqual([fila(r) for r in pagos.turnos_mensuales(self.c, empleado_id=self.ana)],
                         [("Octubre 2026", "001", "Ana", 200, "No trabajó todas sus horas"),
                          ("Noviembre 2026", "001", "Ana", 210, "")])
        # con observación: solo los que no llegaron a 210, por mes y por ID
        self.assertEqual([(r["nombre_mes"], r["codigo"]) for r in pagos.turnos_mensuales(self.c, solo_observacion=True)],
                         [("Octubre 2026", "001"), ("Octubre 2026", "002"), ("Octubre 2026", "003"),
                          ("Noviembre 2026", "002"), ("Noviembre 2026", "003")])
        # Carlos aparece en el historial: eliminarlo lo desactiva (no rompe el archivo)
        pagos.eliminar_empleado(self.c, carlos)
        self.assertEqual(self.c.execute("SELECT activo FROM empleado WHERE id=?", (carlos,)).fetchone()[0], 0)
        self.assertEqual(len(pagos.turnos_mensuales(self.c, empleado_id=carlos)), 2)

    def test_turnos_mensuales_quien_entra_y_redondeo(self):
        from datetime import date
        hoy = date(2026, 12, 1)
        # 210 h hechas con minutos sueltos (sumas de 1/60): no debe salir observación por decimales
        for d in range(1, 31):                              # 15 x 7:01 + 15 x 6:59 = 210:00
            pagos.registrar_pago(self.c, f"2026-11-{d:02d}", self.ana, "08:00", "15:01" if d % 2 else "14:59")
        pagos.registrar_pago(self.c, "2026-11-03", self.luis, "08:00", "08:01")
        pagos.eliminar_empleado(self.c, self.luis)          # desactivado pero trabajó en noviembre -> entra
        inactivo = pagos.guardar_empleado(self.c, "Sin turnos inactivo", 0)
        pagos.eliminar_empleado(self.c, inactivo)           # sin historial -> se borra, no entra
        self.assertIsNone(self.c.execute("SELECT 1 FROM empleado WHERE id=?", (inactivo,)).fetchone())
        pagos.cerrar_mes(self.c, "2026-11", hoy)
        filas = {r["trabajador"]: (r["horas"], r["observacion"]) for r in pagos.turnos_mensuales(self.c)}
        self.assertEqual(set(filas), {"Ana", "Luis"})
        self.assertEqual(filas["Ana"], (210, ""))
        self.assertEqual(filas["Luis"][1], "No trabajó todas sus horas")

    def test_validaciones(self):
        with self.assertRaises(ValueError):
            pagos.guardar_empleado(self.c, "ana", 1, "", None)          # nombre duplicado
        with self.assertRaises(ValueError):
            pagos.registrar_pago(self.c, "03/11/2026", self.ana, "08:00", "16:00")     # fecha inválida
        with self.assertRaises(ValueError):
            pagos.registrar_pago(self.c, "2026-11-03", None, "08:00", "16:00")         # ID sin resolver
        pagos.registrar_pago(self.c, "2026-11-03", self.ana, "08:00", "16:00")
        pagos.eliminar_empleado(self.c, self.ana)                       # con pagos -> desactiva
        self.assertEqual([e["nombre"] for e in pagos.listar_empleados(self.c)], ["Luis"])

    def test_horas_trabajadas_desde_entrada_y_salida(self):
        h = pagos.horas_trabajadas
        self.assertEqual(h("08:00", "16:00"), 8)
        self.assertEqual(h("7:30", "12:15"), 4.75)
        self.assertEqual(h("22:00", "06:00"), 8)                            # cruza medianoche
        for malo in (("08:00", "08:00"), ("25:00", "10:00"), ("08:00", "abc"), ("", "10:00")):
            with self.assertRaises(ValueError):
                h(*malo)
        pagos.registrar_pago(self.c, "2026-11-03", self.ana, "7:30", "12:15")
        f = pagos.listar_pagos(self.c)[0]
        self.assertEqual((f["hora_entrada"], f["hora_salida"], f["horas"]), ("07:30", "12:15", 4.75))
        self.assertAlmostEqual(f["pago_dia"], 47_500)
        self.assertEqual(pagos.horas_a_texto(8.5), "8:30")

    def test_horas_por_semana(self):
        rid = [r["id"] for r in pagos.listar_recargos(self.c) if r["nombre"] == "Hora extra diurna"][0]
        reg = lambda f, e, s, x=0: pagos.registrar_pago(self.c, f, self.ana, e, s, x, rid if x else None)
        reg("2026-11-01", "08:00", "12:00")          # domingo -> semana 26-oct a 1-nov
        reg("2026-11-02", "08:00", "16:00", 2)       # lunes   -> semana 2-nov a 8-nov
        reg("2026-11-08", "22:00", "02:00")          # domingo (turno nocturno), misma semana
        reg("2026-11-09", "08:00", "10:00")          # lunes siguiente, dos registros el mismo día
        reg("2026-11-09", "14:00", "15:30")
        pagos.registrar_pago(self.c, "2026-11-03", self.luis, "08:00", "18:00")   # otro trabajador: no cuenta
        sem = [dict(s) for s in pagos.horas_por_semana(self.c, self.ana)]
        resumen = [(s["desde"], s["hasta"], s["dias"], s["horas"], s["horas_extras"], s["horas_total"]) for s in sem]
        self.assertEqual(resumen, [("2026-10-26", "2026-11-01", 1, 4, 0, 4),
                                   ("2026-11-02", "2026-11-08", 2, 12, 2, 14),
                                   ("2026-11-09", "2026-11-15", 1, 3.5, 0, 3.5)])
        self.assertAlmostEqual(sem[1]["pago"], 10_000 * 12 + 1.25 * 10_000 * 2)
        cid = pagos.cerrar_mes(self.c, "2026-11", hoy=datetime(2026, 12, 1).date())
        self.assertEqual(pagos.horas_por_semana(self.c, self.ana), [])           # mes abierto vacío
        self.assertEqual(len(pagos.horas_por_semana(self.c, self.ana, cid)), 3)

    def test_migracion_agrega_horas_a_pagos_viejos(self):
        import os, tempfile
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "vieja.db")
            c = conectar(ruta)
            c.executescript("""DROP VIEW v_pago; ALTER TABLE pago DROP COLUMN hora_entrada;
                               ALTER TABLE pago DROP COLUMN hora_salida;
                               INSERT INTO empleado(id, codigo, nombre, salario) VALUES (1, '001', 'Ana', 2100);
                               INSERT INTO pago(fecha, empleado_id, valor_hora, horas) VALUES ('2026-10-01', 1, 10, 8);""")
            c.close()
            c = conectar(ruta)
            f = pagos.listar_pagos(c)[0]
            self.assertEqual((f["hora_entrada"], f["hora_salida"], f["horas"], f["pago_dia"]), ("", "", 8, 80))
            self.assertEqual((f["observaciones"], f["cierre_automatico"]), ("", 0))
            c.close()

    def test_buscar_empleado_por_codigo(self):
        self.assertEqual(pagos.buscar_empleado_por_codigo(self.c, " 001 ")["nombre"], "Ana")
        for malo in ("999", "T999", "", "   ", None):
            with self.assertRaises(ValueError):
                pagos.buscar_empleado_por_codigo(self.c, malo)
        pagos.registrar_pago(self.c, "2026-11-03", self.luis, "08:00", "09:00")
        pagos.eliminar_empleado(self.c, self.luis)                       # inactivo -> ID ya no vale
        with self.assertRaises(ValueError):
            pagos.buscar_empleado_por_codigo(self.c, "002")

    def test_turno_completo_crea_pago(self):
        self.assertIsNone(pagos.turno_abierto(self.c, self.ana))
        ent = pagos.iniciar_turno(self.c, self.ana, _m("2026-11-03 07:58"))
        self.assertEqual(pagos.turno_abierto(self.c, self.ana), ent)    # sobrevive (está en la base)
        self.assertEqual(pagos.listar_pagos(self.c), [])                # aún no hay pago
        with self.assertRaises(ValueError):
            pagos.iniciar_turno(self.c, self.ana, _m("2026-11-03 08:30"))   # ya iniciado
        pid, sal = pagos.finalizar_turno(self.c, self.ana, _m("2026-11-03 16:13"))
        self.assertEqual(sal, _m("2026-11-03 16:13"))
        self.assertIsNone(pagos.turno_abierto(self.c, self.ana))
        p = dict(pagos.listar_pagos(self.c)[0])
        self.assertEqual((p["id"], p["fecha"], p["codigo"], p["hora_entrada"], p["hora_salida"]),
                         (pid, "2026-11-03", "001", "07:58", "16:13"))
        self.assertAlmostEqual(p["horas"], 8.25)
        self.assertEqual((p["horas_extras"], p["recargo_id"], p["bonificaciones"], p["auxilio_transporte"],
                          p["deducciones"]), (0, None, 0, 0, 0))           # demás campos en 0
        self.assertAlmostEqual(p["pago_dia"], 82_500)
        with self.assertRaises(ValueError):
            pagos.finalizar_turno(self.c, self.ana, _m("2026-11-03 17:00"))  # ya cerrado
        # el siguiente ingreso vuelve a empezar con "Inicio de turno"
        pagos.iniciar_turno(self.c, self.ana, _m("2026-11-04 08:00"))

    def test_turno_nocturno_y_limites(self):
        pagos.iniciar_turno(self.c, self.ana, _m("2026-11-03 22:00"))
        pagos.finalizar_turno(self.c, self.ana, _m("2026-11-04 06:30"))
        p = pagos.listar_pagos(self.c)[0]
        self.assertEqual((p["fecha"], p["horas"], p["observaciones"], p["cierre_automatico"]),
                         ("2026-11-03", 8.5, "", 0))                     # fecha = día de entrada
        # mismo minuto (o reloj atrasado): se rechaza y el turno sigue abierto
        pagos.iniciar_turno(self.c, self.luis, datetime(2026, 11, 5, 8, 0, 50))
        for fin in (datetime(2026, 11, 5, 8, 0, 59), datetime(2026, 11, 5, 7, 0)):
            with self.assertRaises(ValueError):
                pagos.finalizar_turno(self.c, self.luis, fin)
        self.assertIsNotNone(pagos.turno_abierto(self.c, self.luis))
        # justo 12:00 (contando minutos guardados) todavía se cierra normal
        pagos.finalizar_turno(self.c, self.luis, datetime(2026, 11, 5, 20, 0, 59))
        p = pagos.listar_pagos(self.c, empleado_id=self.luis)[0]
        self.assertEqual((p["horas"], p["cierre_automatico"]), (12, 0))
        # cambio de minuto aunque pasen menos de 60 s: cuenta 1 minuto, igual que lo guardado
        pagos.iniciar_turno(self.c, self.luis, datetime(2026, 11, 7, 8, 0, 50))
        pagos.finalizar_turno(self.c, self.luis, datetime(2026, 11, 7, 8, 1, 10))
        self.assertAlmostEqual(pagos.listar_pagos(self.c, empleado_id=self.luis)[-1]["horas"], 1 / 60)

    def test_maximo_12_horas_en_todo_pago(self):
        pagos.registrar_pago(self.c, "2026-11-03", self.ana, "06:00", "18:00")      # 12:00 justo: se acepta
        for e, s in (("06:00", "18:01"), ("20:00", "08:30"), ("08:00", "07:59")):  # 12:01, nocturno 12:30, 23:59
            with self.assertRaises(ValueError) as err:
                pagos.registrar_pago(self.c, "2026-11-03", self.ana, e, s)
            self.assertIn("12:00", str(err.exception))
        pid = pagos.listar_pagos(self.c)[0]["id"]
        with self.assertRaises(ValueError):
            pagos.editar_pago(self.c, pid, "2026-11-03", self.ana, "06:00", "18:01")

    def test_pago_manual_de_12_horas_queda_con_aviso(self):
        obs = lambda pid: tuple(pagos.obtener_pago(self.c, pid)[k] for k in ("observaciones", "cierre_automatico"))
        p12 = pagos.registrar_pago(self.c, "2026-11-03", self.ana, "06:00", "18:00")
        self.assertEqual(obs(p12), ("Turno de 12 horas", 1))
        p12b = pagos.registrar_pago(self.c, "2026-11-04", self.ana, "20:00", "08:00", observaciones="Inventario")
        self.assertEqual(obs(p12b), ("Turno de 12 horas · Inventario", 1))              # conserva lo escrito
        p11 = pagos.registrar_pago(self.c, "2026-11-06", self.ana, "06:00", "17:59", observaciones="Normal")
        self.assertEqual(obs(p11), ("Normal", 0))                                        # 11:59 -> sin aviso
        pagos.editar_pago(self.c, p12, "2026-11-03", self.ana, "06:00", "18:00", observaciones="Revisado")
        self.assertEqual(obs(p12), ("Revisado", 0))                                      # editar lo normaliza
        # la pantalla de ID (trabajador) no pone aviso aunque cierre justo a las 12:00
        pagos.iniciar_turno(self.c, self.luis, _m("2026-11-03 06:00"))
        pid, _ = pagos.finalizar_turno(self.c, self.luis, _m("2026-11-03 18:00"))
        self.assertEqual(obs(pid), ("", 0))

    def test_cierre_automatico_a_las_12_horas(self):
        pagos.iniciar_turno(self.c, self.ana, datetime(2026, 11, 3, 8, 0, 30))
        pagos.iniciar_turno(self.c, self.luis, _m("2026-11-03 19:00"))
        self.assertEqual(pagos.cerrar_turnos_vencidos(self.c, _m("2026-11-03 20:00")), [])   # 12:00: aún no
        self.assertEqual(pagos.cerrar_turnos_vencidos(self.c, _m("2026-11-03 20:01")), [self.ana])
        self.assertIsNone(pagos.turno_abierto(self.c, self.ana))
        self.assertIsNotNone(pagos.turno_abierto(self.c, self.luis))       # el de Luis no se toca
        p = dict(pagos.listar_pagos(self.c)[0])
        self.assertEqual((p["fecha"], p["hora_entrada"], p["hora_salida"], p["horas"], p["observaciones"],
                          p["cierre_automatico"]),
                         ("2026-11-03", "08:00", "20:00", 12, "Olvidó cerrar el turno", 1))
        self.assertAlmostEqual(p["pago_dia"], 120_000)
        # si el trabajador intenta cerrarlo tarde, se cierra solo y se le avisa
        with self.assertRaises(ValueError) as e:
            pagos.finalizar_turno(self.c, self.luis, _m("2026-11-04 09:00"))
        self.assertIn("automáticamente", str(e.exception))
        luis = pagos.listar_pagos(self.c, empleado_id=self.luis)[0]
        self.assertEqual((luis["hora_salida"], luis["cierre_automatico"]), ("07:00", 1))
        # al editarlo el administrador, deja de estar en rojo (conserva valor hora y observación editada)
        pagos.guardar_empleado(self.c, "Ana", 9_999_999, id=self.ana)
        pagos.editar_pago(self.c, p["id"], "2026-11-03", self.ana, "08:00", "17:00", observaciones="Salió 17:00")
        e = dict(pagos.obtener_pago(self.c, p["id"]))
        self.assertEqual((e["cierre_automatico"], e["horas"], e["observaciones"], e["valor_hora"]),
                         (0, 9, "Salió 17:00", 10_000))
        # editar cambiando de trabajador toma el valor hora del nuevo
        pagos.editar_pago(self.c, p["id"], "2026-11-03", self.luis, "08:00", "17:00")
        self.assertEqual(pagos.obtener_pago(self.c, p["id"])["valor_hora"], 20_000)
        pagos.cerrar_mes(self.c, "2026-11", hoy=datetime(2026, 12, 1).date())
        with self.assertRaises(ValueError):
            pagos.editar_pago(self.c, p["id"], "2026-11-03", self.ana, "08:00", "17:00")   # mes cerrado

    def test_turnos_abiertos_listar_cerrar_descartar(self):
        pagos.iniciar_turno(self.c, self.ana, _m("2026-11-03 22:15"))
        pagos.iniciar_turno(self.c, self.luis, _m("2026-11-04 07:00"))
        ahora = _m("2026-11-04 08:00")
        lista = lambda **f: pagos.listar_turnos_abiertos(self.c, ahora=ahora, **f)
        self.assertEqual([t["trabajador"] for t in lista()], ["Ana", "Luis"])     # más antiguo primero
        ana = lista(empleado_id=self.ana)[0]
        self.assertEqual((ana["id"], ana["codigo"], ana["fecha"], ana["hora_entrada"], ana["transcurrido"],
                          ana["cierre_auto"]), (self.ana, "001", "2026-11-03", "22:15", "9:45", "2026-11-04 10:15"))
        self.assertEqual([t["codigo"] for t in lista(codigo="002")], ["002"])  # filtro por ID parcial
        self.assertEqual(len(lista(codigo="00")), 2)
        # el administrador cierra con la hora del equipo (al día siguiente de la entrada) -> con aviso
        pid, salida = pagos.cerrar_turno_manual(self.c, self.ana, _m("2026-11-04 06:00"))
        p = pagos.obtener_pago(self.c, pid)
        self.assertEqual((salida, p["fecha"], p["hora_salida"], p["horas"], p["observaciones"], p["cierre_automatico"]),
                         (_m("2026-11-04 06:00"), "2026-11-03", "06:00", 7.75, "Turno cerrado por el administrador", 1))
        with self.assertRaises(ValueError):
            pagos.cerrar_turno_manual(self.c, self.luis, _m("2026-11-04 07:00"))   # menos de un minuto
        # si al cerrarlo ya pasó de 12 h, se cierra como olvidado y se avisa
        with self.assertRaises(ValueError) as e:
            pagos.cerrar_turno_manual(self.c, self.luis, _m("2026-11-04 19:01"))
        self.assertIn("automáticamente", str(e.exception))
        self.assertEqual(pagos.listar_pagos(self.c, empleado_id=self.luis)[0]["observaciones"], "Olvidó cerrar el turno")
        pagos.iniciar_turno(self.c, self.luis, _m("2026-11-05 07:00"))
        pagos.descartar_turno(self.c, self.luis)
        self.assertEqual(lista(), [])
        for fn in (lambda: pagos.descartar_turno(self.c, self.luis),
                   lambda: pagos.cerrar_turno_manual(self.c, self.ana)):
            with self.assertRaises(ValueError):
                fn()

    def test_turno_falla_sin_dejar_datos_a_medias(self):
        pagos.iniciar_turno(self.c, self.ana, _m("2026-11-03 08:00"))
        self.c.execute("UPDATE empleado SET activo=0 WHERE id=?", (self.ana,))   # registrar_pago fallará
        self.c.commit()
        with self.assertRaises(ValueError):
            pagos.finalizar_turno(self.c, self.ana, _m("2026-11-03 16:00"))
        self.assertIsNotNone(pagos.turno_abierto(self.c, self.ana))      # el borrado se deshizo
        self.assertEqual(pagos.listar_pagos(self.c), [])
        with self.assertRaises(ValueError):
            pagos.iniciar_turno(self.c, self.ana)                         # inactivo no inicia
        pagos.eliminar_empleado(self.c, self.ana)                         # no falla por el turno abierto
        self.assertIsNone(pagos.turno_abierto(self.c, self.ana))

    def test_turnos_no_se_cruzan(self):
        reg = lambda f, e, s, emp=None: pagos.registrar_pago(self.c, f, emp or self.ana, e, s)
        base = reg("2026-11-24", "08:00", "16:00")
        for e, s in (("10:00", "14:00"), ("07:00", "08:01"), ("15:59", "18:00"), ("06:00", "18:00")):
            with self.assertRaises(ValueError) as err:
                reg("2026-11-24", e, s)                                   # dentro, borde izq., borde der., cubre
            self.assertIn("2026-11-24 08:00–16:00", str(err.exception))
        reg("2026-11-24", "16:00", "20:00")                               # pegado: se acepta
        reg("2026-11-24", "06:00", "08:00")
        reg("2026-11-24", "10:00", "14:00", emp=self.luis)                # otro trabajador: no cuenta
        # turno nocturno: bloquea la madrugada del día siguiente
        reg("2026-11-25", "22:00", "06:00")
        with self.assertRaises(ValueError):
            reg("2026-11-26", "05:00", "09:00")
        reg("2026-11-26", "06:00", "09:00")
        # editar: no choca consigo mismo, pero sí con los demás
        pagos.editar_pago(self.c, base, "2026-11-24", self.ana, "08:30", "15:30")
        with self.assertRaises(ValueError):
            pagos.editar_pago(self.c, base, "2026-11-24", self.ana, "08:30", "17:00")
        with self.assertRaises(ValueError):                               # cambiarlo a otro día ocupado
            pagos.editar_pago(self.c, base, "2026-11-26", self.ana, "07:00", "08:00")
        # los turnos viejos sin hora de entrada no cuentan
        self.c.execute("INSERT INTO pago(fecha, empleado_id, valor_hora, horas) VALUES ('2026-11-27', ?, 0, 8)",
                       (self.ana,))
        reg("2026-11-27", "08:00", "16:00")

    def test_turno_abierto_y_cruces(self):
        reg = lambda f, e, s: pagos.registrar_pago(self.c, f, self.ana, e, s)
        reg("2026-11-24", "08:00", "12:00")
        # pantalla de ID: no se puede marcar entrada dentro de un turno registrado
        with self.assertRaises(ValueError) as e:
            pagos.iniciar_turno(self.c, self.ana, _m("2026-11-24 10:00"))
        self.assertIn("administrador", str(e.exception))
        self.assertIsNone(pagos.turno_abierto(self.c, self.ana))
        pagos.iniciar_turno(self.c, self.ana, _m("2026-11-24 12:00"))   # justo al terminar: sí
        # con turno abierto (12:00 hasta máx. 24:00), el admin no puede cargar algo en ese tramo
        for e, s in (("13:00", "15:00"), ("12:00", "12:30"), ("23:00", "02:00")):
            with self.assertRaises(ValueError) as err:
                reg("2026-11-24", e, s)
            self.assertIn("turno abierto", str(err.exception))
        reg("2026-11-25", "08:00", "10:00")                               # después del máximo posible: sí
        # cerrar el turno no choca consigo mismo
        pagos.finalizar_turno(self.c, self.ana, _m("2026-11-24 18:00"))
        self.assertEqual(len(pagos.listar_pagos(self.c, empleado_id=self.ana)), 3)
        # si al cerrar se cruza con un turno cargado después de la entrada, no se cierra y se avisa
        pagos.iniciar_turno(self.c, self.ana, _m("2026-11-25 06:00"))
        with self.assertRaises(ValueError):
            pagos.finalizar_turno(self.c, self.ana, _m("2026-11-25 09:00"))
        self.assertIsNotNone(pagos.turno_abierto(self.c, self.ana))       # sigue abierto, nada a medias
        self.assertEqual(len(pagos.listar_pagos(self.c, empleado_id=self.ana)), 3)

    def test_jornada_corta_suma_los_turnos_del_dia(self):
        corto = lambda: {(p["fecha"], p["hora_entrada"]): p["jornada_corta"] for p in pagos.listar_pagos(self.c)
                         if p["empleado_id"] == self.ana}
        # un turno de 4 h en la pantalla de ID: el día queda corto -> amarillo
        pagos.iniciar_turno(self.c, self.ana, _m("2026-11-24 08:00"))
        pagos.finalizar_turno(self.c, self.ana, _m("2026-11-24 12:00"))
        self.assertEqual(corto(), {("2026-11-24", "08:00"): 1})
        # vuelve a entrar ese mismo día: 4 h + 4 h = 8 h >= 7:50 -> ninguno de los dos en amarillo
        pagos.iniciar_turno(self.c, self.ana, _m("2026-11-24 13:00"))
        pagos.finalizar_turno(self.c, self.ana, _m("2026-11-24 17:00"))
        self.assertEqual(corto(), {("2026-11-24", "08:00"): 0, ("2026-11-24", "13:00"): 0})
        self.assertEqual({p["horas_dia"] for p in pagos.listar_pagos(self.c, empleado_id=self.ana)}, {8})
        # si se elimina uno, el otro vuelve a quedar en amarillo (se calcula al consultar, no se guarda)
        pagos.eliminar_pago(self.c, [p["id"] for p in pagos.listar_pagos(self.c) if p["hora_entrada"] == "13:00"][0])
        self.assertEqual(corto(), {("2026-11-24", "08:00"): 1})
        # límite exacto: 7:50 no es corto, 7:49 sí
        pagos.registrar_pago(self.c, "2026-11-25", self.ana, "08:00", "15:50")
        pagos.registrar_pago(self.c, "2026-11-26", self.ana, "08:00", "15:49")
        pagos.registrar_pago(self.c, "2026-11-27", self.ana, "08:00", "11:55")   # dos medias jornadas
        pagos.registrar_pago(self.c, "2026-11-27", self.ana, "12:05", "16:00")   # 3:55 + 3:55 = 7:50
        c = corto()
        self.assertEqual((c[("2026-11-25", "08:00")], c[("2026-11-26", "08:00")]), (0, 1))
        self.assertEqual((c[("2026-11-27", "08:00")], c[("2026-11-27", "12:05")]), (0, 0))
        # cada trabajador y cada día van por separado
        pagos.registrar_pago(self.c, "2026-11-25", self.luis, "08:00", "10:00")
        luis = pagos.listar_pagos(self.c, empleado_id=self.luis)[0]
        self.assertEqual((luis["horas_dia"], luis["jornada_corta"]), (2, 1))
        # turno nocturno: cuenta en el día de entrada
        pagos.registrar_pago(self.c, "2026-11-28", self.ana, "22:00", "06:00")
        self.assertEqual(corto()[("2026-11-28", "22:00")], 0)

    def test_editar_turno_de_trabajador_inactivo(self):
        pid = pagos.registrar_pago(self.c, "2026-11-24", self.ana, "08:00", "16:00")
        pagos.eliminar_empleado(self.c, self.ana)                         # tiene turnos -> se desactiva
        pagos.editar_pago(self.c, pid, "2026-11-24", self.ana, "08:00", "15:00", observaciones="Corregido")
        p = pagos.obtener_pago(self.c, pid)
        self.assertEqual((p["hora_salida"], p["observaciones"]), ("15:00", "Corregido"))
        with self.assertRaises(ValueError):                               # nuevos turnos: no
            pagos.registrar_pago(self.c, "2026-11-25", self.ana, "08:00", "16:00")
        pagos.editar_pago(self.c, pid, "2026-11-24", self.luis, "08:00", "15:00")   # pasarlo a un activo: sí
        self.assertEqual(pagos.obtener_pago(self.c, pid)["empleado_id"], self.luis)
        with self.assertRaises(ValueError):                               # devolverlo al inactivo: no
            pagos.editar_pago(self.c, pid, "2026-11-24", self.ana, "08:00", "15:00")

    def test_id_trabajador(self):
        cod = {e["nombre"]: e["codigo"] for e in pagos.listar_empleados(self.c)}
        self.assertEqual(cod, {"Ana": "001", "Luis": "002"})                # asignados automáticamente
        self.assertEqual(pagos.siguiente_codigo(self.c), "003")
        sofi = pagos.guardar_empleado(self.c, "Sofi", 1, codigo=" 010 ")     # manual, se normaliza
        self.assertEqual(pagos.siguiente_codigo(self.c), "011")
        pagos.guardar_empleado(self.c, "Sofi", 2, id=sofi)                   # editar sin ID lo conserva
        self.assertEqual(self.c.execute("SELECT codigo FROM empleado WHERE id=?", (sofi,)).fetchone()[0], "010")
        with self.assertRaises(ValueError):
            pagos.guardar_empleado(self.c, "Otro", 1, codigo="001")          # ID duplicado
        with self.assertRaises(ValueError):
            pagos.guardar_empleado(self.c, "Luis", 1, codigo="010", id=self.luis)
        # IDs del formato anterior (T001...): se conservan y la numeración sigue después del mayor
        pagos.guardar_empleado(self.c, "Vieja", 1, codigo="t020")
        self.assertEqual(pagos.siguiente_codigo(self.c), "021")
        self.assertEqual(pagos.buscar_empleado_por_codigo(self.c, "T020")["nombre"], "Vieja")
        nuevo = pagos.guardar_empleado(self.c, "Nuevo", 1)                    # sin ID -> 021
        self.assertEqual(self.c.execute("SELECT codigo FROM empleado WHERE id=?", (nuevo,)).fetchone()[0], "021")

    def test_filtro_pagos_por_id(self):
        vieja = pagos.guardar_empleado(self.c, "Vieja", 0, codigo="T003")    # ID del formato anterior
        for emp in (self.ana, self.luis, vieja):
            pagos.registrar_pago(self.c, "2026-11-03", emp, "08:00", "16:00")
        nombres = lambda **f: [p["trabajador"] for p in pagos.listar_pagos(self.c, **f)]
        self.assertEqual(nombres(codigo="002"), ["Luis"])
        self.assertEqual(nombres(codigo="t00"), ["Vieja"])                  # sin mayúsculas
        self.assertEqual(nombres(codigo="00"), ["Ana", "Luis", "Vieja"])     # parcial
        self.assertEqual(nombres(codigo="  "), ["Ana", "Luis", "Vieja"])     # vacío = todos
        self.assertEqual(nombres(codigo="001", empleado_id=self.luis), [])  # se combina con el combo
        self.assertEqual(pagos.listar_pagos(self.c, codigo="001")[0]["codigo"], "001")

    def test_migracion_asigna_id_a_trabajadores_viejos(self):
        import os, sqlite3, tempfile
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "vieja.db")
            v = sqlite3.connect(ruta)
            v.executescript("""CREATE TABLE empleado(id INTEGER PRIMARY KEY, cedula TEXT UNIQUE,
                                   nombre TEXT NOT NULL UNIQUE COLLATE NOCASE, salario REAL NOT NULL DEFAULT 0,
                                   cargo TEXT NOT NULL DEFAULT '', activo INTEGER NOT NULL DEFAULT 1);
                               CREATE VIEW v_pago AS SELECT 1 AS vieja;
                               INSERT INTO empleado(id, nombre, salario) VALUES (5,'Zoe',210), (2,'Bea',420);""")
            v.commit()
            v.close()
            c = conectar(ruta)
            cod = {e["nombre"]: e["codigo"] for e in pagos.listar_empleados(c)}
            self.assertEqual(cod, {"Bea": "001", "Zoe": "002"})            # por orden de alta (id)
            pagos.registrar_pago(c, "2026-11-03", 2, "08:00", "09:00")
            self.assertEqual(pagos.listar_pagos(c, codigo="001")[0]["pago_dia"], 2)   # vista recreada
            c.close()
            c = conectar(ruta)                                                # reabrir no cambia nada
            self.assertEqual({e["nombre"]: e["codigo"] for e in pagos.listar_empleados(c)}, cod)
            c.close()


def _m(texto):
    """'2026-11-01 10:00' -> datetime, para fijar el momento de un movimiento en las pruebas."""
    return datetime.strptime(texto, "%Y-%m-%d %H:%M")


class CarpetaDatosTest(unittest.TestCase):
    def test_copia_la_base_de_la_carpeta_anterior(self):
        import os, tempfile
        from pathlib import Path
        from app.db import RUTA_DATOS, preparar_ruta_datos
        self.assertEqual(RUTA_DATOS.parts[-2:], ("TurnoEmpleados", "datos.db"))
        with tempfile.TemporaryDirectory() as d:
            anterior = Path(d, "SalariosInventario", "datos.db")
            nueva = Path(d, "TurnoEmpleados", "datos.db")
            # sin base anterior: solo crea la carpeta
            self.assertEqual(preparar_ruta_datos(nueva, anterior), nueva)
            self.assertTrue(nueva.parent.is_dir() and not nueva.exists())
            # con base anterior: la copia completa y deja la anterior intacta
            anterior.parent.mkdir()
            c = conectar(anterior)
            pagos.guardar_empleado(c, "Ana", 2_100_000)
            c.close()
            preparar_ruta_datos(nueva, anterior)
            c = conectar(nueva)
            self.assertEqual([e["nombre"] for e in pagos.listar_empleados(c)], ["Ana"])
            pagos.guardar_empleado(c, "Luis", 1)
            c.close()
            self.assertTrue(anterior.exists())
            # si la nueva ya existe, nunca se sobrescribe
            preparar_ruta_datos(nueva, anterior)
            c = conectar(nueva)
            self.assertEqual(len(pagos.listar_empleados(c)), 2)
            c.close()


class ExportarTest(unittest.TestCase):
    """Horas de la semana (lunes a domingo) a Excel. Semana del jueves 2026-12-03: lunes 30 nov a domingo 6 dic."""

    def setUp(self):
        from datetime import date
        self.hoy = date(2026, 12, 3)
        self.c = conectar(":memory:")
        self.ana = pagos.guardar_empleado(self.c, "Ana", 0)                 # 001: exactamente 42:00
        self.luis = pagos.guardar_empleado(self.c, "Luis", 0)               # 002: 0:30
        self.sofi = pagos.guardar_empleado(self.c, "Sofi", 0)               # 003: 41:59
        reg = lambda f, emp, e, s: pagos.registrar_pago(self.c, f, emp, e, s)
        reg("2026-11-29", self.ana, "08:00", "16:00")                       # domingo anterior: no cuenta
        reg("2026-11-30", self.ana, "08:00", "16:00")                       # lun 8:00 (mes de noviembre)
        reg("2026-12-01", self.ana, "08:00", "12:00"); reg("2026-12-01", self.ana, "13:00", "17:30")  # mar 8:30
        reg("2026-12-02", self.ana, "22:00", "06:00")                       # mié 8:00 (nocturno: día de entrada)
        reg("2026-12-03", self.ana, "08:00", "16:00")                       # jue 8:00
        reg("2026-12-04", self.ana, "08:00", "17:30")                       # vie 9:30 -> 42:00
        reg("2026-12-07", self.ana, "08:00", "16:00")                       # lunes siguiente: no cuenta
        reg("2026-11-30", self.luis, "08:00", "08:30")
        for d in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"):
            reg(d, self.sofi, "08:00", "16:30")                             # 4 x 8:30 = 34:00
        reg("2026-12-05", self.sofi, "08:00", "15:59")                      # + 7:59 = 41:59

    def test_horas_de_la_semana(self):
        from datetime import date
        pagos.iniciar_turno(self.c, self.luis, _m("2026-12-03 09:00"))      # turno abierto: aún no cuenta
        d = pagos.horas_semana(self.c, self.hoy)
        self.assertEqual([x.isoformat() for x in d["dias"]],
                         ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06"])
        f = {r["trabajador"]: r for r in d["filas"]}
        self.assertEqual(f["Ana"]["horas"], [8, 8.5, 8, 8, 9.5, 0, 0])
        self.assertEqual((f["Ana"]["total"], f["Ana"]["observacion"]), (42, ""))         # 42:00 justo: sin aviso
        self.assertEqual((f["Luis"]["total"], f["Luis"]["observacion"]), (0.5, "No trabajó todas sus horas"))
        self.assertEqual(f["Sofi"]["observacion"], "No trabajó todas sus horas")          # 41:59
        self.assertEqual(pagos.horas_semana(self.c, date(2026, 12, 6))["dias"][0], date(2026, 11, 30))  # domingo
        self.assertEqual(pagos.horas_semana(self.c, date(2026, 11, 30))["dias"][0], date(2026, 11, 30))  # lunes

    def test_quien_aparece(self):
        carlos = pagos.guardar_empleado(self.c, "Carlos", 0)
        pagos.eliminar_empleado(self.c, carlos)                             # inactivo sin turnos: no aparece
        pagos.eliminar_empleado(self.c, self.luis)                          # inactivo con turno esa semana: sí
        nombres = [r["trabajador"] for r in pagos.horas_semana(self.c, self.hoy)["filas"]]
        self.assertEqual(nombres, ["Ana", "Luis", "Sofi"])
        pagos.guardar_empleado(self.c, "Nuevo", 0)                          # activo sin turnos: aparece con 0
        fila = pagos.horas_semana(self.c, self.hoy)["filas"][-1]
        self.assertEqual((fila["trabajador"], fila["total"], fila["observacion"]), ("Nuevo", 0, "No trabajó todas sus horas"))

    def test_cuenta_turnos_de_un_mes_ya_cerrado(self):
        pagos.cerrar_mes(self.c, "2026-11", self.hoy)                       # el lunes 30 nov queda en un mes cerrado
        ana = pagos.horas_semana(self.c, self.hoy)["filas"][0]
        self.assertEqual((ana["horas"][0], ana["total"]), (8, 42))

    def test_archivo_excel(self):
        import os, tempfile
        from datetime import datetime as dt
        from openpyxl import load_workbook
        from app import exportar
        self.assertEqual(exportar.nombre_archivo(self.hoy), "Horas_semana_2026-11-30.xlsx")
        with tempfile.TemporaryDirectory() as d:
            ruta = exportar.exportar_horas_semana(self.c, os.path.join(d, exportar.nombre_archivo(self.hoy)),
                                                  ahora=dt(2026, 12, 3, 10, 0))
            ws = load_workbook(ruta).active
            # las celdas [h]:mm se leen como duración (timedelta): Excel las trata como horas
            minutos = lambda v: round(v.total_seconds() / 60)
            self.assertEqual(ws.title, "Semana 2026-11-30")
            self.assertEqual(ws["A1"].value, "Horas de la semana: Lun 30 nov al Dom 6 dic 2026")
            self.assertEqual([c.value for c in ws[4]],
                             ["ID", "Trabajador", "Lun 30 nov", "Mar 1 dic", "Mié 2 dic", "Jue 3 dic", "Vie 4 dic",
                              "Sáb 5 dic", "Dom 6 dic", "Total semana", "Observación"])
            ana = [c.value for c in ws[5]]
            self.assertEqual(ana[:2], ["001", "Ana"])
            # horas como duración de Excel: fracción de día con formato [h]:mm (8:30 = 8.5/24)
            self.assertEqual([minutos(v) for v in ana[2:10]], [480, 510, 480, 480, 570, 0, 0, 2520])
            self.assertEqual(ana[10], None)                                   # 42:00: sin observación
            self.assertEqual(ws["C5"].number_format, "[h]:mm")
            self.assertEqual(ws["J5"].number_format, "[h]:mm")                # total de más de 24 h
            self.assertEqual(ws["K7"].value, "No trabajó todas sus horas")    # Sofi, 41:59
            self.assertEqual(minutos(ws["J7"].value), 41 * 60 + 59)
            self.assertEqual(ws["A7"].fill.fgColor.rgb[-6:], "FFCDD2")
            self.assertEqual(ws["B8"].value, "Total")
            self.assertEqual(minutos(ws["J8"].value), (42 * 60) + 30 + (41 * 60 + 59))
            self.assertEqual(ws.freeze_panes, "C5")

    def test_elegir_semana(self):
        import os, tempfile
        from datetime import date
        from openpyxl import load_workbook
        from app import exportar
        d = date
        # la semana actual y las que tienen turnos (el domingo 29 nov es de la semana del 23), la más reciente primero
        self.assertEqual(pagos.semanas_exportables(self.c, self.hoy), [d(2026, 12, 7), d(2026, 11, 30), d(2026, 11, 23)])
        self.assertEqual(pagos.semanas_exportables(self.c, d(2026, 12, 27))[0], d(2026, 12, 21))   # actual sin turnos
        vacia = conectar(":memory:")
        self.assertEqual(pagos.semanas_exportables(vacia, self.hoy), [d(2026, 11, 30)])   # base sin turnos
        vacia.close()
        self.assertEqual(exportar.etiqueta_semana(self.hoy), "Lun 30 nov al Dom 6 dic 2026")
        self.assertEqual(exportar.etiqueta_semana(d(2026, 12, 30)), "Lun 28 dic al Dom 3 ene 2027")   # cambio de año
        # exportar una semana anterior
        semana = d(2026, 11, 23)
        self.assertEqual(exportar.nombre_archivo(semana), "Horas_semana_2026-11-23.xlsx")
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = exportar.exportar_horas_semana(self.c, os.path.join(carpeta, "x.xlsx"), semana)
            ws = load_workbook(ruta).active
            self.assertEqual(ws["A1"].value, "Horas de la semana: Lun 23 nov al Dom 29 nov 2026")
            ana = [c.value for c in ws[5]]
            self.assertEqual((ana[1], ana[8].total_seconds() / 3600), ("Ana", 8))   # solo el domingo 29

    def test_no_se_puede_guardar(self):
        import tempfile
        from app import exportar
        with tempfile.TemporaryDirectory() as d:                             # una carpeta no es un archivo válido
            with self.assertRaises(ValueError):
                exportar.exportar_horas_semana(self.c, d)


class DemoTest(unittest.TestCase):
    def test_base_de_demostracion(self):
        import os, tempfile
        from datetime import date
        from app import auth, demo
        from app.db import RUTA_DATOS
        with self.assertRaises(ValueError):
            demo.crear_demo(RUTA_DATOS)                                    # nunca la base real
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "demo.db")
            for _ in range(2):                                             # se puede recrear
                demo.crear_demo(ruta, ahora=datetime(2026, 11, 24, 10, 30))
            c = conectar(ruta)
            self.assertEqual([r["nombre"] for r in pagos.listar_cierres(c)],
                             ["Octubre 2026", "Septiembre 2026", "Agosto 2026"])
            tot = {(r["mes"], r["trabajador"]): (r["horas"], r["observacion"]) for r in pagos.turnos_mensuales(c)}
            self.assertEqual(len(tot), 15)                                 # 5 trabajadores x 3 meses
            self.assertEqual(tot[("2026-10", "Ana")], (200, "No trabajó todas sus horas"))
            self.assertEqual(tot[("2026-09", "Carlos")], (200, "No trabajó todas sus horas"))
            self.assertEqual(tot[("2026-08", "Sophie")], (210, ""))
            abiertos = pagos.listar_turnos_abiertos(c, ahora=datetime(2026, 11, 24, 10, 30))
            self.assertEqual([(t["trabajador"], t["hora_entrada"]) for t in abiertos], [("Ana", "08:30")])
            actuales = pagos.listar_pagos(c)
            self.assertTrue(actuales and all(p["fecha"][:7] == "2026-11" for p in actuales))
            rojo = [p for p in actuales if p["cierre_automatico"]]
            self.assertEqual([(p["trabajador"], p["observaciones"]) for p in rojo], [("Laura", "Olvidó cerrar el turno")])
            self.assertFalse(auth.hay_usuarios(c))                         # sin credenciales
            self.assertEqual(pagos.meses_cerrables(c, date(2026, 11, 24)), [])
            c.close()


class MigracionCierreTest(unittest.TestCase):
    def test_cierre_viejo_recibe_columna_mes(self):
        import os, sqlite3, tempfile
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "vieja.db")
            v = sqlite3.connect(ruta)
            v.executescript("""CREATE TABLE cierre(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL UNIQUE, fecha TEXT);
                               INSERT INTO cierre(nombre, fecha) VALUES ('Noviembre viejo', '2026-11-30');""")
            v.commit()
            v.close()
            c = conectar(ruta)
            self.assertIn("mes", {r[1] for r in c.execute("PRAGMA table_info(cierre)")})
            self.assertEqual(pagos.listar_cierres(c), [])                 # los viejos (sin mes) no se listan
            self.assertEqual(pagos.turnos_mensuales(c), [])
            c.close()


class InventarioEliminadoTest(unittest.TestCase):
    """El módulo de inventario se eliminó: sus tablas vacías se borran, con datos se conservan."""

    def _vieja(self, d, con_datos):
        import os, sqlite3
        ruta = os.path.join(d, "vieja.db")
        v = sqlite3.connect(ruta)
        v.executescript("""CREATE TABLE producto(id INTEGER PRIMARY KEY, codigo TEXT, nombre TEXT,
                               saldo_inicial REAL, costo REAL);
                           CREATE TABLE movimiento(id INTEGER PRIMARY KEY, fecha TEXT, producto_id INTEGER,
                               entrada REAL, salida REAL, observaciones TEXT);
                           CREATE VIEW v_resumen AS SELECT * FROM producto;""")
        if con_datos:
            v.execute("INSERT INTO producto VALUES (1,'A1','Tornillo',0,0)")
        v.commit()
        v.close()
        return ruta

    def test_tablas_de_inventario(self):
        import tempfile
        tablas = lambda c: {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        with tempfile.TemporaryDirectory() as d:
            c = conectar(self._vieja(d, con_datos=False))
            self.assertFalse({"producto", "movimiento", "v_resumen"} & tablas(c))
            c.close()
        with tempfile.TemporaryDirectory() as d:
            c = conectar(self._vieja(d, con_datos=True))
            self.assertTrue({"producto", "movimiento"} <= tablas(c))          # nunca se pierden datos
            self.assertEqual(c.execute("SELECT nombre FROM producto").fetchone()[0], "Tornillo")
            c.close()
        c = conectar(":memory:")                                              # base nueva
        self.assertFalse({"producto", "movimiento"} & tablas(c))
        c.close()


class AuthTest(unittest.TestCase):
    def setUp(self):
        from app import auth
        self.auth = auth
        self._iter = auth.ITERACIONES
        auth.ITERACIONES = 1000            # rápido en pruebas; el formato guarda las iteraciones usadas
        self.c = conectar(":memory:")

    def tearDown(self):
        self.auth.ITERACIONES = self._iter

    def test_hash_no_guarda_la_clave(self):
        a = self.auth
        h1, h2 = a.hash_clave("secreta"), a.hash_clave("secreta")
        self.assertNotEqual(h1, h2)                                   # sal distinta cada vez
        self.assertTrue(h1.startswith("pbkdf2_sha256$1000$"))
        self.assertNotIn("secreta", h1)
        self.assertTrue(a.clave_coincide("secreta", h1))
        self.assertFalse(a.clave_coincide("Secreta", h1))
        self.assertFalse(a.clave_coincide("secreta", "basura"))
        self.assertFalse(a.clave_coincide("secreta", "md5$1$00$00"))

    def test_verificar_admin(self):
        a = self.auth
        self.assertFalse(a.hay_usuarios(self.c))
        a.crear_usuario(self.c, "user", "user")
        guardado = self.c.execute("SELECT clave_hash FROM usuario").fetchone()[0]
        self.assertNotEqual(guardado, "user")
        a.verificar_admin(self.c, "user", "user")                     # correcto: no lanza
        a.verificar_admin(self.c, " user ", "user")                   # espacios en el usuario se ignoran
        for u, c in (("user", "x"), ("x", "user"), ("", ""), ("USER", "user"), ("user", " user"), (None, None)):
            with self.assertRaises(ValueError) as e:
                a.verificar_admin(self.c, u, c)
            self.assertEqual(str(e.exception), "Usuario o contraseña incorrectos.")

    def test_crear_y_cambiar_clave(self):
        a = self.auth
        a.crear_usuario(self.c, "ana", "1234")
        for args in (("ana", "otra1"), ("", "1234"), ("luis", "123")):  # repetido, sin nombre, clave corta
            with self.assertRaises(ValueError):
                a.crear_usuario(self.c, *args)
        a.cambiar_clave(self.c, "ana", "nueva")
        with self.assertRaises(ValueError):
            a.verificar_admin(self.c, "ana", "1234")
        a.verificar_admin(self.c, "ana", "nueva")
        with self.assertRaises(ValueError):
            a.cambiar_clave(self.c, "nadie", "nueva")

    def test_mi_cuenta(self):
        a = self.auth
        uid = a.crear_usuario(self.c, "user", "user")
        u = a.verificar_admin(self.c, "user", "user")
        self.assertEqual((u["id"], a.nombre_visible(u)), (uid, "user"))          # sin nombre -> usuario
        act = lambda clave_actual, mostrar="", usuario="user", nueva="", conf="": a.actualizar_cuenta(
            self.c, uid, clave_actual, mostrar, usuario, nueva, conf)
        with self.assertRaises(ValueError):
            act("mala", "Admin Principal")                                                # sin contraseña actual
        u = act("user", "  Admin Principal  ")                                            # solo nombre visible
        self.assertEqual(a.nombre_visible(u), "Admin Principal")
        a.verificar_admin(self.c, "user", "user")                                # la clave no cambió
        a.crear_usuario(self.c, "otro", "1234")
        for args in (("user", "", "otro"), ("user", "", "  "),                  # usuario repetido / vacío
                     ("user", "", "user", "abc", "abc"),                         # nueva clave corta
                     ("user", "", "user", "nueva1", "nueva2"),                   # no coinciden
                     ("user", "", "user", "", "nueva1")):                        # solo confirmación
            with self.assertRaises(ValueError):
                act(*args)
        u = act("user", "Admin Principal", "admin", "nueva1", "nueva1")                   # usuario y clave
        self.assertEqual((u["nombre"], u["nombre_mostrar"]), ("admin", "Admin Principal"))
        with self.assertRaises(ValueError):
            a.verificar_admin(self.c, "user", "user")
        a.verificar_admin(self.c, "admin", "nueva1")

    def test_migracion_agrega_nombre_mostrar(self):
        import os, sqlite3, tempfile
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "vieja.db")
            v = sqlite3.connect(ruta)
            v.executescript("""CREATE TABLE usuario(id INTEGER PRIMARY KEY, nombre TEXT NOT NULL UNIQUE,
                                   clave_hash TEXT NOT NULL, creado TEXT);""")
            v.execute("INSERT INTO usuario(nombre, clave_hash) VALUES ('user', ?)", (self.auth.hash_clave("user"),))
            v.commit()
            v.close()
            c = conectar(ruta)
            u = self.auth.verificar_admin(c, "user", "user")
            self.assertEqual((u["nombre_mostrar"], self.auth.nombre_visible(u)), ("", "user"))
            c.close()

    def test_primer_admin_solo_con_base_vacia(self):
        a = self.auth
        with self.assertRaises(ValueError):
            a.crear_primer_admin(self.c, "user", "user", "otra")        # confirmación distinta
        a.crear_primer_admin(self.c, "user", "user", "user")
        a.verificar_admin(self.c, "user", "user")
        with self.assertRaises(ValueError):
            a.crear_primer_admin(self.c, "intruso", "1234", "1234")     # ya hay administrador

    def test_linea_de_comandos(self):
        import io, os, tempfile
        from contextlib import redirect_stdout
        from unittest import mock
        a = self.auth
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "datos.db")
            with mock.patch("getpass.getpass", side_effect=["user", "user"]), redirect_stdout(io.StringIO()):
                self.assertEqual(a._main(["--db", ruta, "crear", "user"]), 0)
            with mock.patch("getpass.getpass", side_effect=["abcd", "abce"]), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(a._main(["--db", ruta, "cambiar-clave", "user"]), 1)
            self.assertIn("no coinciden", out.getvalue())
            with redirect_stdout(io.StringIO()) as out:
                a._main(["--db", ruta, "listar"])
            self.assertTrue(out.getvalue().startswith("user"))
            c = conectar(ruta)
            a.verificar_admin(c, "user", "user")
            c.close()


if __name__ == "__main__":
    unittest.main()
