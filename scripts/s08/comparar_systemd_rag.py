"""Comprobación reproducible del despliegue protegido de Copilot RAG."""

import difflib
import re
import sys
from pathlib import Path

EXEC = re.compile(
    r" ; start_time=\[[^\]\n]*\] ; stop_time=\[[^\]\n]*\]"
    r" ; pid=\d+ ; code=[^;{}\n]+ ; status=[^;{}\n]+?(?= \})"
)
TIMER = re.compile(r" ; next_elapse=[^{}\n]+?(?= \})")


def normalize(text):
    lines = []
    for line in text.splitlines():
        if line.startswith("ExecStart="):
            line = EXEC.sub("", line)
        elif line.startswith(("TimersMonotonic=", "TimersCalendar=")):
            line = TIMER.sub("", line)
        lines.append(line)
    return lines


# Contrastamos la configuración de systemd anterior y posterior conservando las diferencias originales.
def compare(before, after):
    a = before.read_text(encoding="utf-8")
    b = after.read_text(encoding="utf-8")
    if a != b:
        print("DIFERENCIAS_SYSTEMD_BRUTAS:")
        print("\n".join(difflib.unified_diff(
            a.splitlines(), b.splitlines(),
            fromfile=str(before), tofile=str(after), lineterm="", n=1
        )))
    if normalize(a) != normalize(b):
        print("CONFIGURACION_SYSTEMD=DIFFERENT")
        print("\n".join(difflib.unified_diff(
            normalize(a), normalize(b), lineterm="", n=1
        )))
        return False
    print("CONFIGURACION_SYSTEMD=MATCH")
    return True

if __name__ == "__main__":
    sys.exit(0 if compare(Path(sys.argv[1]), Path(sys.argv[2])) else 1)
