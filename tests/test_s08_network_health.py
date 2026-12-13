"""Regresión del catálogo, semántica y estados de observación."""
from datetime import datetime, timezone, timedelta
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

P = Path(__file__).resolve().parents[1] / "servicios/consola-s08/api/network_health.py"
S = importlib.util.spec_from_file_location("network_health", P)
H = importlib.util.module_from_spec(S)
S.loader.exec_module(H)

HEADER = "Neighbor ID Pri State Dead Time Address Interface RXmtL RqstL DBsmL\n"
ROW = "10.79.0.1 1 Full/- 35.0s 10.78.0.1 s1p:10.78.0.2 0 0 0\n"

class NetworkHealthTests(unittest.TestCase):
    """Probamos estados normales, faltantes y fallos sin recursos de producción."""
    def test_catalog(self):
        self.assertEqual((len(H.WAN), len(H.VLAN), len(H.SDN_PROBES)), (4,9,4))
        self.assertEqual(sum(len(H.expected_peers(s)) for s in H.SITES), 8)
    def test_full(self):
        self.assertEqual(H.parse_neighbors("S1", HEADER+ROW), {"s1p":True,"s1b":False})
    def test_up_time_column(self):
        self.assertTrue(H.parse_neighbors("S1", HEADER+ROW.replace("35.0s", "1m23s 35.0s"))["s1p"])
    def test_partial(self):
        self.assertFalse(H.parse_neighbors("S1", HEADER+ROW.replace("Full/-","Init/-"))["s1p"])
    def test_invalid_header(self):
        with self.assertRaises(ValueError): H.parse_neighbors("S1", "daemon unavailable")
    def test_wrong_identity(self):
        with self.assertRaises(ValueError): H.parse_neighbors("S1", HEADER+ROW.replace("10.79.0.1","10.79.0.3"))
    def test_duplicate(self):
        with self.assertRaises(ValueError): H.parse_neighbors("S1", HEADER+ROW+ROW)
    def test_ping_loss(self):
        self.assertEqual(H.ping_result(0,"2 packets transmitted, 1 received, 50% packet loss")["loss_pct"],50)
    def test_ping_no_response(self):
        self.assertEqual(H.ping_result(1,"2 packets transmitted, 0 received")["received"],0)
    def test_ping_transport(self):
        self.assertIsNone(H.ping_result(1,"Cannot open network namespace"))
    def test_link(self):
        self.assertEqual([H.link_state(True,True),H.link_state(True,False),H.link_state(True,None)], ["NORMAL","FAULT","UNKNOWN"])
    def test_redundancy(self):
        self.assertEqual([H.branch_state("NORMAL","FAULT"),H.branch_state("FAULT","FAULT"),H.branch_state("NORMAL","UNKNOWN")], ["DEGRADED","FAULT","UNKNOWN"])
    def test_incomplete(self):
        self.assertEqual(H.summarize(["NORMAL","UNKNOWN"]),"UNKNOWN")
        self.assertEqual(H.summarize(["FAULT","UNKNOWN"]),"FAULT")
    def test_expected_denial(self):
        self.assertEqual(H.sample_state({"received":0},False),"NORMAL")
        self.assertEqual(H.sample_state({"received":1},False),"FAULT")
        self.assertEqual(H.sample_state(None,False),"UNKNOWN")
    def test_freshness(self):
        now = datetime.now(timezone.utc)
        self.assertTrue(H.fresh(now.isoformat(),now))
        self.assertFalse(H.fresh((now-timedelta(seconds=61)).isoformat(),now))
        self.assertFalse(H.fresh((now+timedelta(seconds=1)).isoformat(),now))
        self.assertFalse(H.fresh("invalid",now))

    def test_acquisition_ping_budget(self):
        """Conservamos dos paquetes y la espera de un segundo; acotamos su separación."""
        path = P.parents[3] / "scripts/s08/adquirir_salud_operacional.py"
        spec = importlib.util.spec_from_file_location("health_acquisition_test", path)
        collector = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(collector)
        from types import SimpleNamespace
        with patch.object(collector, "run", return_value=SimpleNamespace(
                returncode=0, stdout="2 packets transmitted, 2 received")) as run:
            self.assertEqual(collector.measure("fixed-test", "192.0.2.1")["received"], 2)
        run.assert_called_once_with("/usr/sbin/ip", "netns", "exec", "fixed-test",
                                    "/usr/bin/ping", "-n", "-c", "2", "-i", "0.2", "-W", "1", "192.0.2.1")
