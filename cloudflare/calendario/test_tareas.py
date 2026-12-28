"""Ejecutar desde la raíz: python -m unittest cloudflare.calendario.test_tareas."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import publicar
from . import tareas as t


class Pruebas(unittest.TestCase):
    def setUp(self):
        temporal = TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.raiz = Path(temporal.name)
        for nombre, valor in zip(t.ARCHIVOS, ['{"registros":[1]}', '{"huellas":{}}', '', 'ficticia']):
            ruta = self.raiz / nombre
            ruta.parent.mkdir(exist_ok=True)
            ruta.write_text(valor, encoding="utf-8")
        self.turno = {"estado": t.empaquetar(self.raiz),
                      "tarea": {"descargar": True, "especiales": False}}
        self.llamadas = []

    def simular(self, script, *args):
        self.llamadas.append((script, *args))
        if script == "main.py":
            Path(args[-1], "calendario_evaluaciones.json").write_text('{"registros":[2]}')
        return 0

    def test_ciclo(self):
        self.assertEqual(t.procesar(self.raiz, self.turno, "prueba", self.simular), [])
        self.assertEqual([c[0] for c in self.llamadas], ["main.py", "publicar.py", "avisos.py"])
        self.assertIn("--solo-pages", self.llamadas[1])
        self.assertEqual(json.loads((self.raiz / t.CALENDARIO).read_text())["registros"], [2])
        self.assertEqual((self.raiz / t.CADUCAS).read_text(), "ficticia")

    def test_login_y_publicacion_fallidos(self):
        for falla in ("main.py", "publicar.py"):
            self.llamadas.clear()
            def lanzar(script, *args):
                return 2 if script == falla else self.simular(script, *args)
            self.assertTrue(t.procesar(self.raiz, self.turno, "prueba", lanzar))
            self.assertEqual(json.loads((self.raiz / t.CALENDARIO).read_text())["registros"], [1])
            self.assertEqual(self.llamadas[-1][0], "avisos.py")
            self.assertNotIn("publicar.py", [c[0] for c in self.llamadas])

    def test_horarios(self):
        self.turno["tarea"]["descargar"] = False
        t.procesar(self.raiz, self.turno, "prueba", self.simular)
        self.assertEqual(self.llamadas, [("avisos.py", "--config", "prueba")])
        self.turno["tarea"].update(descargar=True, especiales=True)
        t.procesar(self.raiz, self.turno, "prueba", self.simular)
        self.assertIn("--solo-especiales", self.llamadas[-1])

    def test_sin_estado_no_envia(self):
        self.turno["estado"] = ""
        with self.assertRaises(ValueError):
            t.procesar(self.raiz, self.turno, "prueba", self.simular)
        self.assertFalse(self.llamadas)

    def test_solo_pwa(self):
        config = self.raiz / "ficticio.json"
        config.write_text("{}")
        for archivo, _ in publicar.ARCHIVOS:
            (self.raiz / archivo).write_text("prueba")
        def verificar(args):
            self.assertEqual({p.name for p in Path(args[2]).iterdir()}, {d for _, d in publicar.ARCHIVOS})
        with patch.object(publicar, "_sesion", side_effect=AssertionError), \
                patch.object(publicar, "registrar"), patch.object(publicar, "preparar_pagina"), \
                patch.object(publicar, "_wrangler", side_effect=verificar) as envio:
            self.assertEqual(publicar.principal(["--config", str(config), "--solo-pages", str(self.raiz)]), 0)
            envio.assert_called_once()
