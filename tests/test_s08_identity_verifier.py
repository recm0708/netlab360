"""Comprobamos el protocolo del verificador sin abrir servicios ni leer cuentas reales."""
import json
from pathlib import Path
import socket
import subprocess
import threading
import unittest
from unittest.mock import patch,MagicMock

import test_s08_identity_rfc  # Cargamos el paquete candidato aislado utilizado por las pruebas RFC.
from netlab360_accounts_candidate import rfc_trace_verifier as verifier, rfc_supervised_admin as admin

ROOT=Path(__file__).resolve().parents[1]/'servicios/consola-s08/systemd'
PAYLOAD=['test-auditor','a'*64,'full']


class VerifierTests(unittest.TestCase):
    """Usamos sockets conectados sintéticos, no el socket operativo."""
    def exchange(self,raw,uid=0,decision=True):
        # Simulamos la credencial del par y conservamos el protocolo real de socket.
        client,server=socket.socketpair()
        with client,server,patch.object(verifier,'peer_uid',return_value=uid):
            check=MagicMock(return_value=decision)
            worker=threading.Thread(target=verifier.serve,args=(server,check))
            worker.start()
            client.settimeout(6)
            client.sendall(raw)
            client.shutdown(socket.SHUT_WR)
            answer=verifier.frame(client,16)
            worker.join(6)
            self.assertFalse(worker.is_alive())
            return answer,check

    def test_valid_and_denied_sql(self):
        raw=json.dumps(PAYLOAD).encode()+b'\n'
        for decision,expected in ((True,b'VALID'),(False,b'DENIED')):
            answer,check=self.exchange(raw,decision=decision)
            self.assertEqual(answer,expected)
            check.assert_called_once_with(PAYLOAD)

    def test_malformed_and_bounded(self):
        for raw in (b'{}\n',b'[]\n',b'[]\n[]\n',b'x'*257,b'[]',json.dumps(PAYLOAD[:2]+['execute']).encode()+b'\n'):
            answer,check=self.exchange(raw)
            self.assertEqual(answer,b'DENIED')
            check.assert_not_called()

    def test_peer_denial(self):
        answer,check=self.exchange(json.dumps(PAYLOAD).encode()+b'\n',uid=997)
        self.assertEqual(answer,b'DENIED')
        check.assert_not_called()

    def test_client_and_unavailable(self):
        # Rechazamos socket inseguro, respuesta inesperada o ausencia del verificador.
        with patch.object(verifier.os,'geteuid',return_value=0),patch.object(verifier,'trusted_socket',return_value=False):
            self.assertFalse(verifier.request(*PAYLOAD))
        with patch.object(verifier.os,'geteuid',return_value=0),patch.object(verifier,'trusted_socket',return_value=True),patch.object(verifier.socket,'socket',side_effect=OSError):
            self.assertFalse(verifier.request(*PAYLOAD))
        with patch.object(verifier,'request',return_value=True) as call:
            self.assertTrue(admin.audit_session_valid(*PAYLOAD))
            call.assert_called_once_with(*PAYLOAD)

    def test_unit_isolation_and_sql(self):
        # El verificador se ejecuta sin capacidades; el mecanismo root de ejecución permanece separado.
        unit=(ROOT/'netlab360-s08-rfc-verify@.service').read_text()
        sock=(ROOT/'netlab360-s08-rfc-verify.socket').read_text()
        # La identidad dedicada importa desde la copia web; el árbol RFC conserva su acceso root exclusivo.
        self.assertIn('sys.path.insert(0,"/opt/netlab360-s08-console/repo/servicios/consola-s08")',unit)
        self.assertNotIn('sys.path.insert(0,"/opt/netlab360-s08-rfc")',unit)
        broker=(ROOT/'netlab360-s08-rfc.service').read_text()
        for line in ('User=netlab360-s08-api','CapabilityBoundingSet=','NoNewPrivileges=yes','StandardInput=socket','ProtectSystem=strict'):
            self.assertIn(line+'\n',unit)
        for line in ('SocketMode=0600','SocketUser=root','Accept=yes'):
            self.assertIn(line+'\n',sock)
        self.assertIn('Requires=netlab360-s08-rfc-verify.socket',broker)
        self.assertIn('CapabilityBoundingSet=\n',broker)
        with patch.object(verifier.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'VALID\n','')) as call:
            self.assertTrue(verifier.verify_sql(PAYLOAD))
            self.assertNotIn('setpriv',call.call_args.args[0])
            self.assertEqual(json.loads(call.call_args.kwargs['input']),PAYLOAD)
