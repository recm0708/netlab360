#!/usr/bin/env python3
"""Contrastamos tokens de temas e inventariamos colores literales de la UI local."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / 'servicios/consola-s08/ui'
THEMES = (('oscuro', ':root'), ('claro', ':root[data-theme="light"]'),
          ('automatico-claro', ':root:not([data-theme])'))
BACKGROUNDS = ('bg', 'surface', 'sidebar', 'table-head')
STATES = ('ok', 'warn', 'fault', 'recovery', 'unknown', 'maintenance')


def palette(source, selector):
    """Leemos el bloque declarativo exacto y rechazamos tokens duplicados."""
    blocks = re.findall(re.escape(selector) + r'\s*\{([^}]+)\}', source)
    if len(blocks) != 1:
        # :root tiene otros bloques de escala; elegimos únicamente el bloque cromático.
        blocks = [block for block in blocks if '--ok:' in block or '--method-get:' in block]
    if len(blocks) != 1:
        raise ValueError('Bloque cromático ambiguo: ' + selector)
    entries = re.findall(r'--([\w-]+):\s*(#[0-9a-fA-F]{6})(?![0-9a-fA-F])', blocks[0])
    if len(dict(entries)) != len(entries):
        raise ValueError('Token cromático duplicado: ' + selector)
    return dict(entries)


def luminance(color):
    """Convertimos sRGB a luminancia relativa según WCAG sin redondeo previo."""
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
        raise ValueError('Se requiere un color sRGB hexadecimal de seis dígitos')
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels]
    return sum(v * weight for v, weight in zip(linear, (.2126, .7152, .0722)))


def contrast(first, second):
    """La relación es simétrica y los umbrales se aplican al valor sin redondear."""
    low, high = sorted((luminance(first), luminance(second)))
    return (high + .05) / (low + .05)


def measure(shared, swagger):
    """Contrastamos los pares declarados; no inferimos estilos calculados del navegador."""
    rows, palettes, methods_by_theme, candidates = [], {}, {}, []
    # Evaluamos las paletas de consola y Swagger para cada tema de forma independiente, incluyendo sus métodos HTTP.
    for name, selector in THEMES:
        colors = palette(shared, selector)
        methods = palette(swagger, selector)
        palettes[name] = colors
        methods_by_theme[name] = methods

        def pair(fg, bg, threshold, values=colors):
            """Registramos valores, relación y resultado para reproducir cada decisión."""
            ratio = contrast(values[fg], values[bg])
            rows.append(dict(theme=name, foreground=fg, background=bg,
                             foreground_hex=values[fg], background_hex=values[bg],
                             ratio=round(ratio, 4), minimum=threshold, passed=ratio >= threshold))

        # Conservamos el umbral de texto del proyecto y comprobamos puntos y controles.
        for state in STATES + ('text', 'muted', 'accent'):
            for bg in BACKGROUNDS:
                pair(state, bg, 7)
        for state in STATES:
            pair(state, state + '-bg', 7)
        for bg in BACKGROUNDS:
            pair('control-line', bg, 3)
            pair('ok-dot', bg, 3)
        pair('ok-dot', 'ok-bg', 3)
        pair('button-text', 'accent', 7)
        for method in methods:
            pair(method, 'button-text', 7, {**colors, **methods})
            pair(method, 'bg', 7, {**colors, **methods})
        # Proponemos opciones explícitas y medimos su peor caso sin sustituir colores automáticamente.
        if name == 'claro':
            for option in ('#00441f', '#005319', '#00521a', '#08702e', '#12843b'):
                text_min = min(contrast(option, colors[b]) for b in BACKGROUNDS + ('ok-bg',))
                candidates.append(dict(color=option, minimum_ratio=round(text_min, 4),
                                       text_7=text_min >= 7, indicator_3=text_min >= 3))
    return dict(rows=rows, themes=palettes, swagger=methods_by_theme,
                automatic_equal=(palettes['claro'] == palettes['automatico-claro'] and
                                 methods_by_theme['claro'] == methods_by_theme['automatico-claro']),
                green_candidates=candidates)


def inventory(ui):
    """Inventariamos candidatos hexadecimales y funciones de color sin atribuirles semántica."""
    files, skipped = [], []
    for path in sorted(ui.rglob('*')):
        if not path.is_file() or path.suffix.lower() not in ('.css', '.js', '.html', '.svg'):
            continue
        relative = str(path.relative_to(ui))
        # No leemos archivos gigantes, recursos de terceros ni enlaces como código propio.
        if path.is_symlink() or path.stat().st_size > 2_000_000 or 'vendor' in path.relative_to(ui).parts:
            skipped.append(relative)
            continue
        text = path.read_text(encoding='utf-8')
        values = Counter(m.lower() for m in re.findall(r'(?<![\w-])#[0-9a-fA-F]{3,8}(?![\w-])', text))
        functions = Counter(re.findall(r'\b(?:rgba?|hsla?|oklch|color-mix|linear-gradient|radial-gradient)\(', text))
        files.append(dict(path=relative, literals=dict(sorted(values.items())), functions=dict(sorted(functions.items()))))
    return dict(files=files, skipped=skipped, interpretation='Candidatos léxicos; requieren contraste calculado y revisión semántica en navegador.')


def main():
    """Emitimos un registro local y fallamos si se incumple un par requerido."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = measure((UI / 'static/styles.css').read_text(), (UI / 'static/swagger-theme.css').read_text())
    result['inventory'] = inventory(UI)
    result['scope'] = 'Contraste de tokens; no equivale a auditoría WCAG integral ni a estilos calculados.'
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    failures = [row for row in result['rows'] if not row['passed']]
    print('PARES=%d | APROBADOS=%d | FALLIDOS=%d | AUTOMATICO_EQUIVALENTE=%s' %
          (len(result['rows']), len(result['rows']) - len(failures), len(failures), result['automatic_equal']))
    print('FUENTES_INVENTARIADAS=%d | EXCLUSIONES=%d' %
          (len(result['inventory']['files']), len(result['inventory']['skipped'])))
    for row in failures:
        print(json.dumps(row, ensure_ascii=False))
    return int(bool(failures) or not result['automatic_equal'])


if __name__ == '__main__':
    raise SystemExit(main())
