"""Cliente Unix de solicitudes, sin sudo ni operaciones administrativas."""
import json
import os
from pathlib import Path
import pwd
import socket
import stat
import struct

from .rfc_noop_transport import unique_object
from .rfc_supervised_store import SCHEMA

SOCKET = Path('/run/netlab360-s08-rfc/rfc-noop.sock')


# Comprobamos la identidad de servicio y los directorios del socket antes de enviar una propuesta delimitada.
def request(payload):
    user=pwd.getpwnam('netlab360-s08-api')
    if os.getuid()!=user.pw_uid or os.geteuid()!=user.pw_uid or user.pw_uid<=0:
        raise ValueError('RFC_CLIENT_IDENTITY')
    for p in SOCKET.parents:
        s=p.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:
            raise ValueError('RFC_SOCKET_ANCESTOR')
    s=SOCKET.lstat()
    if not stat.S_ISSOCK(s.st_mode) or s.st_uid!=0 or s.st_gid!=user.pw_gid or stat.S_IMODE(s.st_mode)!=0o660:
        raise ValueError('RFC_SOCKET_IDENTITY')
    raw=json.dumps(payload,allow_nan=False).encode()+b'\n'
    if len(raw)>4096: raise ValueError('RFC_FRAME_LIMIT')
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
        conn.settimeout(7)
        conn.connect(str(SOCKET))
        if struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i')))[1]!=0:
            raise ValueError('RFC_SERVER_IDENTITY')
        conn.sendall(raw)
        with conn.makefile('rb') as stream: data=stream.readline(32769)
    if not data.endswith(b'\n') or len(data)>32768: raise ValueError('RFC_RESPONSE_FRAME')
    result=json.loads(data,object_pairs_hook=unique_object)
    if type(result) is not dict or result.get('schema')!=SCHEMA or type(result.get('ok')) is not bool or any(result.get(k) is not False for k in ('approval_granted','execution_enabled','network_mutations_authorized')):
        raise ValueError('RFC_RESPONSE_INVALID')
    return result
